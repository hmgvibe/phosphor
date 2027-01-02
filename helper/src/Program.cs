
namespace Phosphor;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        var folder = args.SkipWhile(a => a != "--data").Skip(1).FirstOrDefault();
        var name = @"Local\PhosphorLink" + (folder is null ? "" : "-" + Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(folder)))[..12]);
        using var single = new Mutex(true, name, out var first);
        using var show = new EventWaitHandle(false, EventResetMode.AutoReset, name + "-show");
        if (!first) { show.Set(); return; }      // 已經在系統匣裡了，請它把視窗打開
        ApplicationConfiguration.Initialize();
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, e) => MessageBox.Show(e.Exception.Message, "Phosphor 連接助手", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        Application.Run(new Tray(new Store(folder), show, args.Contains("--quiet")));
    }
}
