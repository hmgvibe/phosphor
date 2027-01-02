using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Channels;

namespace Phosphor;

public sealed class LinkException(string message) : Exception(message);

/// <summary>和 Surface 的一條加密連線，一行是一則 JSON。由主電腦連出去，所以 Windows 不必開放任何連接埠。</summary>
public sealed class Wire : IDisposable
{
    public const int Port = 8560;
    private const int Longest = 256 * 1024;
    private readonly TcpClient tcp;
    private readonly SslStream ssl;
    private readonly SemaphoreSlim sending = new(1, 1);
    private readonly byte[] buffer = new byte[16 * 1024];
    private int have, at;

    private Wire(TcpClient tcp, SslStream ssl, string fingerprint) => (this.tcp, this.ssl, Fingerprint) = (tcp, ssl, fingerprint);

    public string Fingerprint { get; }
    public string Address => ((IPEndPoint)tcp.Client.RemoteEndPoint!).Address.MapToIPv4().ToString();

    /// <summary>expected：配對過的憑證指紋。不符就中止，密鑰不會送出去。配對時是 null，改由使用者比對數字。</summary>
    public static async Task<Wire> Connect(string host, string? expected, CancellationToken stop, int port = Port)
    {
        var tcp = new TcpClient(AddressFamily.InterNetwork) { NoDelay = true };
        try
        {
            using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
            limit.CancelAfter(TimeSpan.FromSeconds(6));
            await tcp.ConnectAsync(host, port, limit.Token);
            string seen = "";
            var ssl = new SslStream(tcp.GetStream(), false);
            await ssl.AuthenticateAsClientAsync(new SslClientAuthenticationOptions
            {
                TargetHost = "phosphor",
                EnabledSslProtocols = SslProtocols.Tls13,
                // Surface 的憑證是自己簽的，不看發行者，只看是不是配對時的那一張
                RemoteCertificateValidationCallback = (_, cert, _, _) =>
                {
                    seen = cert is null ? "" : Convert.ToHexStringLower(SHA256.HashData(cert.GetRawCertData()));
                    return seen.Length == 64 && (expected is null || CryptographicOperations.FixedTimeEquals(Encoding.ASCII.GetBytes(seen), Encoding.ASCII.GetBytes(expected)));
                },
            }, limit.Token);
            return new Wire(tcp, ssl, seen);
        }
        catch { tcp.Dispose(); throw; }
    }

    public async Task Send(JsonObject message, CancellationToken stop)
    {
        var bytes = Encoding.UTF8.GetBytes(message.ToJsonString() + "\n");
        await sending.WaitAsync(stop);
        try { await ssl.WriteAsync(bytes, stop); await ssl.FlushAsync(stop); }
        finally { sending.Release(); }
    }

    /// <summary>下一則訊息；對方關閉時是 null。太久沒有消息就當作斷線。</summary>
    public async Task<JsonObject?> Receive(CancellationToken stop, int seconds = 20)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
        limit.CancelAfter(TimeSpan.FromSeconds(seconds));
        var line = new MemoryStream();
        while (true)
        {
            var end = Array.IndexOf(buffer, (byte)'\n', at, have - at);
            line.Write(buffer, at, (end < 0 ? have : end) - at);
            if (line.Length > Longest) throw new LinkException("收到太長的訊息。");
            if (end >= 0)
            {
                at = end + 1;
                try { return JsonNode.Parse(line.ToArray()) as JsonObject ?? throw new LinkException("收到看不懂的訊息。"); }
                catch (JsonException) { throw new LinkException("收到看不懂的訊息。"); }
            }
            at = 0;
            have = 0;
            have = await ssl.ReadAsync(buffer, limit.Token);
            if (have == 0) return null;
        }
    }

    public void Dispose() { ssl.Dispose(); tcp.Dispose(); sending.Dispose(); }
}

/// <summary>
/// 配對。兩邊各出一個亂數，和對方的憑證一起算出六位數，由使用者比對。
/// Surface 先交出自己亂數的雜湊才看得到我們的，所以夾在中間的人沒辦法湊出一樣的數字，只能猜一次（百萬分之一）。
/// </summary>
public static class Pairing
{
    public static string Code(string fingerprint, byte[] ours, byte[] theirs, string name)
    {
        var hash = SHA256.HashData([.. "phosphor-link-1|"u8, .. Convert.FromHexString(fingerprint), .. ours, .. theirs, .. Encoding.UTF8.GetBytes(name)]);
        var number = ((ulong)hash[0] << 40 | (ulong)hash[1] << 32 | (ulong)hash[2] << 24 | (ulong)hash[3] << 16 | (ulong)hash[4] << 8 | hash[5]) % 1_000_000;
        return number.ToString("000000");
    }

    /// <summary>confirm：顯示數字並等使用者決定。成功就存進 store。</summary>
    public static async Task Run(Store store, string host, string name, Func<string, Task<bool>> confirm, CancellationToken stop, int port = Wire.Port)
    {
        using var wire = await Open(host, stop, port);
        await wire.Send(new() { ["pair"] = 1, ["name"] = name }, stop);
        var first = await wire.Receive(stop) ?? throw new LinkException("Surface 中斷了連線。");
        if (Text(first, "error") is { } problem) throw new LinkException(Explain(problem));
        var promise = Hex(first, "commit", 32);
        var ours = RandomNumberGenerator.GetBytes(32);
        await wire.Send(new() { ["nonce"] = Convert.ToHexStringLower(ours) }, stop);
        var theirs = Hex(await wire.Receive(stop) ?? throw new LinkException("Surface 中斷了連線。"), "nonce", 32);
        if (!CryptographicOperations.FixedTimeEquals(SHA256.HashData(theirs), promise)) throw new LinkException("配對資料不一致，已停止。");
        if (!await confirm(Code(wire.Fingerprint, ours, theirs, name)))
        {
            await wire.Send(new() { ["agree"] = false }, stop);
            throw new LinkException("已取消配對。");
        }
        await wire.Send(new() { ["agree"] = true }, stop);
        var last = await wire.Receive(stop, 180) ?? throw new LinkException("Surface 中斷了連線。");
        if (Text(last, "error") is { } late) throw new LinkException(Explain(late));
        store.Pair(host, wire.Address, wire.Fingerprint, Convert.ToHexStringLower(Hex(last, "token", 32)));
    }

    private static async Task<Wire> Open(string host, CancellationToken stop, int port)
    {
        try { return await Wire.Connect(host, null, stop, port); }
        catch (Exception e) when (e is SocketException or IOException or AuthenticationException || e is OperationCanceledException && !stop.IsCancellationRequested)
        { throw new LinkException("找不到 Surface。請在 Surface 的「主電腦」頁按「配對連接助手」，並確認兩台在同一個網路。"); }
    }

    private static string Explain(string code) => code switch
    {
        "closed" => "Surface 沒有在等待配對。請先在 Surface 的「主電腦」頁按「配對連接助手」。",
        "refused" => "Surface 上選了「不同」，配對已取消。",
        "late" => "等太久了，請重新配對。",
        _ => "Surface 沒有接受配對。",
    };

    internal static string? Text(JsonObject o, string key) => o[key] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null;

    private static byte[] Hex(JsonObject o, string key, int length)
    {
        try { if (Text(o, key) is { } s && s.Length == length * 2) return Convert.FromHexString(s); }
        catch (FormatException) { }
        throw new LinkException("Surface 的回應不正確。");
    }
}

/// <summary>保持連線：Surface 打開陪伴模式時才連得上，沒開就每 5 秒試一次。</summary>
public sealed class Keeper(Store store, string name, Func<JsonObject, CancellationToken, Task<JsonObject?>> handle, int port = Wire.Port)
{
    private Channel<JsonObject>? queue;
    private CancellationTokenSource? current;
    public static readonly TimeSpan Wait = TimeSpan.FromSeconds(5);

    /// <summary>連上或中斷時呼叫。</summary>
    public event Action<bool>? Changed;
    /// <summary>Surface 說它不認得這台主電腦，要重新配對。</summary>
    public event Action? Rejected;
    public bool Connected => queue is not null;

    /// <summary>送給 Surface。沒有連線，或它收得太慢時就丟掉舊的。</summary>
    public void Send(JsonObject message) => queue?.Writer.TryWrite(message);

    /// <summary>換了配對對象，重新連線。</summary>
    public void Restart() => current?.Cancel();

    public async Task Run(CancellationToken stop)
    {
        while (!stop.IsCancellationRequested)
        {
            if (store.Paired)
                try { await Session(stop); }
                catch (Exception e) when (e is SocketException or IOException or AuthenticationException or LinkException or OperationCanceledException or ObjectDisposedException) { }
            try { await Task.Delay(Wait, stop); } catch (OperationCanceledException) { }
        }
    }

    private async Task<Wire> Reach(CancellationToken stop)
    {
        try { return await Wire.Connect(store.Host, store.Fingerprint, stop, port); }
        catch (Exception e) when (e is SocketException or IOException && store.LastAddress is { } last && last != store.Host)
        { return await Wire.Connect(last, store.Fingerprint, stop, port); }
    }

    private async Task Session(CancellationToken stop)
    {
        using var wire = await Reach(stop);
        await wire.Send(new() { ["hello"] = 1, ["name"] = name, ["token"] = store.Token }, stop);
        var answer = await wire.Receive(stop) ?? throw new LinkException("中斷");
        if (Pairing.Text(answer, "error") == "unpaired") { Rejected?.Invoke(); return; }
        if (answer["ok"] is null) return;
        store.LastAddress = wire.Address;
        using var life = CancellationTokenSource.CreateLinkedTokenSource(stop);
        var mine = Channel.CreateBounded<JsonObject>(new BoundedChannelOptions(64) { FullMode = BoundedChannelFullMode.DropOldest });
        (current, queue) = (life, mine);
        Changed?.Invoke(true);
        try
        {
            var tasks = new[] { Write(wire, mine, life.Token), Read(wire, life.Token) };
            await await Task.WhenAny(tasks);
        }
        finally
        {
            queue = null;
            current = null;
            life.Cancel();
            Changed?.Invoke(false);
        }
    }

    private static async Task Write(Wire wire, Channel<JsonObject> queue, CancellationToken stop)
    {
        while (true)
        {
            using var quiet = CancellationTokenSource.CreateLinkedTokenSource(stop);
            quiet.CancelAfter(TimeSpan.FromSeconds(5));
            JsonObject next;
            try { next = await queue.Reader.ReadAsync(quiet.Token); }
            catch (OperationCanceledException) when (!stop.IsCancellationRequested) { next = new() { ["t"] = "beat" }; }   // Surface 會回一則，兩邊都知道對方還在
            await wire.Send(next, stop);
        }
    }

    private async Task Read(Wire wire, CancellationToken stop)
    {
        while (await wire.Receive(stop) is { } message)
            if (message["do"] is not null)
                _ = Answer(message, stop);
    }

    private async Task Answer(JsonObject message, CancellationToken stop)
    {
        try { if (await handle(message, stop) is { } reply) Send(reply); }
        catch (OperationCanceledException) { }
        catch (Exception e) { Send(new() { ["t"] = "done", ["do"] = message["do"]?.DeepClone(), ["ok"] = false, ["text"] = e.Message }); }
    }
}
