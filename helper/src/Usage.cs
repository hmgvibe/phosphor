using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using Microsoft.Win32;

namespace Phosphor;

/// <summary>用量和溫度。都不需要系統管理員權限，也不裝驅動。沒有人看的時候不讀，免得省電模式下的獨立顯示卡一直醒著。</summary>
public sealed class Usage : IDisposable
{
    private readonly Nvidia? gpu = Nvidia.Open();
    private readonly Counter speed = new(@"\Processor Information(_Total)\% Processor Performance");
    private readonly double baseSpeed = Registry.GetValue(@"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System\CentralProcessor\0", "~MHz", null) is int mhz ? mhz / 1000.0 : 0;
    private (ulong Idle, ulong Total) before = Times();

    public JsonObject Read()
    {
        var now = Times();
        var total = now.Total - before.Total;
        var busy = total == 0 ? 0 : 100.0 * (1 - (double)(now.Idle - before.Idle) / total);
        before = now;
        var memory = new MemoryStatus { Length = (uint)Marshal.SizeOf<MemoryStatus>() };
        GlobalMemoryStatusEx(ref memory);
        var message = new JsonObject
        {
            ["cpu"] = (int)Math.Round(Math.Clamp(busy, 0, 100)),
            ["ram"] = new JsonArray(Gb(memory.Total - memory.Free), Gb(memory.Total)),
        };
        if (speed.Read() is { } percent && baseSpeed > 0) message["clock"] = Math.Round(baseSpeed * percent / 100, 1);
        if (gpu?.Read() is { } g)
        {
            message["gpu"] = g.Busy;
            message["heat"] = g.Heat;
            message["vram"] = new JsonArray(Gb(g.Used), Gb(g.Total));
        }
        return message;
    }

    private static double Gb(ulong bytes) => Math.Round(bytes / (double)(1 << 30), 1);

    private static (ulong Idle, ulong Total) Times() => GetSystemTimes(out var idle, out var kernel, out var user) ? (idle, kernel + user) : default;   // kernel 已經包含閒置

    public void Dispose() { gpu?.Dispose(); speed.Dispose(); }

    [StructLayout(LayoutKind.Sequential)]
    private struct MemoryStatus { public uint Length, Load; public ulong Total, Free, PageTotal, PageFree, VirtualTotal, VirtualFree, Extended; }
    [DllImport("kernel32.dll")] private static extern bool GlobalMemoryStatusEx(ref MemoryStatus status);
    [DllImport("kernel32.dll")] private static extern bool GetSystemTimes(out ulong idle, out ulong kernel, out ulong user);
}

/// <summary>NVIDIA 驅動自帶的讀數。</summary>
public sealed class Nvidia : IDisposable
{
    private readonly nint device;
    private Nvidia(nint device) => this.device = device;

    public static Nvidia? Open()
    {
        try
        {
            if (nvmlInit_v2() != 0) return null;
            if (nvmlDeviceGetHandleByIndex_v2(0, out var found) == 0) return new(found);
            nvmlShutdown();
        }
        catch (Exception e) when (e is DllNotFoundException or EntryPointNotFoundException) { }
        return null;
    }

    public (int Busy, int? Heat, ulong Used, ulong Total)? Read()
    {
        if (nvmlDeviceGetUtilizationRates(device, out var rates) != 0 || nvmlDeviceGetMemoryInfo(device, out var memory) != 0) return null;
        return ((int)rates.Gpu, nvmlDeviceGetTemperature(device, 0, out var heat) == 0 ? (int)heat : null, memory.Used, memory.Total);
    }

    public void Dispose() => nvmlShutdown();

    private struct Rates { public uint Gpu, Memory; }
    private struct MemoryInfo { public ulong Total, Free, Used; }
    [DllImport("nvml.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)] private static extern int nvmlInit_v2();
    [DllImport("nvml.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)] private static extern int nvmlShutdown();
    [DllImport("nvml.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)] private static extern int nvmlDeviceGetHandleByIndex_v2(uint index, out nint device);
    [DllImport("nvml.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)] private static extern int nvmlDeviceGetUtilizationRates(nint device, out Rates rates);
    [DllImport("nvml.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)] private static extern int nvmlDeviceGetMemoryInfo(nint device, out MemoryInfo memory);
    [DllImport("nvml.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)] private static extern int nvmlDeviceGetTemperature(nint device, int sensor, out uint heat);
}

/// <summary>Windows 的效能計數器。名稱裡有 * 時，把符合的全部加總。</summary>
public sealed class Counter : IDisposable
{
    private nint query, counter;

    public Counter(string path)
    {
        if (PdhOpenQueryW(null, 0, out query) != 0 || PdhAddEnglishCounterW(query, path, 0, out counter) != 0 || PdhCollectQueryData(query) != 0) Dispose();
    }

    /// <summary>和上一次讀取之間的平均；第一次還沒有得比，是 null。</summary>
    public unsafe double? Read()
    {
        if (query == 0 || PdhCollectQueryData(query) != 0) return null;
        uint size = 0;
        PdhGetFormattedCounterArrayW(counter, 0x200 | 0x8000, ref size, out _, null);   // 雙精度，不要把 100 以上截掉
        if (size == 0) return null;
        var bytes = new byte[size];
        fixed (byte* p = bytes)
        {
            if (PdhGetFormattedCounterArrayW(counter, 0x200 | 0x8000, ref size, out var count, p) != 0) return null;
            double sum = 0;
            for (var i = 0; i < count; i++)
            {
                var item = (Item*)p + i;
                if (item->Status <= 1) sum += item->Value;
            }
            return sum;
        }
    }

    public void Dispose() { if (query != 0) PdhCloseQuery(query); query = 0; }

    [StructLayout(LayoutKind.Sequential)] private struct Item { public nint Name; public uint Status; private uint pad; public double Value; }
    [DllImport("pdh.dll", CharSet = CharSet.Unicode)] private static extern uint PdhOpenQueryW(string? source, nint user, out nint query);
    [DllImport("pdh.dll", CharSet = CharSet.Unicode)] private static extern uint PdhAddEnglishCounterW(nint query, string path, nint user, out nint counter);
    [DllImport("pdh.dll")] private static extern uint PdhCollectQueryData(nint query);
    [DllImport("pdh.dll")] private static extern unsafe uint PdhGetFormattedCounterArrayW(nint counter, uint format, ref uint size, out uint count, byte* items);
    [DllImport("pdh.dll")] private static extern uint PdhCloseQuery(nint query);
}
