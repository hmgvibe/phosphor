using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;

namespace Phosphor;

/// <summary>
/// 啟動台是主電腦上的一個資料夾：放進去的捷徑會照名稱排好，顯示在 Surface 上。
/// Surface 只能指定其中一個來打開，不能傳路徑或參數過來。
/// </summary>
public sealed class Launcher : IDisposable
{
    public const int Most = 8;
    private static readonly string[] Kinds = [".lnk", ".url", ".exe", ".appref-ms"];
    private readonly string folder;
    private readonly FileSystemWatcher watcher;
    private readonly System.Threading.Timer settle;

    public Launcher(string folder, Action changed)
    {
        this.folder = folder;
        if (!Directory.Exists(folder))
        {
            Directory.CreateDirectory(folder);
            Seed();
        }
        settle = new(_ => { try { changed(); } catch (Exception) { } });      // 計時器裡的錯誤會讓整個程式結束
        watcher = new(folder) { NotifyFilter = NotifyFilters.FileName | NotifyFilters.DirectoryName | NotifyFilters.LastWrite };
        foreach (var hook in new Action<FileSystemEventHandler>[] { h => watcher.Changed += h, h => watcher.Created += h, h => watcher.Deleted += h })
            hook((_, _) => settle.Change(600, Timeout.Infinite));
        watcher.Renamed += (_, _) => settle.Change(600, Timeout.Infinite);
        watcher.EnableRaisingEvents = true;
    }

    /// <summary>第一次使用時先放一個，讓人看得懂怎麼用。</summary>
    private void Seed()
    {
        try { File.WriteAllText(Path.Combine(folder, "下載.url"), "[InternetShortcut]\r\nURL=" + new Uri(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads")).AbsoluteUri + "\r\n"); }
        catch (IOException) { }
    }

    private static string Id(string file) => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(Path.GetFileName(file))))[..16];

    private List<string> Files()
    {
        try
        {
            return [.. Directory.EnumerateFiles(folder).Where(f => Kinds.Contains(Path.GetExtension(f).ToLowerInvariant()))
                .Concat(Directory.EnumerateDirectories(folder)).OrderBy(f => Path.GetFileName(f), StringComparer.CurrentCultureIgnoreCase).Take(Most)];
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return []; }
    }

    /// <summary>檔名前面的數字只用來排序，不顯示：「1 音樂」會是「音樂」。</summary>
    public static string Title(string file)
    {
        var name = Directory.Exists(file) ? Path.GetFileName(file) : Path.GetFileNameWithoutExtension(file);
        foreach (var tail in new[] { " - 捷徑", " - 快捷方式", " - Shortcut" }) if (name.EndsWith(tail)) name = name[..^tail.Length];
        var rest = name.TrimStart("0123456789".ToCharArray()).TrimStart(' ', '.', '、', '-', '_');
        return rest.Length > 0 && rest.Length < name.Length && !char.IsLetterOrDigit(name[name.Length - rest.Length - 1]) ? rest : name;
    }

    public JsonObject Message()
    {
        var list = new JsonArray();
        foreach (var f in Files()) list.Add(new JsonObject { ["id"] = Id(f), ["name"] = Title(f), ["icon"] = Shell.Icon(f, 96) });
        return new() { ["t"] = "apps", ["list"] = list };
    }

    public bool Run(string id)
    {
        if (Files().FirstOrDefault(f => Id(f) == id) is not { } file) return false;
        using var _ = Process.Start(new ProcessStartInfo(file) { UseShellExecute = true });
        return true;
    }

    public void Edit() { using var _ = Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true }); }

    public void Dispose() { watcher.Dispose(); settle.Dispose(); }
}

/// <summary>跟檔案總管要圖示，捷徑會得到目標程式的圖示。</summary>
public static class Shell
{
    public static string? Icon(string file, int size)
    {
        IShellItemImageFactory? factory = null;
        nint handle = 0;
        try
        {
            var id = typeof(IShellItemImageFactory).GUID;
            SHCreateItemFromParsingName(file, 0, ref id, out factory);
            if (factory.GetImage(new() { X = size, Y = size }, 0x4, out handle) != 0) return null;     // 只要圖示，不要內容縮圖
            using var picture = WithAlpha(handle);
            using var png = new MemoryStream();
            picture.Save(png, ImageFormat.Png);
            return Convert.ToBase64String(png.ToArray());
        }
        catch (Exception e) when (e is COMException or FileNotFoundException or ArgumentException or ExternalException) { return null; }
        finally
        {
            if (handle != 0) DeleteObject(handle);
            if (factory is not null) Marshal.ReleaseComObject(factory);
        }
    }

    /// <summary>Image.FromHbitmap 會丟掉透明度，所以直接讀像素。</summary>
    private static unsafe Bitmap WithAlpha(nint handle)
    {
        GetObjectW(handle, sizeof(Picture), out var p);
        if (p.Bits == 0 || p.Depth != 32) return Image.FromHbitmap(handle);
        using var borrowed = new Bitmap(p.Width, p.Height, p.Stride, PixelFormat.Format32bppPArgb, p.Bits);
        var copy = new Bitmap(p.Width, p.Height, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(copy)) g.DrawImageUnscaled(borrowed, 0, 0);
        var header = new byte[104];
        if (GetObjectRaw(handle, 104, header) >= 44 && BitConverter.ToInt32(header, 40) > 0) copy.RotateFlip(RotateFlipType.RotateNoneFlipY);     // 高度是正的：最下面一列在前
        return copy;
    }

    [StructLayout(LayoutKind.Sequential)] private struct Size { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] private struct Picture { public int Type, Width, Height, Stride; public ushort Planes, Depth; public nint Bits; }
    [ComImport, Guid("bcc18b79-ba16-442f-80c4-8a59c30c463b"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IShellItemImageFactory { [PreserveSig] int GetImage(Size size, int flags, out nint picture); }
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)] private static extern void SHCreateItemFromParsingName(string path, nint context, ref Guid id, out IShellItemImageFactory item);
    [DllImport("gdi32.dll")] private static extern int GetObjectW(nint handle, int size, out Picture picture);
    [DllImport("gdi32.dll", EntryPoint = "GetObjectW")] private static extern int GetObjectRaw(nint handle, int size, byte[] data);
    [DllImport("gdi32.dll")] private static extern bool DeleteObject(nint handle);
}
