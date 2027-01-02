using System.Text.Json;
using System.Text.Json.Nodes;

namespace Phosphor;

/// <summary>把各種資料接到連線上。沒有連線時什麼都不讀。</summary>
public sealed class Hub : IDisposable
{
    private readonly Store store;
    private readonly Keeper keeper;
    private readonly Media media;
    private readonly Launcher launcher;
    private readonly Games games;
    private CancellationTokenSource? work;
    private volatile bool watched;
    private string audio = "";

    public Hub(Store store, string name, int port = Wire.Port)
    {
        this.store = store;
        games = new(store);
        keeper = new(store, name, Handle, port);
        media = new(keeper.Send);
        launcher = new(store.LaunchFolder, () => { if (keeper.Connected) keeper.Send(launcher!.Message()); AppsChanged?.Invoke(); });
        keeper.Changed += OnLink;
        keeper.Rejected += () => Changed?.Invoke();
    }

    /// <summary>狀態有變，選單要更新。</summary>
    public event Action? Changed;
    /// <summary>啟動台的資料夾有變。</summary>
    public event Action? AppsChanged;
    public bool Connected => keeper.Connected;
    public Game? Game => games.Now;
    public string? Front => games.Front;
    public Frames.State? FrameState { get; private set; }
    public Launcher Launch => launcher;

    public Task Run(CancellationToken stop) => keeper.Run(stop);
    public void Restart() => keeper.Restart();

    private void OnLink(bool on)
    {
        work?.Cancel();
        work = null;
        watched = false;
        if (on)
        {
            work = new();
            audio = "";
            media.Resend();
            keeper.Send(launcher.Message());
            var stop = work.Token;
            _ = Guard(media.Run, stop);
            _ = Guard(Watch, stop);
        }
        Changed?.Invoke();
    }

    /// <summary>讀取資料時出錯，等一下再重新開始，不影響其他資料。</summary>
    private static async Task Guard(Func<CancellationToken, Task> run, CancellationToken stop)
    {
        while (!stop.IsCancellationRequested)
        {
            try { await Task.Run(() => run(stop), stop); }
            catch (OperationCanceledException) { return; }
            catch (Exception) { }
            try { await Task.Delay(5000, stop); } catch (OperationCanceledException) { return; }
        }
    }

    private async Task Watch(CancellationToken stop)
    {
        Usage? usage = null;
        Frames? frames = null;
        Game? told = null;
        var first = true;
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));
        try
        {
            for (var beat = 0; ; beat++)
            {
                if (beat % 2 == 0)
                {
                    var game = games.Check();
                    if (game != told || first)
                    {
                        (told, first) = (game, false);
                        frames?.Dispose();
                        frames = game is null ? null : new(game.Process);
                        FrameState = frames?.Result ?? FrameState;
                        keeper.Send(game is null ? new() { ["t"] = "game", ["name"] = null }
                            : new() { ["t"] = "game", ["name"] = game.Name, ["id"] = Path.GetFileNameWithoutExtension(game.Path).ToLowerInvariant(),
                                ["played"] = (int)Math.Max(0, (DateTime.Now - game.Started).TotalSeconds), ["fps"] = frames!.Result.ToString().ToLowerInvariant() });
                        Changed?.Invoke();
                    }
                }
                if (told is not null || watched)
                {
                    usage ??= new();
                    var message = usage.Read();
                    message["t"] = "stats";
                    if (frames?.Take() is { } second)
                    {
                        message["fps"] = second.Fps;
                        message["gaps"] = new JsonArray(second.First, second.Last);
                    }
                    keeper.Send(message);
                }
                else { usage?.Dispose(); usage = null; }
                if (beat % 2 == 0) ReportAudio();
                await timer.WaitForNextTickAsync(stop);
            }
        }
        finally { frames?.Dispose(); usage?.Dispose(); }
    }

    private void ReportAudio()
    {
        var (volume, muted) = Audio.Read();
        var message = new JsonObject { ["t"] = "audio", ["volume"] = volume, ["muted"] = muted };
        if (message.ToJsonString() is var text && text == audio) return;
        audio = text;
        keeper.Send(message);
    }

    /// <summary>Surface 送來的要求。只有這幾種，其他一律不理。</summary>
    private async Task<JsonObject?> Handle(JsonObject message, CancellationToken stop)
    {
        var what = Pairing.Text(message, "do");
        var to = message["to"] is JsonValue v && v.GetValueKind() == JsonValueKind.Number ? v.GetValue<double>() : 0;
        if (!double.IsFinite(to)) return null;
        string? text = null;
        bool ok;
        switch (what)
        {
            case "beat": return null;
            case "watch": watched = to > 0; return null;
            case "play" or "next" or "previous" or "seek": ok = await media.Control(what, to); break;
            case "volume": ok = Audio.SetVolume((int)Math.Clamp(to, 0, 100)); ReportAudio(); break;
            case "mute": ok = Audio.SetMicrophone(to > 0); ReportAudio(); break;
            case "shot": text = Path.GetFileName(await Shot.Take(games.Now?.Name ?? "")); ok = true; break;
            case "run": ok = Pairing.Text(message, "id") is { } id && launcher.Run(id); break;
            case "edit": launcher.Edit(); ok = true; break;
            default: return null;
        }
        return new() { ["t"] = "done", ["do"] = what, ["ok"] = ok, ["text"] = text };
    }

    public void MarkGame(string path, bool on) => store.MarkGame(path, on);

    public void Dispose() { work?.Cancel(); launcher.Dispose(); }
}
