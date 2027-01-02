using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Phosphor;

/// <summary>助手的設定：配對資料和哪些程式算遊戲。配對用的密鑰用 Windows 帳號加密，別的帳號或別台電腦讀不出來。</summary>
public sealed class Store
{
    public const string DefaultHost = "surface-display.local";
    private readonly object gate = new();
    private readonly string file;
    private JsonObject data = [];

    public Store(string? folder = null)
    {
        Folder = folder ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Phosphor");
        file = Path.Combine(Folder, "link.json");
        Directory.CreateDirectory(Folder);
        try { data = JsonNode.Parse(File.ReadAllText(file)) as JsonObject ?? []; }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { }
    }

    public string Folder { get; }
    public string LaunchFolder => Path.Combine(Folder, "啟動台");
    public string Host => Text("host") is { Length: > 0 } h ? h : DefaultHost;
    /// <summary>上次連上的位址。名稱暫時查不到時還能連。</summary>
    public string? LastAddress { get => Text("address"); set => Set("address", value); }
    public string? Fingerprint => Text("fingerprint");
    public bool Paired => Fingerprint is { Length: 64 } && Token is not null;

    public string? Token
    {
        get
        {
            try { return Text("token") is { } t ? Convert.ToHexStringLower(ProtectedData.Unprotect(Convert.FromBase64String(t), null, DataProtectionScope.CurrentUser)) : null; }
            catch (Exception e) when (e is CryptographicException or FormatException) { return null; }
        }
    }

    public void Pair(string host, string address, string fingerprint, string token)
    {
        lock (gate)
        {
            data["host"] = host;
            data["address"] = address;
            data["fingerprint"] = fingerprint;
            data["token"] = Convert.ToBase64String(ProtectedData.Protect(Convert.FromHexString(token), null, DataProtectionScope.CurrentUser));
            Save();
        }
    }

    public void Forget()
    {
        lock (gate)
        {
            foreach (var k in new[] { "host", "address", "fingerprint", "token" }) data.Remove(k);
            Save();
        }
    }

    /// <summary>使用者指定的：true 是遊戲，false 不是，null 沒有指定。</summary>
    public bool? IsGame(string path)
    {
        lock (gate) return data["games"]?[path.ToLowerInvariant()] is JsonValue v && v.TryGetValue<bool>(out var on) ? on : null;
    }

    public void MarkGame(string path, bool on)
    {
        lock (gate)
        {
            if (data["games"] is not JsonObject games) data["games"] = games = [];
            games[path.ToLowerInvariant()] = on;
            Save();
        }
    }

    private string? Text(string key) { lock (gate) return data[key] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null; }

    private void Set(string key, string? value)
    {
        lock (gate)
        {
            if (Text(key) == value) return;
            data[key] = value;
            Save();
        }
    }

    private void Save()
    {
        try
        {
            File.WriteAllText(file + ".new", data.ToJsonString(new() { WriteIndented = true }));
            File.Move(file + ".new", file, true);   // 寫到一半斷電也不會留下壞掉的設定
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }
}
