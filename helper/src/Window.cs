using System.Text.Json.Nodes;

namespace Phosphor;

/// <summary>視窗要顯示的狀態。App 是可以指定「是不是遊戲」的程式，沒有就不顯示那一列。</summary>
internal sealed record Seen(bool Paired, bool Connected, string? Playing, string? App, string? AppPath, bool IsGame, bool Frames, bool Startup);

/// <summary>助手的視窗：左邊是啟動台，右邊的面板是狀態和設定，和 Surface 的主畫面同一種排法。配對和確認是中間的卡片。</summary>
internal sealed class Window : Form
{
    private readonly Store store;
    private readonly Func<Seen> read;
    private readonly Func<JsonObject> apps;
    private readonly CancellationTokenSource stop = new();
    private readonly System.Windows.Forms.Timer beat = new() { Interval = 2000 };
    private readonly List<Font> fonts = [];
    private TaskCompletionSource<bool>? decision;
    private Action page;
    private Seen? shown;

    /// <summary>按鈕要做的事，由 Tray 提供。</summary>
    public required Action<string> Do;
    public required Action<string, bool> MarkGame;
    public required Action<bool> Startup;
    public required Func<Task<bool?>> AllowFrames;
    public required Action Paired;

    public Window(Store store, Func<Seen> read, Func<JsonObject> apps)
    {
        (this.store, this.read, this.apps, page) = (store, read, apps, Home);
        AutoScaleMode = AutoScaleMode.None;      // 每個元件都用 S() 算好實際大小，換螢幕時整頁重排
        Text = "Phosphor 連接助手";
        Icon = Tray.LoadIcon();
        FormBorderStyle = FormBorderStyle.FixedSingle;
        (MaximizeBox, StartPosition, BackColor, ForeColor) = (false, FormStartPosition.CenterScreen, Look.Ground, Look.Ink);
        beat.Tick += (_, _) => Fresh();
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        Look.Dress(Handle);
        ClientSize = new(S(800), S(532));
        Turn(store.Paired ? Home : Pair);
        beat.Start();
    }

    protected override void OnDpiChanged(DpiChangedEventArgs e)
    {
        base.OnDpiChanged(e);
        ClientSize = new(S(800), S(532));
        page();
    }

    private int S(float n) => (int)Math.Round(n * DeviceDpi / 96);

    private Font F(float px, bool thin = false)
    {
        var f = new Font(thin ? "Segoe UI Light" : Look.Face, S(px), GraphicsUnit.Pixel);
        fonts.Add(f);
        return f;
    }

    private void Turn(Action to) { page = to; to(); }

    /// <summary>清掉目前的頁面。</summary>
    private void Clear()
    {
        foreach (var c in Controls.Cast<Control>().ToArray()) c.Dispose();
        foreach (var f in fonts) f.Dispose();
        fonts.Clear();
        AcceptButton = null;
    }

    private static T Put<T>(Control into, T w, int x, int y, int width, int height) where T : Control
    {
        w.SetBounds(x, y, width, height);
        into.Controls.Add(w);
        return w;
    }

    /// <summary>狀態有變才重排；正在配對或確認時不打斷。</summary>
    public void Fresh(bool force = false)
    {
        if (!IsHandleCreated || page != Home || !force && read() == shown) return;
        Home();
    }

    // ---- 主頁 ----
    private void Home()
    {
        if (!store.Paired) { Turn(Pair); return; }
        var s = shown = read();
        SuspendLayout();
        Clear();
        using (var file = typeof(Window).Assembly.GetManifestResourceStream("logo.png")!)
        using (var logo = Image.FromStream(file))
            Put(this, new PictureBox { Image = new Bitmap(logo), SizeMode = PictureBoxSizeMode.Zoom, BackColor = Look.Ground }, S(40), S(36), S(32f * logo.Width / logo.Height), S(32));

        Put(this, new Words("啟動台", F(22), Look.Ink), S(40), S(112), S(200), S(32));
        Put(this, new Words("在 Surface 往上滑就會出現，最多八個", F(14), Look.Dim), S(40), S(146), S(448), S(22));
        var list = apps()["list"]!.AsArray();
        var small = F(13);
        for (var i = 0; i < Launcher.Most; i++)
        {
            var app = i < list.Count ? list[i] : null;
            Put(this, new Tile((string?)app?["name"] ?? "", Picture((string?)app?["icon"]), small), S(40 + i % 4 * 115), S(184 + i / 4 * 124), S(103), S(112));
        }
        var text = F(15);
        Put(this, new Pill("編輯啟動台", Look.Control, Look.Ink, () => Do("edit")) { Font = text }, S(40), S(444), S(218), S(48));
        Put(this, new Pill("打開截圖資料夾", Look.Control, Look.Ink, () => Do("shots")) { Font = text }, S(270), S(444), S(218), S(48));

        var side = Put(this, new Plate(Look.Panel, S(28)), S(512), S(24), S(264), S(484));
        int left = S(28), wide = S(208), y = S(32);
        Put(side, new Words("●", F(13), s.Connected ? Look.Good : Look.Faint), left, y, S(18), S(20));
        Put(side, new Words(s.Connected ? "已連線" : "等待中", F(14), Look.Dim), left + S(20), y, wide - S(20), S(20));
        y += S(28);
        Put(side, new Words(s.Playing ?? "Surface", F(28), Look.Ink), left, y, wide, S(40));
        y += S(42);
        var note = new Words(s.Playing is not null ? "正在玩這款遊戲" : s.Connected ? "陪伴模式已經打開" : "在 Surface 選「陪伴」再按「連線」，就會自動連上", F(14), Look.Dim, wrap: true);
        Put(side, note, left, y, wide, note.Need(wide));
        y = S(168);
        var (head, tiny) = (F(16), F(13));
        Put(side, new Toggle("登入時啟動", "在背景等待 Surface", s.Startup, tiny, Startup) { Font = head }, left, y, wide, S(48));
        y += S(62);
        if (!s.Frames)
        {
            Put(side, new Words("遊戲 FPS", head, Look.Ink), left, y + S(3), S(130), S(22));
            Put(side, new Words("要先允許讀取", tiny, Look.Dim), left, y + S(26), S(130), S(20));
            Put(side, new Pill("允許…", Look.Control, Look.Ink, () => Turn(AskFrames)) { Font = F(14) }, left + wide - S(76), y + S(6), S(76), S(36));
            y += S(62);
        }
        if (s.App is not null)
            Put(side, new Toggle(s.App, "這是遊戲", s.IsGame, tiny, on => MarkGame(s.AppPath!, on)) { Font = head }, left, y, wide, S(48));
        Put(side, new Pill("重新配對", Look.Control, Look.Ink, () => Turn(Pair)) { Font = text }, left, S(372), wide, S(44));
        Put(side, new Pill("解除配對", Color.Empty, Look.Dim, () => Turn(AskForget)) { Font = F(14) }, left, S(422), wide, S(38));
        ResumeLayout();
    }

    private static Bitmap? Picture(string? data)
    {
        if (data is null) return null;
        using var file = new MemoryStream(Convert.FromBase64String(data));
        using var image = Image.FromStream(file);
        return new(image);
    }

    // ---- 中間的卡片 ----
    /// <summary>標題、說明、中間的元件（可以沒有），以及下面一兩個按鈕。回傳說明和主要按鈕，讓進度可以直接改。</summary>
    private (Words Note, Pill Main) Card(string title, string text, (Func<Control> Make, int Height)? middle, (string Text, Action Act)? cancel, (string Text, Action Act, Color Back) main)
    {
        SuspendLayout();
        Clear();
        int wide = S(408), pad = S(36), y = pad;
        var plate = new Plate(Look.Panel, S(28));
        Put(plate, new Words(title, F(26), Look.Ink), pad, y, wide, S(38));
        y += S(52);
        var note = new Words(text, F(15), Look.Dim, wrap: true);
        Put(plate, note, pad, y, wide, Math.Max(note.Need(wide), S(44)));
        y += note.Height + S(24);
        if (middle is { } m) { Put(plate, m.Make(), pad, y, wide, m.Height); y += m.Height + S(28); }
        var half = cancel is null ? wide : (wide - S(12)) / 2;
        var font = F(16);
        if (cancel is { } c) { var b = Put(plate, new Pill(c.Text, Look.Control, Look.Ink, c.Act) { Font = font }, pad, y, half, S(52)); CancelButton = b; }
        var go = Put(plate, new Pill(main.Text, main.Back, Color.White, main.Act) { Font = font }, pad + wide - half, y, half, S(52));
        y += S(52) + pad;
        Put(this, plate, (ClientSize.Width - wide - pad * 2) / 2, (ClientSize.Height - y) / 2, wide + pad * 2, y);
        AcceptButton = go;
        ResumeLayout();
        return (note, go);
    }

    private void Back() => Turn(Home);

    private void AskForget() => Card("解除配對？", "Surface 的陪伴模式就看不到這台主電腦的資料了，之後可以再配對。", null, ("取消", Back), ("解除配對", () => { Do("forget"); Turn(Pair); }, Look.Danger));

    private void AskFrames() => Card("允許讀取 FPS", "Windows 規定，帳號要在「效能記錄使用者」群組裡，才能讀取遊戲的 FPS。\n\n按「允許」會把你的帳號加進去，Windows 會再請你確認一次。這個群組只能讀取效能資料，不會讓助手得到系統管理員權限。",
        null, ("取消", Back), ("允許", async () =>
        {
            var done = await AllowFrames();
            if (IsDisposed) return;
            if (done is null) Back();        // 在 Windows 的確認視窗按了「否」
            else Turn(() => Card(done == true ? "完成了" : "沒有成功", done == true ? "登出 Windows 再登入後，就能讀取 FPS。" : "設定沒有改變，可以稍後再試。", null, null, ("知道了", Back, Look.Accent)));
        }, Look.Accent));

    // ---- 配對 ----
    private void Pair() => PairStart("和 Surface 配對", "先在 Surface 打開「菜單」→「主電腦」，按「配對連接助手」，再按這裡的「開始配對」。\n\n下面的名稱通常不用改，找不到時才改成 IP 位址。");

    private void PairStart(string title, string text)
    {
        var slot = new Plate(Look.Ground, S(26));
        var host = new TextBox { Text = store.Host, BorderStyle = BorderStyle.None, BackColor = Look.Ground, ForeColor = Look.Ink, AccessibleName = "Surface 的名稱或 IP 位址" };
        Words note = null!;
        Pill go = null!;
        (note, go) = Card(title, text, (() => slot, S(52)), (store.Paired ? "取消" : "稍後再說", () => { if (store.Paired) Back(); else Close(); }), ("開始配對", () => _ = Go(host, note, go), Look.Accent));
        host.Font = F(17);
        Put(slot, host, S(24), (slot.Height - host.PreferredHeight) / 2, slot.Width - S(48), host.PreferredHeight);
    }

    private async Task Go(TextBox host, Words note, Pill go)
    {
        (go.Enabled, go.Text, host.Enabled) = (false, "正在連線…", false);
        page = () => { };       // 配對途中換螢幕時不重排
        try
        {
            await Pairing.Run(store, host.Text.Trim() is { Length: > 0 } h ? h : Store.DefaultHost, Environment.MachineName, Compare, stop.Token);
            Paired();
            Turn(() => Card("配對完成", "之後 Surface 進入陪伴模式，就會自動連上。\n\n關掉視窗後，助手會留在右下角的系統匣。", null, null, ("完成", Back, Look.Accent)));
        }
        catch (OperationCanceledException) { if (!IsDisposed) Turn(() => PairStart("沒有完成", "等太久沒有回應，請再試一次。")); }
        catch (Exception e) { if (!IsDisposed) Turn(() => PairStart("沒有完成", e is LinkException ? e.Message : "連線中斷了，請再試一次。")); }
    }

    private async Task<bool> Compare(string number)
    {
        decision = new(TaskCreationOptions.RunContinuationsAsynchronously);
        var answer = decision;
        var (note, go) = Card("兩邊的數字一樣嗎？", "Surface 上也會出現六位數。一樣就在兩邊都按「相同」；不一樣請按「不同」，可能有別的裝置在中間。", (() => new Words(number[..3] + " " + number[3..], F(72, thin: true), Look.Ink, center: true), S(96)),
            ("不同", () => answer.TrySetResult(false)), ("相同", () => answer.TrySetResult(true), Look.Accent));
        var same = await answer.Task.WaitAsync(stop.Token);
        decision = null;
        if (same && !IsDisposed) (go.Enabled, note.Text) = (false, "等待你在 Surface 上按「相同」…");
        return same;
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        beat.Dispose();
        stop.Cancel();
        decision?.TrySetCanceled();
        base.OnFormClosed(e);
    }

    protected override void Dispose(bool disposing)
    {
        base.Dispose(disposing);
        if (disposing) foreach (var f in fonts) f.Dispose();
    }
}
