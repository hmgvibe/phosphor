using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32;

namespace Phosphor;

public sealed record Game(int Process, string Path, string Name, DateTime Started);

/// <summary>現在有沒有在玩遊戲。開始以後，切到別的視窗也算，直到遊戲關閉。</summary>
public sealed class Games(Store store)
{
    private static readonly string[] Libraries = [@"\steamapps\common\", @"\epic games\", @"\gog galaxy\games\", @"\riot games\", @"\ubisoft game launcher\games\", @"\ea games\", @"\xboxgames\", @"\wegameapps\", @"\mihoyo", @"\hoyoplay\games\", @"\battle.net\games\"];
    // 在遊戲資料夾裡，但不是遊戲本身
    private static readonly string[] Helpers = ["launcher", "crash", "setup", "install", "update", "redist", "wallpaper", "anticheat", "easyanti", "battleye", "helper", "steamwebhelper", "epicgameslauncher"];
    // 會全螢幕又用到顯示卡，但不是遊戲
    private static readonly string[] Never = ["explorer", "chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "vlc", "mpv", "potplayer", "mpc-hc", "powerpnt", "wps", "wpp", "obs64", "photoshop", "blender", "code", "devenv", "moonlight", "sunshine", "phosphorlink", "applicationframehost", "lockapp", "searchhost", "dwm", "zoom", "teams", "discord", "bilibili", "cloudmusic", "qqmusic", "spotify"];
    private Game? now;
    private (int Process, int Times) heavy;
    private Counter? load;
    private int loadOf;

    public Game? Now => now;
    /// <summary>目前最前面的程式，選單用它讓使用者指定「這是遊戲」。</summary>
    public string? Front { get; private set; }

    /// <summary>每 2 秒呼叫一次。</summary>
    public Game? Check()
    {
        if (now is { } game)
        {
            if (Alive(game) && store.IsGame(game.Path) != false) return game;
            now = null;
        }
        var window = GetForegroundWindow();
        GetWindowThreadProcessId(window, out var id);
        var path = id == 0 ? null : PathOf((int)id);
        if (path is null || id == Environment.ProcessId) return null;
        Front = path;
        if (store.IsGame(path) ?? Known(path) ?? Busy(window, (int)id, path)) now = new((int)id, path, NameOf(path, window), StartOf((int)id));
        return now;
    }

    /// <summary>從安裝位置判斷；看不出來是 null。</summary>
    public static bool? Known(string path)
    {
        var name = System.IO.Path.GetFileNameWithoutExtension(path).ToLowerInvariant();
        if (Never.Contains(name) || Helpers.Any(name.Contains) || path.StartsWith(Environment.GetFolderPath(Environment.SpecialFolder.Windows), StringComparison.OrdinalIgnoreCase)) return false;
        if (Libraries.Any(l => path.Contains(l, StringComparison.OrdinalIgnoreCase))) return true;
        return null;
    }

    private bool Busy(nint window, int id, string path)
    {
        if (!Fullscreen(window)) { Forget(); return false; }
        if (loadOf != id) { Forget(); load = new($@"\GPU Engine(pid_{id}_*engtype_3D)\Utilization Percentage"); loadOf = id; }
        var times = load?.Read() >= 20 ? (heavy.Process == id ? heavy.Times + 1 : 1) : 0;
        heavy = (id, times);
        if (times < 3) return false;      // 連續約 6 秒都很忙才算，避免把短暫的全螢幕動畫當成遊戲
        Forget();
        return true;
    }

    private void Forget() { load?.Dispose(); (load, loadOf, heavy) = (null, 0, default); }

    private static bool Fullscreen(nint window)
    {
        var name = new StringBuilder(64);
        GetClassNameW(window, name, 64);
        if (name.ToString() is "Progman" or "WorkerW" or "Shell_TrayWnd") return false;
        return GetWindowRect(window, out var r) && Screen.FromHandle(window).Bounds is var b && r.Left <= b.Left && r.Top <= b.Top && r.Right >= b.Right && r.Bottom >= b.Bottom;
    }

    private static string NameOf(string path, nint window)
    {
        string? name = null;
        try { name = FileVersionInfo.GetVersionInfo(path).ProductName?.Trim(); } catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        if (string.IsNullOrEmpty(name) || name.Contains("Unreal", StringComparison.OrdinalIgnoreCase) || name.Equals("BootstrapPackagedGame", StringComparison.OrdinalIgnoreCase))
        {
            var title = new StringBuilder(200);
            GetWindowTextW(window, title, 200);
            name = title.ToString().Trim();
        }
        return name.Length == 0 ? System.IO.Path.GetFileNameWithoutExtension(path) : name.Length > 60 ? name[..60] : name;
    }

    private static DateTime StartOf(int id)
    {
        try { using var p = System.Diagnostics.Process.GetProcessById(id); return p.StartTime; }
        catch (Exception) { return DateTime.Now; }      // 有反作弊保護的遊戲不讓讀
    }

    private static bool Alive(Game game) => PathOf(game.Process) is { } path && path.Equals(game.Path, StringComparison.OrdinalIgnoreCase);

    private static string? PathOf(int id)
    {
        var handle = OpenProcess(0x1000, false, id);     // 只要求最低限度的查詢權限
        if (handle == 0) return null;
        try
        {
            if (GetExitCodeProcess(handle, out var code) && code != 259) return null;
            var text = new StringBuilder(1024);
            var size = text.Capacity;
            return QueryFullProcessImageNameW(handle, 0, text, ref size) ? text.ToString() : null;
        }
        finally { CloseHandle(handle); }
    }

    [StructLayout(LayoutKind.Sequential)] private struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(nint window, out uint process);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(nint window, out Rect rect);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassNameW(nint window, StringBuilder text, int size);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowTextW(nint window, StringBuilder text, int size);
    [DllImport("kernel32.dll")] private static extern nint OpenProcess(uint access, bool inherit, int process);
    [DllImport("kernel32.dll")] private static extern bool GetExitCodeProcess(nint process, out uint code);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern bool QueryFullProcessImageNameW(nint process, uint flags, StringBuilder text, ref int size);
    [DllImport("kernel32.dll")] private static extern bool CloseHandle(nint handle);
}
