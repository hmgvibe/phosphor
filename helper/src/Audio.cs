using System.Runtime.InteropServices;

namespace Phosphor;

/// <summary>主音量和麥克風靜音。</summary>
public static class Audio
{
    /// <summary>(音量 0 到 100, 麥克風是否靜音)。沒有裝置時是 null。</summary>
    public static (int? Volume, bool? Muted) Read()
    {
        int? volume = null;
        bool? muted = null;
        Use(0, 1, v => { v.GetMasterVolumeLevelScalar(out var level); volume = (int)Math.Round(level * 100); });
        Use(1, 2, v => { v.GetMute(out var on); muted = on; });
        return (volume, muted);
    }

    public static bool SetVolume(int percent) => Use(0, 1, v =>
    {
        v.SetMasterVolumeLevelScalar(Math.Clamp(percent, 0, 100) / 100f, 0);
        if (percent > 0) v.SetMute(false, 0);
    });

    /// <summary>通話軟體可能用「預設通訊裝置」，和預設裝置不一定是同一支，所以兩個都設。</summary>
    public static bool SetMicrophone(bool muted) => Use(1, 2, v => v.SetMute(muted, 0)) | Use(1, 0, v => v.SetMute(muted, 0));

    private static bool Use(int flow, int role, Action<IAudioEndpointVolume> act)
    {
        object? all = null, volume = null;
        IMMDevice? device = null;
        try
        {
            all = new MMDeviceEnumerator();
            if (((IMMDeviceEnumerator)all).GetDefaultAudioEndpoint(flow, role, out device) != 0 || device is null) return false;
            var id = typeof(IAudioEndpointVolume).GUID;
            if (device.Activate(ref id, 1, 0, out volume) != 0) return false;
            act((IAudioEndpointVolume)volume);
            return true;
        }
        catch (COMException) { return false; }
        finally { foreach (var o in new[] { volume, device, all }) if (o is not null) Marshal.ReleaseComObject(o); }
    }

    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] private class MMDeviceEnumerator;

    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMMDeviceEnumerator
    {
        [PreserveSig] int EnumAudioEndpoints(int flow, int state, out nint devices);
        [PreserveSig] int GetDefaultAudioEndpoint(int flow, int role, out IMMDevice? device);
    }

    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMMDevice
    {
        [PreserveSig] int Activate(ref Guid id, int context, nint parameters, [MarshalAs(UnmanagedType.IUnknown)] out object made);
    }

    [ComImport, Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IAudioEndpointVolume
    {
        void RegisterControlChangeNotify(nint notify);
        void UnregisterControlChangeNotify(nint notify);
        void GetChannelCount(out uint count);
        void SetMasterVolumeLevel(float db, nint context);
        void SetMasterVolumeLevelScalar(float level, nint context);
        void GetMasterVolumeLevel(out float db);
        void GetMasterVolumeLevelScalar(out float level);
        void SetChannelVolumeLevel(uint channel, float db, nint context);
        void SetChannelVolumeLevelScalar(uint channel, float level, nint context);
        void GetChannelVolumeLevel(uint channel, out float db);
        void GetChannelVolumeLevelScalar(uint channel, out float level);
        void SetMute([MarshalAs(UnmanagedType.Bool)] bool mute, nint context);
        void GetMute([MarshalAs(UnmanagedType.Bool)] out bool mute);
    }
}
