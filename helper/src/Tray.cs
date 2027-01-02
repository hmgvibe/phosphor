using System.Diagnostics;
using System.Security.Principal;
using Microsoft.Win32;

namespace Phosphor;

/// <summary>系統匣的圖示和選單，助手平常只有這個。</summary>
internal sealed class Tray : ApplicationContext
{
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run", RunName = "PhosphorLink", Title = "Phosphor 連接助手";
    private readonly Store store;
    private readonly Hub hub;
    private readonly NotifyIcon icon;
    private readonly ContextMenuStrip menu = new() { ShowImageMargin = false, Font = new Font(Look.Face, 10), Renderer = new DarkMenu(), Padding = new(4, 8, 4, 8) };
    private readonly CancellationTokenSource stop = new();
    private readonly SynchronizationContext ui;
    private Window? window;

    /// <param name="show">又打開一次助手時會亮起，改成顯示視窗。</param>
    public Tray(Store store, WaitHandle show, bool quiet)
    {
        this.store = store;
        ui = SynchronizationContext.Current ?? new WindowsFormsSynchronizationContext();
        hub = new(store, Environment.MachineName);
        hub.Changed += () => ui.Post(_ => { Describe(); window?.Fresh(); }, null);
        hub.AppsChanged += () => ui.Post(_ => window?.Fresh(true), null);
        menu.Opening += (_, e) => { Fill(); e.Cancel = false; };
        menu.HandleCreated += (_, _) => Look.Dress(menu.Handle, true);
        icon = new() { Icon = LoadIcon(), ContextMenuStrip = menu, Visible = true };
        icon.MouseClick += (_, e) => { if (e.Button == MouseButtons.Left) Open(); };
        Describe();
        _ = hub.Run(stop.Token);
        ThreadPool.RegisterWaitForSingleObject(show, (_, _) => ui.Post(_ => Open(), null), null, Timeout.Infinite, false);
        if (!quiet) ui.Post(_ => Open(), null);
    }

    public static Icon LoadIcon()
    {
        using var s = typeof(Tray).Assembly.GetManifestResourceStream("phosphor.ico")!;
        return new(s, SystemInformation.SmallIconSize);
    }

    private string Status => !store.Paired ? "還沒和 Surface 配對" : hub.Connected ? hub.Game is { } g ? "已連線，正在玩 " + g.Name : "已連線" : "等待 Surface 打開陪伴模式";

    private void Describe() => icon.Text = (Title + "\n" + Status) is { Length: > 120 } s ? s[..120] : Title + "\n" + Status;

    private void Fill()
    {
        menu.Items.Clear();
        Add(Status, () => { }).Enabled = false;
        menu.Items.Add(new ToolStripSeparator());
        Add("打開連接助手", Open);
        Add("編輯啟動台", hub.Launch.Edit);
        menu.Items.Add(new ToolStripSeparator());
        Add("結束", Quit);
    }

    private ToolStripItem Add(string text, Action act)
    {
        var item = menu.Items.Add(text, null, (_, _) => act());
        item.Padding = new(8, 6, 8, 6);
        return item;
    }

    private void Open()
    {
        if (window is null)
        {
            window = new(store, See, hub.Launch.Message) { Do = Order, MarkGame = hub.MarkGame, Startup = Startup, AllowFrames = AllowFrames, Paired = () => { hub.Restart(); Describe(); } };
            window.FormClosed += (_, _) => window = null;
            window.Show();
        }
        if (window.WindowState == FormWindowState.Minimized) window.WindowState = FormWindowState.Normal;
        window.Activate();
    }

    private Seen See()
    {
        var path = hub.Game?.Path ?? (hub.Connected ? hub.Front : null);
        if (path is not null && hub.Game is null && store.IsGame(path) is null && Games.Known(path) is not null) path = null;      // 看得出來不是遊戲的不用問
        return new(store.Paired, hub.Connected, hub.Game?.Name, path is null ? null : Path.GetFileNameWithoutExtension(path), path, hub.Game is not null || path is not null && store.IsGame(path) == true, CanReadFrames(), StartsUp());
    }

    private void Order(string what)
    {
        switch (what)
        {
            case "edit": hub.Launch.Edit(); break;
            case "shots":
                Directory.CreateDirectory(Shot.Folder);
                using (Process.Start(new ProcessStartInfo(Shot.Folder) { UseShellExecute = true })) { }
                break;
            case "forget": store.Forget(); hub.Restart(); Describe(); break;
        }
    }

    /// <summary>「效能記錄使用者」群組，登入時就決定了，所以加入後要重新登入。</summary>
    private static bool CanReadFrames()
    {
        using var me = WindowsIdentity.GetCurrent();
        return new WindowsPrincipal(me).IsInRole(WindowsBuiltInRole.Administrator) || me.Groups?.Contains(new SecurityIdentifier("S-1-5-32-559")) == true;
    }

    /// <summary>null：使用者在 Windows 的確認視窗按了「否」。</summary>
    private static async Task<bool?> AllowFrames()
    {
        using var me = WindowsIdentity.GetCurrent();
        // 用代號而不是名稱，各種語言的 Windows 都一樣
        var script = $"try {{ Add-LocalGroupMember -SID 'S-1-5-32-559' -Member '{me.User!.Value}' -ErrorAction Stop }} catch {{ if ($_.FullyQualifiedErrorId -notlike 'MemberExists*') {{ exit 1 }} }}";
        try
        {
            using var p = Process.Start(new ProcessStartInfo("powershell.exe", $"-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand {Convert.ToBase64String(System.Text.Encoding.Unicode.GetBytes(script))}") { UseShellExecute = true, Verb = "runas", WindowStyle = ProcessWindowStyle.Hidden })!;
            await p.WaitForExitAsync(new CancellationTokenSource(30000).Token);
            return p.ExitCode == 0;
        }
        catch (System.ComponentModel.Win32Exception) { return null; }
        catch (OperationCanceledException) { return false; }
    }

    private static string RunLine => $"\"{Environment.ProcessPath}\" --quiet";
    /// <summary>程式搬過位置的話，舊的設定已經沒用，不算。</summary>
    private static bool StartsUp() { using var k = Registry.CurrentUser.OpenSubKey(RunKey); return k?.GetValue(RunName) as string == RunLine; }

    private static void Startup(bool on)
    {
        using var k = Registry.CurrentUser.CreateSubKey(RunKey);
        if (on) k.SetValue(RunName, RunLine); else k.DeleteValue(RunName, false);
    }

    private void Quit() { icon.Visible = false; stop.Cancel(); hub.Dispose(); ExitThread(); }

    protected override void Dispose(bool disposing) { if (disposing) { icon.Dispose(); menu.Dispose(); } base.Dispose(disposing); }
}
