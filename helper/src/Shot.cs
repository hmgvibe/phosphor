using System.Runtime.InteropServices;
using Windows.Graphics.Capture;
using Windows.Graphics.DirectX;
using Windows.Graphics.DirectX.Direct3D11;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;
using WinRT;

namespace Phosphor;

/// <summary>截圖。用 Windows 的螢幕擷取，不模擬按鍵，也不碰遊戲程式。圖片只存在主電腦。</summary>
public static class Shot
{
    public static string Folder => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyPictures), "Phosphor 截圖");

    /// <summary>拍最前面那個視窗所在的螢幕，回傳存好的檔名。</summary>
    public static async Task<string> Take(string name, string? folder = null)
    {
        if (!GraphicsCaptureSession.IsSupported()) throw new NotSupportedException("這個版本的 Windows 不支援截圖。");
        using var device = MakeDevice();
        var item = ItemFor(MonitorFromWindow(GetForegroundWindow(), 2));
        using var pool = Direct3D11CaptureFramePool.CreateFreeThreaded(device, DirectXPixelFormat.B8G8R8A8UIntNormalized, 1, item.Size);
        using var session = pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled = false;
        try { session.IsBorderRequired = false; } catch (Exception) { }      // 比較舊的 Windows 會閃一下黃框
        var arrived = new TaskCompletionSource<Direct3D11CaptureFrame>(TaskCreationOptions.RunContinuationsAsynchronously);
        pool.FrameArrived += (p, _) => { if (p.TryGetNextFrame() is { } f && !arrived.TrySetResult(f)) f.Dispose(); };
        session.StartCapture();
        using var frame = await arrived.Task.WaitAsync(TimeSpan.FromSeconds(3));
        using var picture = await SoftwareBitmap.CreateCopyFromSurfaceAsync(frame.Surface, BitmapAlphaMode.Ignore);
        using var png = new InMemoryRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, png);
        encoder.SetSoftwareBitmap(picture);
        await encoder.FlushAsync();
        folder ??= Folder;
        Directory.CreateDirectory(folder);
        var safe = string.Concat(name.Select(c => Path.GetInvalidFileNameChars().Contains(c) ? ' ' : c)).Trim();
        var file = Path.Combine(folder, $"{(safe.Length == 0 ? "螢幕" : safe)} {DateTime.Now:yyyy-MM-dd HH.mm.ss}.png");
        await using var output = File.Create(file);
        png.Seek(0);
        await png.AsStreamForRead().CopyToAsync(output);
        return file;
    }

    private static IDirect3DDevice MakeDevice()
    {
        Marshal.ThrowExceptionForHR(D3D11CreateDevice(0, 1, 0, 0x20, 0, 0, 7, out var d3d, 0, 0));
        try
        {
            var id = new Guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c");     // IDXGIDevice
            Marshal.ThrowExceptionForHR(Marshal.QueryInterface(d3d, in id, out var dxgi));
            try
            {
                Marshal.ThrowExceptionForHR(CreateDirect3D11DeviceFromDXGIDevice(dxgi, out var made));
                try { return MarshalInterface<IDirect3DDevice>.FromAbi(made); } finally { Marshal.Release(made); }
            }
            finally { Marshal.Release(dxgi); }
        }
        finally { Marshal.Release(d3d); }
    }

    private static GraphicsCaptureItem ItemFor(nint monitor)
    {
        var interop = GraphicsCaptureItem.As<IGraphicsCaptureItemInterop>();
        var id = new Guid("79C3F95B-31F7-4EC2-A464-632EF5D30760");         // IGraphicsCaptureItem
        var made = interop.CreateForMonitor(monitor, ref id);
        try { return GraphicsCaptureItem.FromAbi(made); } finally { Marshal.Release(made); }
    }

    [ComImport, Guid("3628E81B-3CAC-4C60-B7F4-23CE0E0C3356"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IGraphicsCaptureItemInterop { nint CreateForWindow(nint window, ref Guid id); nint CreateForMonitor(nint monitor, ref Guid id); }
    [DllImport("d3d11.dll")] private static extern int D3D11CreateDevice(nint adapter, int driver, nint software, uint flags, nint levels, uint count, uint sdk, out nint device, nint level, nint context);
    [DllImport("d3d11.dll")] private static extern int CreateDirect3D11DeviceFromDXGIDevice(nint dxgi, out nint device);
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] private static extern nint MonitorFromWindow(nint window, uint flags);
}
