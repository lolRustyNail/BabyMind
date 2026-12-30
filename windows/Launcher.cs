using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launcher {
    [STAThread]
    static int Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string runtime = Path.Combine(root, @"runtime\python\python.exe");
#if DEMO
        const string flags = "--demo --window";
#else
        const string flags = "--window";
#endif
        bool check = args.Length == 1 && args[0] == "--version";
        try {
            var start = new ProcessStartInfo(runtime, "-X utf8 -m host_app " + (check ? "--version" : flags));
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.EnvironmentVariables["BABYMIND_GUI_LAUNCH"] = "1";
            using (Process app = Process.Start(start)) {
                app.WaitForExit();
                if (app.ExitCode == 0) return 0;
            }
        } catch (Exception) {
            // Do not include application arguments or session data in dialogs.
        }
        if (!check) MessageBox.Show("请完整解压程序包并确认系统具备 WebView2 Runtime 或 Chrome/Edge。可运行同目录的 Host.cmd 或 HostDemo.cmd 查看启动信息。",
                                   "BabyMind 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        return 1;
    }
}
