
namespace Phosphor;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        var folder = args.SkipWhile(a => a != "--data").Skip(1).FirstOrDefault();
        using var single = new Mutex(true, @"Local\PhosphorLink" + (folder is null ? "" : "-" + folder.GetHashCode()), out var first);
        if (!first) return;      // 已經在系統匣裡了
        ApplicationConfiguration.Initialize();
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, e) => MessageBox.Show(e.Exception.Message, "Phosphor 連接助手", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        Application.Run(new Tray(new Store(folder)));
    }
}
