using System.Runtime.InteropServices;

namespace Phosphor;

/// <summary>一秒內的畫面：每秒幾張，以及前半秒和後半秒最久的一張隔了多少毫秒。</summary>
public readonly record struct Second(int Fps, double First, double Last);

/// <summary>把每一張畫面的時間整理成每秒一份。不碰 Windows，所以能單獨測試。時間單位是 100 奈秒。</summary>
public sealed class FrameClock
{
    private readonly object gate = new();
    private readonly List<long> times = [];
    private long previous;

    public void Add(long time) { lock (gate) if (times.Count < 5000) times.Add(time); }

    public Second? Take(long now)
    {
        lock (gate)
        {
            if (times.Count == 0) { if (now - previous > 20_000_000) previous = 0; return null; }   // 停了兩秒以上，重新開始算
            times.Sort();     // 不同處理器核心送來的順序可能會顛倒
            long start = previous == 0 ? times[0] : previous, end = times[^1], middle = start + (end - start) / 2, before = start;
            double first = 0, last = 0;
            foreach (var t in times)
            {
                var gap = (t - before) / 10_000.0;
                if (t <= middle) first = Math.Max(first, gap); else last = Math.Max(last, gap);
                before = t;
            }
            var count = previous == 0 ? times.Count - 1 : times.Count;
            var second = end > start ? new Second((int)Math.Round(count * 1e7 / (end - start)), Math.Round(first, 1), Math.Round(last, 1)) : (Second?)null;
            previous = end;
            times.Clear();
            return second;
        }
    }
}

/// <summary>
/// 遊戲每送出一張畫面，Windows 都會記一筆事件；這裡只數指定程式的事件，不會碰到遊戲本身，所以不會被當成外掛。
/// 一般帳號要先加入「效能記錄使用者」群組才能讀。
/// </summary>
public sealed unsafe class Frames : IDisposable
{
    private const string Name = "Phosphor-FPS";
    private static readonly Guid Dxgi = new("CA11C036-0102-4A2D-A6AD-F03CFED5D3C9"), D3d9 = new("783ACA0A-790E-4D7F-8451-AA850511C6B9"), Kernel = new("802EC45A-1E99-4B83-9920-87C98277BA9D");
    private readonly FrameClock direct = new(), fallback = new();
    private readonly uint process;
    private readonly Callback callback;     // 要留著參考，不然會被回收
    private readonly Thread? reader;
    private ulong session, trace;

    public enum State { Ok, Denied, Failed }
    public State Result { get; }

    public Frames(int process)
    {
        this.process = (uint)process;
        callback = OnEvent;
        Stop();     // 上次沒有正常結束的話會留著
        var properties = stackalloc byte[PropertiesSize];
        Fill(properties);
        var error = StartTraceW(out session, Name, properties);
        if (error != 0) { session = 0; Result = error == 5 ? State.Denied : State.Failed; return; }
        // DXGI、D3D9 的「送出畫面」；用 Vulkan 或 OpenGL 的遊戲沒有這兩種，改看顯示核心的事件
        if (Enable(Dxgi, 0, 42) | Enable(D3d9, 0, 1) | Enable(Kernel, 0x8000000, 184)) Result = State.Ok;
        else { Result = State.Denied; Dispose(); return; }
        reader = new Thread(Pump) { IsBackground = true, Name = "fps" };
        reader.Start();
    }

    public Second? Take()
    {
        var now = DateTime.UtcNow.ToFileTimeUtc();
        var other = fallback.Take(now);
        return direct.Take(now) ?? other;
    }

    private void OnEvent(byte* record)
    {
        if (*(uint*)(record + 12) != process) return;
        var id = *(ushort*)(record + 40);
        var time = *(long*)(record + 16);
        if (id == 184) fallback.Add(time); else if (id is 42 or 1) direct.Add(time);
    }

    private bool Enable(Guid provider, ulong keyword, ushort id)
    {
        // 只要這一種事件，其他的在來源就濾掉，才不會拖慢遊戲
        var wanted = stackalloc byte[8];
        wanted[0] = 1;
        *(ushort*)(wanted + 2) = 1;
        *(ushort*)(wanted + 4) = id;
        var filter = new Filter { Pointer = (ulong)wanted, Size = 6, Kind = 0x80000200 };
        var parameters = new Parameters { Version = 2, Filters = &filter, Count = 1 };
        return EnableTraceEx2(session, &provider, 1, 4, keyword, 0, 0, &parameters) == 0;
    }

    private void Pump()
    {
        var log = stackalloc byte[448];
        new Span<byte>(log, 448).Clear();
        fixed (char* name = Name)
        {
            *(char**)(log + 8) = name;
            *(uint*)(log + 28) = 0x100 | 0x10000000;     // 即時，新版的事件格式
            *(nint*)(log + 424) = Marshal.GetFunctionPointerForDelegate(callback);
            trace = OpenTraceW(log);
            if (trace == ulong.MaxValue) return;
            var handle = trace;
            ProcessTrace(&handle, 1, null, null);        // 直到工作階段結束才會回來
            CloseTrace(trace);
        }
    }

    private const int PropertiesSize = 120 + 64;
    private static void Fill(byte* p)
    {
        new Span<byte>(p, PropertiesSize).Clear();
        *(uint*)p = PropertiesSize;
        *(uint*)(p + 40) = 1;          // 時間來源
        *(uint*)(p + 44) = 0x20000;    // WNODE_FLAG_TRACED_GUID
        *(uint*)(p + 48) = 16;         // 每塊 16 KB
        *(uint*)(p + 52) = 4;
        *(uint*)(p + 56) = 32;
        *(uint*)(p + 64) = 0x100;      // 即時，不寫檔
        *(uint*)(p + 68) = 1;          // 每秒送出一次
        *(uint*)(p + 116) = 120;       // 名稱放在結構後面
    }

    private static void Stop()
    {
        var properties = stackalloc byte[PropertiesSize];
        Fill(properties);
        ControlTraceW(0, Name, properties, 1);
    }

    public void Dispose()
    {
        if (session == 0) return;
        session = 0;
        Stop();
        if (reader is { IsAlive: true }) reader.Join(2000);
    }

    [UnmanagedFunctionPointer(CallingConvention.Winapi)] private delegate void Callback(byte* record);
    [StructLayout(LayoutKind.Sequential)] private struct Filter { public ulong Pointer; public uint Size, Kind; }
    [StructLayout(LayoutKind.Sequential)] private struct Parameters { public uint Version, Property, Flags; public Guid Source; public Filter* Filters; public uint Count; }
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode)] private static extern uint StartTraceW(out ulong session, string name, byte* properties);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode)] private static extern uint ControlTraceW(ulong session, string name, byte* properties, uint control);
    [DllImport("advapi32.dll")] private static extern uint EnableTraceEx2(ulong session, Guid* provider, uint control, byte level, ulong any, ulong all, uint timeout, Parameters* parameters);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode)] private static extern ulong OpenTraceW(byte* log);
    [DllImport("advapi32.dll")] private static extern uint ProcessTrace(ulong* handles, uint count, long* start, long* end);
    [DllImport("advapi32.dll")] private static extern uint CloseTrace(ulong handle);
}
