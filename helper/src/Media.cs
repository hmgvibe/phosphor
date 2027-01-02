using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using Windows.Media;
using Windows.Media.Control;
using Session = Windows.Media.Control.GlobalSystemMediaTransportControlsSession;
using Status = Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus;

namespace Phosphor;

/// <summary>主電腦正在播放的內容。用的是 Windows 音量面板上那一組媒體控制，所以支援它的播放器都看得到。</summary>
public sealed class Media(Action<JsonObject> send)
{
    private static readonly string[] Browsers = ["chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "zen", "308046b0af4a39cb"];   // 最後一個是 Firefox 的代號
    private GlobalSystemMediaTransportControlsSessionManager? manager;
    private readonly SemaphoreSlim wake = new(0, 1);
    private readonly List<(Session Session, Action Off)> watched = [];
    private Session? current;
    private string sent = "", coverId = "";
    private double sentAt;
    private (double To, DateTime When, DateTimeOffset Stamp)? jump;     // 剛跳轉，播放器還沒更新自己的位置
    private DateTime sentWhen;

    private void Nudge() { try { wake.Release(); } catch (SemaphoreFullException) { } }

    /// <summary>重新連上時，從頭再送一次。</summary>
    public void Resend() { (sent, coverId) = ("", ""); Nudge(); }

    public async Task Run(CancellationToken stop)
    {
        manager ??= await GlobalSystemMediaTransportControlsSessionManager.RequestAsync();
        manager.SessionsChanged += Listen;
        manager.CurrentSessionChanged += OnCurrent;
        Listen(manager, null);
        try
        {
            while (!stop.IsCancellationRequested)
            {
                try { await Report(); }
                catch (Exception e) when (e is not OperationCanceledException) { }   // 播放器剛好關閉時，讀到一半會出錯
                await wake.WaitAsync(TimeSpan.FromSeconds(3), stop);
                await Task.Delay(80, stop);   // 換歌時會連續通知好幾次，合併成一次
            }
        }
        finally
        {
            manager.SessionsChanged -= Listen;
            manager.CurrentSessionChanged -= OnCurrent;
            lock (watched) { watched.ForEach(w => w.Off()); watched.Clear(); }
        }
    }

    private void OnCurrent(GlobalSystemMediaTransportControlsSessionManager m, CurrentSessionChangedEventArgs? _) => Nudge();

    private void Listen(GlobalSystemMediaTransportControlsSessionManager m, SessionsChangedEventArgs? _)
    {
        lock (watched)
        {
            watched.ForEach(w => w.Off());
            watched.Clear();
            foreach (var s in m.GetSessions())
            {
                void Properties(Session a, MediaPropertiesChangedEventArgs b) => Nudge();
                void Playback(Session a, PlaybackInfoChangedEventArgs b) => Nudge();
                void Timeline(Session a, TimelinePropertiesChangedEventArgs b) => Nudge();
                s.MediaPropertiesChanged += Properties;
                s.PlaybackInfoChanged += Playback;
                s.TimelinePropertiesChanged += Timeline;
                watched.Add((s, () => { s.MediaPropertiesChanged -= Properties; s.PlaybackInfoChanged -= Playback; s.TimelinePropertiesChanged -= Timeline; }));
            }
        }
        Nudge();
    }

    /// <summary>正在播放的優先；都沒在播，就用 Windows 認為目前的那一個。</summary>
    private Session? Pick()
    {
        var all = manager!.GetSessions();
        var playing = all.Where(s => s.GetPlaybackInfo().PlaybackStatus == Status.Playing).ToList();
        var main = manager.GetCurrentSession();
        return playing.FirstOrDefault(s => s.SourceAppUserModelId == main?.SourceAppUserModelId) ?? playing.FirstOrDefault() ?? main;
    }

    public static bool IsBrowser(string app) => Browsers.Any(b => app.Contains(b, StringComparison.OrdinalIgnoreCase));

    private (double At, double Length) Place(Session s, bool playing, double rate)
    {
        var t = s.GetTimelineProperties();
        var length = (t.EndTime - t.StartTime).TotalSeconds;
        if (length <= 0) return (0, 0);
        var at = (t.Position - t.StartTime).TotalSeconds;
        // 有些播放器跳轉後好幾秒才更新位置，這段時間先用要求的位置，唱針才不會跳回去
        if (jump is { } j && (t.LastUpdatedTime != j.Stamp || DateTime.UtcNow - j.When > TimeSpan.FromSeconds(10))) jump = null;
        if (jump is { } k) at = k.To + (playing ? (DateTime.UtcNow - k.When).TotalSeconds * rate : 0);
        // 播放器只在變化時更新位置，中間經過的時間要自己加上
        else if (playing && t.LastUpdatedTime.Year > 2000) at += Math.Max(0, (DateTimeOffset.UtcNow - t.LastUpdatedTime).TotalSeconds) * rate;
        return (Math.Clamp(at, 0, length), length);
    }

    private async Task Report()
    {
        var s = current = Pick();
        if (s is null)
        {
            if (sent != "none") send(new() { ["t"] = "media", ["title"] = null });
            (sent, coverId) = ("none", "");
            return;
        }
        var info = s.GetPlaybackInfo();
        var p = await s.TryGetMediaPropertiesAsync();
        var playing = info.PlaybackStatus == Status.Playing;
        var (at, length) = Place(s, playing, info.PlaybackRate ?? 1);
        var cover = p.Thumbnail is null ? null : await Cover.Read(p.Thumbnail);
        var app = s.SourceAppUserModelId ?? "";
        // 瀏覽器把影片也標成音樂，所以沒有封面或封面是橫的，就當作影片
        var video = (info.PlaybackType ?? p.PlaybackType) == MediaPlaybackType.Video || IsBrowser(app) && (cover is null || cover.Wide);
        var message = new JsonObject
        {
            ["t"] = "media", ["title"] = Clip(p.Title), ["artist"] = Clip(p.Artist is { Length: > 0 } a ? a : p.AlbumArtist), ["album"] = Clip(p.AlbumTitle),
            ["kind"] = video ? "video" : "music", ["playing"] = playing, ["length"] = Math.Round(length, 1),
            ["seek"] = info.Controls.IsPlaybackPositionEnabled && length > 0, ["previous"] = info.Controls.IsPreviousEnabled, ["next"] = info.Controls.IsNextEnabled,
            ["cover"] = cover?.Id, ["tone"] = cover?.Tone,
        };
        var text = message.ToJsonString();
        var expected = sentAt + (playing ? (DateTime.UtcNow - sentWhen).TotalSeconds * (info.PlaybackRate ?? 1) : 0);
        if (text == sent && Math.Abs(at - expected) < 1.5) return;   // 只差在正常前進，Surface 自己會算
        (sent, sentAt, sentWhen) = (text, at, DateTime.UtcNow);
        message["at"] = Math.Round(at, 1);
        send(message);
        if (cover is not null && cover.Id != coverId)
        {
            coverId = cover.Id;
            send(new() { ["t"] = "cover", ["id"] = cover.Id, ["data"] = Convert.ToBase64String(cover.Jpeg) });
        }
    }

    private static string Clip(string? s) => s is null ? "" : s.Length > 200 ? s[..200] : s;

    public async Task<bool> Control(string what, double to)
    {
        if (current is not { } s) return false;
        var line = s.GetTimelineProperties();
        var done = what switch
        {
            "play" => await s.TryTogglePlayPauseAsync(),
            "next" => await s.TrySkipNextAsync(),
            "previous" => await s.TrySkipPreviousAsync(),
            "seek" => await s.TryChangePlaybackPositionAsync((line.StartTime + TimeSpan.FromSeconds(Math.Max(0, to))).Ticks),
            _ => false,
        };
        if (done) jump = what == "seek" ? (Math.Max(0, to), DateTime.UtcNow, line.LastUpdatedTime) : null;
        Nudge();
        return done;
    }
}

/// <summary>封面：縮小後送出，並挑出代表色給唱片用。</summary>
public sealed record Cover(string Id, byte[] Jpeg, bool Wide, string Tone)
{
    private static (string Hash, Cover? Cover) last;

    public static async Task<Cover?> Read(Windows.Storage.Streams.IRandomAccessStreamReference source)
    {
        using var stream = await source.OpenReadAsync();
        if (stream.Size is 0 or > 20_000_000) return null;
        using var copy = new MemoryStream();
        await stream.AsStreamForRead().CopyToAsync(copy);
        var raw = copy.ToArray();
        var hash = Convert.ToHexStringLower(SHA256.HashData(raw))[..16];
        if (last.Hash == hash) return last.Cover;
        Cover? made;
        try { made = Make(hash, raw); } catch (ArgumentException) { made = null; }   // 不是圖片
        last = (hash, made);
        return made;
    }

    public static Cover Make(string id, byte[] raw)
    {
        using var image = Image.FromStream(new MemoryStream(raw));
        var scale = Math.Min(1, 900.0 / Math.Max(image.Width, image.Height));
        using var small = new Bitmap(Math.Max(1, (int)(image.Width * scale)), Math.Max(1, (int)(image.Height * scale)), PixelFormat.Format24bppRgb);
        using (var g = Graphics.FromImage(small))
        {
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.DrawImage(image, 0, 0, small.Width, small.Height);
        }
        using var jpeg = new MemoryStream();
        using var quality = new EncoderParameters(1) { Param = { [0] = new EncoderParameter(Encoder.Quality, 86L) } };
        small.Save(jpeg, ImageCodecInfo.GetImageEncoders().First(c => c.FormatID == ImageFormat.Jpeg.Guid), quality);
        return new(id, jpeg.ToArray(), image.Width >= image.Height * 1.4, ToneOf(small));
    }

    /// <summary>最有代表性的顏色：依色相分 24 組，挑鮮豔又占得多的那一組。都是灰色時回傳中性色。</summary>
    private static string ToneOf(Bitmap picture)
    {
        using var tiny = new Bitmap(picture, 40, 40);
        var sums = new double[24, 4];
        for (var y = 0; y < 40; y++)
            for (var x = 0; x < 40; x++)
            {
                var c = tiny.GetPixel(x, y);
                double light = c.GetBrightness(), weight = c.GetSaturation() * (1 - Math.Abs(light * 2 - 1));
                if (weight < .08) continue;
                var i = (int)(c.GetHue() / 15) % 24;
                sums[i, 0] += weight; sums[i, 1] += c.R * weight; sums[i, 2] += c.G * weight; sums[i, 3] += c.B * weight;
            }
        var best = Enumerable.Range(0, 24).MaxBy(i => sums[i, 0]);
        if (sums[best, 0] < 12) return "#9aa7b4";
        double r = sums[best, 1] / sums[best, 0], g = sums[best, 2] / sums[best, 0], b = sums[best, 3] / sums[best, 0];
        var lift = Math.Max(1, 170 / Math.Max(1, Math.Max(r, Math.Max(g, b))));   // 太暗的顏色在深色背景上看不見
        return $"#{(int)Math.Min(255, r * lift):x2}{(int)Math.Min(255, g * lift):x2}{(int)Math.Min(255, b * lift):x2}";
    }
}
