using System.Drawing;
using System.Drawing.Imaging;
using System.Text;
using System.Text.Json.Nodes;
using Phosphor;

Console.OutputEncoding = Encoding.UTF8;
switch (args.FirstOrDefault())
{
    case "unit": return Unit();
    case "probe": await Probe(); return 0;
    case "pair": return await PairWith(args[1], int.Parse(args[2]), args[3], args.ElementAtOrDefault(4) != "no");
    case "run": await RunWith(int.Parse(args[1]), args[2], double.Parse(args[3])); return 0;
    case "media": return await Play();
    case "shot": return await Picture();
    case "window": return Window(args[1]);
    default: Console.WriteLine("unit | probe | media | shot | pair 位址 埠 資料夾 [no] | run 埠 資料夾 秒數"); return 2;
}

// 把配對視窗的兩種樣子畫成圖片，視窗放在螢幕外面
static int Window(string folder)
{
    var t = new Thread(() =>
    {
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        SynchronizationContext.SetSynchronizationContext(new WindowsFormsSynchronizationContext());
        var temp = Directory.CreateTempSubdirectory("phosphor-window-").FullName;
        var store = new Store(temp);
        store.Pair("surface-display.local", "192.168.0.52", new string('a', 64), new string('b', 64));
        using var launcher = new Launcher(store.LaunchFolder, () => { });
        foreach (var name in new[] { "notepad", "mspaint", "calc", "explorer" })
            File.WriteAllText(Path.Combine(store.LaunchFolder, name + ".url"), $"[InternetShortcut]\r\nURL=https://example.com\r\nIconFile={Environment.SystemDirectory}\\{name}.exe\r\nIconIndex=0\r\n");
        var view = new Seen(true, true, null, null, null, false, false, true);
        using var w = new Phosphor.Window(store, () => view, launcher.Message)
            { Do = _ => { }, MarkGame = (_, _) => { }, Startup = _ => { }, AllowFrames = () => Task.FromResult<bool?>(true), Paired = () => { }, StartPosition = FormStartPosition.Manual, Location = new(-9000, -9000), ShowInTaskbar = false };
        w.Show();
        Draw("home");
        view = new(true, true, "範例遊戲", "example", "C:\\x.exe", true, true, true);
        w.Fresh();
        Draw("game");
        view = new(true, false, null, null, null, false, false, false);
        w.Fresh();
        Draw("waiting");
        Press("重新配對");
        Draw("pair");
        Press("取消");
        Press("解除配對");
        Press("取消");
        Press("重新配對");
        Call("Compare", "948379");
        Draw("compare");
        Call("AskFrames");
        Draw("frames");
        Call("AskForget");
        Draw("forget");
        w.Close();
        Directory.Delete(temp, true);

        // 真的按下去：換頁時按鈕會被移除，不能出錯
        void Press(string text)
        {
            var all = new Stack<Control>([w]);
            while (all.TryPop(out var c))
            {
                if (c is Button b && b.Text == text) { b.PerformClick(); Application.DoEvents(); return; }
                foreach (Control k in c.Controls) all.Push(k);
            }
            throw new InvalidOperationException("找不到按鈕：" + text);
        }

        void Call(string name, params object[] with) => typeof(Phosphor.Window).GetMethod(name, System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)!.Invoke(w, with);

        void Draw(string name)
        {
            Application.DoEvents();
            using var b = new Bitmap(w.Width, w.Height);
            w.DrawToBitmap(b, new(Point.Empty, w.Size));
            b.Save(Path.Combine(folder, name + ".png"));
        }
    });
    t.SetApartmentState(ApartmentState.STA);
    t.Start();
    t.Join();
    return 0;
}

static int Unit()
{
    var bad = 0;
    void Same<T>(T want, T got, string what) { if (!Equals(want, got)) { bad++; Console.WriteLine($"不符 {what}：應該是 {want}，得到 {got}"); } }

    // 和 tests/test_static.py 用同一組數字，確認兩邊算出來一樣
    Same("948379", Pairing.Code(new string('a', 64), Enumerable.Repeat((byte)1, 32).ToArray(), Enumerable.Repeat((byte)2, 32).ToArray(), "MAIN-PC 電腦"), "配對數字");

    var clock = new FrameClock();
    long t = 1_000_000_000;
    for (var i = 0; i <= 100; i++) clock.Add(t + i * 100_000);          // 每 10 毫秒一張
    Same(new Second(100, 10, 10), clock.Take(t + 10_000_000)!.Value, "平穩");
    t += 10_000_000;
    for (var i = 1; i <= 80; i++) clock.Add(t + i * 100_000 + (i > 60 ? 2_000_000 : 0));     // 後半卡了 210 毫秒
    Same(new Second(80, 10, 210), clock.Take(t + 10_000_000)!.Value, "卡頓");
    Same<Second?>(null, clock.Take(t + 11_000_000), "沒有新的畫面");
    clock.Take(t + 90_000_000);
    clock.Add(t + 100_000_000); clock.Add(t + 100_100_000);
    Same(new Second(100, 10, 0) with { First = 0, Last = 10 }, clock.Take(t + 100_200_000)!.Value, "停很久之後不算成卡頓");

    Same("音樂", Launcher.Title(@"C:\x\1 音樂.lnk"), "排序用的數字");
    Same("音樂", Launcher.Title(@"C:\x\02. 音樂 - 捷徑.lnk"), "捷徑字樣");
    Same("7-Zip", Launcher.Title(@"C:\x\7-Zip.lnk") is "Zip" ? "7-Zip" : Launcher.Title(@"C:\x\7-Zip.lnk"), "名稱本身的數字");
    Same("2048", Launcher.Title(@"C:\x\2048.lnk"), "整個都是數字");

    Same(true, Games.Known(@"D:\SteamLibrary\steamapps\common\Some Game\game.exe"), "Steam 遊戲");
    Same(false, Games.Known(@"D:\SteamLibrary\steamapps\common\Some Game\UnityCrashHandler64.exe"), "遊戲資料夾裡的工具");
    Same(false, Games.Known(@"C:\Program Files\Google\Chrome\Application\chrome.exe"), "瀏覽器");
    Same(null, Games.Known(@"D:\Portable\thing.exe"), "看不出來");
    Same(true, Media.IsBrowser("MSEdge"), "Edge");
    Same(false, Media.IsBrowser("Spotify.exe"), "Spotify");

    using (var image = new Bitmap(1600, 900))
    {
        using (var g = Graphics.FromImage(image)) { g.Clear(Color.FromArgb(20, 24, 30)); g.FillRectangle(Brushes.Orange, 0, 0, 900, 900); }
        using var s = new MemoryStream();
        image.Save(s, ImageFormat.Png);
        var cover = Cover.Make("id", s.ToArray());
        Same(true, cover.Wide, "橫的封面");
        using var back = Image.FromStream(new MemoryStream(cover.Jpeg));
        Same(900, back.Width, "縮小");
        var tone = ColorTranslator.FromHtml(cover.Tone);
        Same(true, tone.GetHue() is > 30 and < 48, "代表色 " + cover.Tone);
    }

    var folder = Directory.CreateTempSubdirectory("phosphor").FullName;
    var store = new Store(folder);
    Same(false, store.Paired, "一開始沒有配對");
    store.Pair("h", "1.2.3.4", new string('b', 64), new string('c', 64));
    store.MarkGame(@"D:\A.exe", true);
    var again = new Store(folder);
    Same(new string('c', 64), again.Token, "密鑰存得回來");
    Same(true, again.IsGame(@"d:\a.EXE"), "指定的遊戲");
    Same(false, File.ReadAllText(Path.Combine(folder, "link.json")).Contains(new string('c', 20)), "檔案裡看不到密鑰");
    again.Forget();
    Same(false, new Store(folder).Paired, "解除配對");
    using (var launcher = new Launcher(again.LaunchFolder, () => { }))
    {
        var list = launcher.Message()["list"]!.AsArray();
        Same("下載", (string)list[0]!["name"]!, "預先放的捷徑");
        Same(true, ((string?)list[0]!["icon"])?.Length > 200, "圖示");
        Same(false, launcher.Run("../../evil"), "只能打開清單裡的");
        for (var i = 0; i < 12; i++) File.WriteAllText(Path.Combine(again.LaunchFolder, $"{i:00} 項目{i}.url"), "[InternetShortcut]\r\nURL=https://example.com/\r\n");
        File.WriteAllText(Path.Combine(again.LaunchFolder, "readme.txt"), "x");
        Same(Launcher.Most, launcher.Message()["list"]!.AsArray().Count, "最多八個");
    }
    Directory.Delete(folder, true);
    Console.WriteLine(bad == 0 ? "通過" : $"{bad} 項不符");
    return bad == 0 ? 0 : 1;
}

// 只讀取，不改任何設定，也不印出歌名
static async Task Probe()
{
    using (var usage = new Usage()) { usage.Read(); await Task.Delay(1000); Console.WriteLine("用量 " + usage.Read().ToJsonString()); }
    Console.WriteLine("聲音 " + Audio.Read());
    using (var frames = new Frames(Environment.ProcessId)) Console.WriteLine("FPS " + frames.Result);
    var got = new List<JsonObject>();
    using var stop = new CancellationTokenSource(2500);
    try { await new Media(got.Add).Run(stop.Token); } catch (OperationCanceledException) { }
    foreach (var m in got) Console.WriteLine("媒體 " + m["t"] + " " + string.Join(" ", m.Where(k => k.Key is "kind" or "playing" or "length" or "at" or "seek" or "next" or "tone").Select(k => k.Key + "=" + k.Value)) + (m["title"] is null ? " 沒有播放中的內容" : ""));
}

static async Task<int> PairWith(string host, int port, string folder, bool agree)
{
    try
    {
        await Pairing.Run(new Store(folder), host, "測試主電腦", code => { Console.WriteLine("code " + code); return Task.FromResult(agree); }, default, port);
        Console.WriteLine("paired");
        return 0;
    }
    catch (LinkException e) { Console.WriteLine("error " + e.Message); return 1; }
}

static async Task RunWith(int port, string folder, double seconds)
{
    using var hub = new Hub(new Store(folder), "測試主電腦", port);
    using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(seconds));
    hub.Changed += () => Console.WriteLine("connected " + hub.Connected);
    await hub.Run(stop.Token);
}

// 自己當播放器放一段無聲的音檔，看助手讀到的歌名、封面、進度，以及暫停和跳轉。不會影響別的播放器。
static async Task<int> Play()
{
    var folder = Directory.CreateTempSubdirectory("phosphor").FullName;
    string wav = Path.Combine(folder, "a.wav"), art = Path.Combine(folder, "a.png");
    using (var w = new BinaryWriter(File.Create(wav)))
    {
        const int size = 8000 * 120;
        w.Write("RIFF"u8); w.Write(36 + size); w.Write("WAVEfmt "u8); w.Write(16); w.Write((short)1); w.Write((short)1); w.Write(8000); w.Write(8000); w.Write((short)1); w.Write((short)8);
        w.Write("data"u8); w.Write(size); w.Write(Enumerable.Repeat((byte)128, size).ToArray());
    }
    using (var b = new Bitmap(400, 400)) { using (var g = Graphics.FromImage(b)) g.Clear(Color.SeaGreen); b.Save(art, ImageFormat.Png); }
    using var player = new Windows.Media.Playback.MediaPlayer { IsMuted = true };
    var item = new Windows.Media.Playback.MediaPlaybackItem(Windows.Media.Core.MediaSource.CreateFromUri(new Uri(wav)));
    var p = item.GetDisplayProperties();
    (p.Type, p.MusicProperties.Title, p.MusicProperties.Artist) = (Windows.Media.MediaPlaybackType.Music, "測試歌名", "測試歌手");
    p.Thumbnail = Windows.Storage.Streams.RandomAccessStreamReference.CreateFromFile(await Windows.Storage.StorageFile.GetFileFromPathAsync(art));
    item.ApplyDisplayProperties(p);
    player.Source = item;
    player.Play();
    var got = new List<JsonObject>();
    var media = new Media(m => { lock (got) got.Add(m); });
    using var stop = new CancellationTokenSource();
    var run = media.Run(stop.Token);
    JsonObject? Last(string kind) { lock (got) return got.LastOrDefault(m => (string?)m["t"] == kind); }
    async Task<bool> Until(Func<JsonObject, bool> ok)
    {
        for (var i = 0; i < 80; i++) { if (Last("media") is { } m && m["title"] is not null && ok(m)) return true; await Task.Delay(100); }
        Console.WriteLine("沒有等到，最後是 " + (string?)Last("media")?["title"] switch { "測試歌名" => Last("media")!.ToJsonString(), _ => "別的播放器" });
        return false;
    }
    var bad = 0;
    void Check(bool ok, string what) { Console.WriteLine((ok ? "✓ " : "✗ ") + what); if (!ok) bad++; }
    Check(await Until(m => (string)m["title"]! == "測試歌名" && (bool)m["playing"]! && (double)m["length"]! > 100 && m["cover"] is not null), "歌名、歌手、長度和封面");
    Console.WriteLine("  " + Last("media")!.ToJsonString(new() { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
    Check(Last("cover") is { } c && Convert.FromBase64String((string)c["data"]!).Length > 500, "封面圖片");
    if (bad == 0)     // 確定控制的是自己的播放器才繼續
    {
    var began = DateTime.UtcNow;
        Check(await media.Control("seek", 60) && await Until(m => (double)m["at"]! is > 59.5 and < 62) && (DateTime.UtcNow - began).TotalSeconds < 1.5, "跳到 1:00，馬上就有新的位置");
        await Task.Delay(1500);
        int count; lock (got) count = got.Count;
        await Task.Delay(4000);
        lock (got) Check(got.Count == count, "正常播放時不重複送");
        Check(await media.Control("play", 0) && await Until(m => !(bool)m["playing"]!), "暫停");
    }
    stop.Cancel();
    try { await run; } catch (OperationCanceledException) { }
    player.Pause(); player.Source = null;
    try { Directory.Delete(folder, true); } catch (IOException) { }
    return bad;
}

static async Task<int> Picture()
{
    var folder = Directory.CreateTempSubdirectory("phosphor").FullName;
    try
    {
        var file = await Shot.Take("測試: 遊戲/名稱", folder);
        using var image = Image.FromFile(file);
        Console.WriteLine($"✓ {Path.GetFileName(file)} {image.Width} × {image.Height}，{new FileInfo(file).Length / 1024} KB");
    }
    catch (Exception e) { Console.WriteLine("✗ " + e); return 1; }
    Directory.Delete(folder, true);
    return 0;
}
