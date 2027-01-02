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
    private readonly ContextMenuStrip menu = new() { ShowImageMargin = false, Font = new Font("Microsoft JhengHei UI", 10) };
    private readonly CancellationTokenSource stop = new();
    private readonly SynchronizationContext ui;
    private PairWindow? pairing;

    public Tray(Store store)
    {
        this.store = store;
        ui = SynchronizationContext.Current ?? new WindowsFormsSynchronizationContext();
        hub = new(store, Environment.MachineName);
        hub.Changed += () => ui.Post(_ => Describe(), null);
        menu.Opening += (_, e) => { Fill(); e.Cancel = false; };
        icon = new() { Icon = LoadIcon(), ContextMenuStrip = menu, Visible = true };
        icon.MouseClick += (_, e) => { if (e.Button == MouseButtons.Left && !store.Paired) Pair(); };
        Describe();
        _ = hub.Run(stop.Token);
        if (!store.Paired) ui.Post(_ => Pair(), null);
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
        menu.Items.Add(new ToolStripMenuItem(Status) { Enabled = false });
        menu.Items.Add(new ToolStripSeparator());
        Add(store.Paired ? "重新配對…" : "和 Surface 配對…", Pair);
        Add("編輯啟動台（放捷徑的資料夾）", hub.Launch.Edit);
        Add("打開截圖資料夾", () => { Directory.CreateDirectory(Shot.Folder); Open(Shot.Folder); });
        if (hub.Game is { } game) Add($"「{Short(game.Name)}」不是遊戲", () => hub.MarkGame(game.Path, false));
        else if (hub.Connected && hub.Front is { } front && Games.Known(front) is null) Add($"把「{Short(Path.GetFileNameWithoutExtension(front))}」當成遊戲", () => hub.MarkGame(front, true));
        if (!CanReadFrames()) Add("允許讀取 FPS…", AllowFrames);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(new ToolStripMenuItem("登入 Windows 時啟動", null, (_, _) => Startup(!StartsUp())) { Checked = StartsUp(), CheckOnClick = false });
        if (store.Paired) Add("解除配對", Forget);
        Add("結束", Quit);
    }

    private void Add(string text, Action act) => menu.Items.Add(text, null, (_, _) => act());
    private static string Short(string s) => s.Length > 20 ? s[..20] + "…" : s;
    private static void Open(string what) { using var _ = Process.Start(new ProcessStartInfo(what) { UseShellExecute = true }); }

    private void Pair()
    {
        if (pairing is not null) { pairing.Activate(); return; }
        pairing = new(store);
        pairing.FormClosed += (_, _) => { pairing = null; hub.Restart(); Describe(); };
        pairing.Show();
        pairing.Activate();
    }

    private void Forget()
    {
        if (MessageBox.Show("解除後，Surface 的陪伴模式就看不到這台主電腦的資料，之後可以再配對。", Title, MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return;
        store.Forget();
        hub.Restart();
        Describe();
    }

    /// <summary>「效能記錄使用者」群組，登入時就決定了，所以加入後要重新登入。</summary>
    private static bool CanReadFrames()
    {
        using var me = WindowsIdentity.GetCurrent();
        return new WindowsPrincipal(me).IsInRole(WindowsBuiltInRole.Administrator) || me.Groups?.Contains(new SecurityIdentifier("S-1-5-32-559")) == true;
    }

    private static void AllowFrames()
    {
        if (MessageBox.Show("Windows 規定，帳號要在「效能記錄使用者」群組裡，才能讀取遊戲每秒的畫面數。\n\n按「確定」會把你的帳號加進去，Windows 會再請你確認一次。完成後要登出再登入才會生效。\n\n這個群組只能讀取效能資料，不會讓助手得到系統管理員權限。", Title, MessageBoxButtons.OKCancel, MessageBoxIcon.Information) != DialogResult.OK) return;
        using var me = WindowsIdentity.GetCurrent();
        // 用代號而不是名稱，各種語言的 Windows 都一樣
        var script = $"try {{ Add-LocalGroupMember -SID 'S-1-5-32-559' -Member '{me.User!.Value}' -ErrorAction Stop }} catch {{ if ($_.FullyQualifiedErrorId -notlike 'MemberExists*') {{ exit 1 }} }}";
        try
        {
            using var p = Process.Start(new ProcessStartInfo("powershell.exe", $"-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand {Convert.ToBase64String(System.Text.Encoding.Unicode.GetBytes(script))}") { UseShellExecute = true, Verb = "runas", WindowStyle = ProcessWindowStyle.Hidden })!;
            p.WaitForExit(30000);
            MessageBox.Show(p.HasExited && p.ExitCode == 0 ? "完成了。登出 Windows 再登入後，就能讀取 FPS。" : "沒有成功，設定沒有改變。", Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
        catch (System.ComponentModel.Win32Exception) { }     // 在 Windows 的確認視窗按了「否」
    }

    private static bool StartsUp() { using var k = Registry.CurrentUser.OpenSubKey(RunKey); return k?.GetValue(RunName) is string; }

    private static void Startup(bool on)
    {
        using var k = Registry.CurrentUser.CreateSubKey(RunKey);
        if (on) k.SetValue(RunName, $"\"{Environment.ProcessPath}\""); else k.DeleteValue(RunName, false);
    }

    private void Quit() { icon.Visible = false; stop.Cancel(); hub.Dispose(); ExitThread(); }

    protected override void Dispose(bool disposing) { if (disposing) { icon.Dispose(); menu.Dispose(); } base.Dispose(disposing); }
}

/// <summary>配對視窗：連上後顯示六位數，和 Surface 上的比對。</summary>
internal sealed class PairWindow : Form
{
    private static readonly Color Ground = Color.FromArgb(0x10, 0x14, 0x18), Control = Color.FromArgb(0x26, 0x2e, 0x37), Ink = Color.FromArgb(0xe8, 0xec, 0xf0), Dim = Color.FromArgb(0x9a, 0xa7, 0xb4), Accent = Color.FromArgb(0x2f, 0x6f, 0xde);
    private readonly Store store;
    private readonly CancellationTokenSource stop = new();
    private readonly Words title, note, code;
    private readonly TextBox host;
    private readonly Button yes, no;
    private TaskCompletionSource<bool>? decision;

    public PairWindow(Store store)
    {
        this.store = store;
        AutoScaleMode = AutoScaleMode.Dpi;
        AutoScaleDimensions = new(96, 96);
        Text = "和 Surface 配對";
        Icon = Tray.LoadIcon();
        ClientSize = new(520, 420);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        (MaximizeBox, MinimizeBox, StartPosition) = (false, false, FormStartPosition.CenterScreen);
        (BackColor, ForeColor, Font) = (Ground, Ink, new Font("Microsoft JhengHei UI", 10.5f));
        title = new() { Left = 36, Top = 28, Width = 448, Height = 44, Font = new Font(Font.FontFamily, 17) };
        note = new() { Left = 36, Top = 84, Width = 448, Height = 136, ForeColor = Dim };
        code = new() { Left = 36, Top = 196, Width = 448, Height = 116, Font = new Font("Segoe UI Light", 46), Center = true, Visible = false };
        host = new() { Left = 36, Top = 244, Width = 448, Text = store.Host, BorderStyle = BorderStyle.FixedSingle, BackColor = Control, ForeColor = Ink, Font = new Font(Font.FontFamily, 13) };
        no = Make("取消", 36, Control);
        yes = Make("開始配對", 268, Accent);
        yes.Click += (_, _) => { if (decision is { } d) d.TrySetResult(true); else _ = Go(); };
        no.Click += (_, _) => { if (decision is { } d) d.TrySetResult(false); else Close(); };
        Controls.AddRange([title, note, host, code, no, yes]);
        AcceptButton = yes;
        Start("和 Surface 配對", "先在 Surface 打開「菜單」→「主電腦」，按「配對連接助手」，再按這裡的「開始配對」。\n\nSurface 的名稱通常不用改，找不到時才改成 IP 位址。");
    }

    private Button Make(string text, int left, Color back)
    {
        var b = new Button { Text = text, Left = left, Top = 332, Width = 216, Height = 52, FlatStyle = FlatStyle.Flat, BackColor = back, ForeColor = Color.White };
        b.FlatAppearance.BorderSize = 0;
        return b;
    }

    private void Start(string head, string text)
    {
        (title.Text, note.Text, decision) = (head, text, null);
        (host.Visible, code.Visible, yes.Visible, yes.Enabled, yes.Text, no.Text) = (true, false, true, true, "開始配對", "取消");
    }

    private async Task Go()
    {
        (yes.Enabled, note.Text) = (false, "正在連線…");
        try
        {
            await Pairing.Run(store, host.Text.Trim() is { Length: > 0 } h ? h : Store.DefaultHost, Environment.MachineName, Compare, stop.Token);
            (title.Text, note.Text) = ("配對完成", "之後 Surface 打開陪伴模式，就會自動連上。\n\n助手會留在右下角的系統匣，按右鍵可以編輯啟動台，或設定登入時啟動。");
            (host.Visible, code.Visible, yes.Visible, no.Text, decision) = (false, false, false, "完成", null);
        }
        catch (OperationCanceledException) { if (!IsDisposed) Start("沒有完成", "等太久沒有回應，請再試一次。"); }
        catch (Exception e) { if (!IsDisposed) Start("沒有完成", e is LinkException ? e.Message : "連線中斷了，請再試一次。"); }
    }

    private async Task<bool> Compare(string number)
    {
        decision = new(TaskCreationOptions.RunContinuationsAsynchronously);
        (title.Text, note.Text) = ("兩邊的數字一樣嗎？", "Surface 上也會出現六位數。一樣就在兩邊都按「相同」；不一樣請按「不同」，可能有別的裝置在中間。");
        (code.Text, code.Visible, host.Visible, yes.Enabled, yes.Text, no.Text) = (number[..3] + " " + number[3..], true, false, true, "相同", "不同");
        var same = await decision.Task.WaitAsync(stop.Token);
        decision = null;
        if (same) (yes.Enabled, note.Text) = (false, "等待你在 Surface 上按「相同」…");
        return same;
    }

    /// <summary>深色的標題列，和視窗裡面一致。</summary>
    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        var dark = 1;
        _ = DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int));
    }

    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr window, int what, ref int value, int size);

    protected override void OnFormClosed(FormClosedEventArgs e) { stop.Cancel(); decision?.TrySetCanceled(); base.OnFormClosed(e); }
}

/// <summary>文字的左緣就是元件的左緣。內建的 Label 會依字級多留空白，大小字放在一起會對不齊。</summary>
internal sealed class Words : Control
{
    public bool Center;
    public Words() => SetStyle(ControlStyles.SupportsTransparentBackColor | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
    protected override void OnTextChanged(EventArgs e) { base.OnTextChanged(e); Invalidate(); }
    protected override void OnPaint(PaintEventArgs e) => TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, ForeColor,
        TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | (Center ? TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine : TextFormatFlags.WordBreak));
}
