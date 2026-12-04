using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Threading;
using System.Windows.Forms;

internal static class Launcher {
    [STAThread] static int Main(string[] args) {
        try {
            if (args.Length == 2 && args[0] == "--restart") {
                try { using (var old = Process.GetProcessById(int.Parse(args[1]))) old.WaitForExit(10000); } catch (ArgumentException) { }
            }
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string python = Path.Combine(root, "runtime", "python", "python.exe");
            string pythonw = Path.Combine(root, "runtime", "python", "pythonw.exe");
            string url = "http://127.0.0.1:7272";
            bool ready = IsHub(url);
            if (!ready) {
                var info = new ProcessStartInfo(pythonw, "\"" + Path.Combine(root, "hub", "hub.py") + "\" --no-browser");
                info.WorkingDirectory = Path.Combine(root, "hub");
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.EnvironmentVariables["DEVHUB_HOME"] = root.TrimEnd(Path.DirectorySeparatorChar);
                info.EnvironmentVariables["DEVHUB_PYTHON"] = python;
                info.EnvironmentVariables["PYTHONHOME"] = Path.GetDirectoryName(python);
                info.EnvironmentVariables.Remove("PYTHONPATH");
                string java = Path.Combine(root, "runtime", "java");
                info.EnvironmentVariables["JAVA_HOME"] = java;
                info.EnvironmentVariables["DEVHUB_DCM4CHE"] = Path.Combine(root, "runtime", "dcm4che");
                info.EnvironmentVariables["PATH"] = Path.Combine(root, "runtime", "node") + ";" + Path.GetDirectoryName(python) + ";" + Path.Combine(java, "bin") + ";" + Path.Combine(root, "runtime", "git", "cmd") + ";" + Path.Combine(root, "runtime", "git", "bin") + ";" + info.EnvironmentVariables["PATH"];
                using (Process child = Process.Start(info)) {
                    for (int n = 0; n < 120; n++) {
                        if (IsHub(url)) { ready = true; break; }
                        if (child.HasExited) throw new Exception("DevHub stopped during startup. Check the bundled Python runtime and hub configuration.");
                        Thread.Sleep(500);
                    }
                }
            }
            if (!ready) throw new Exception("DevHub did not become ready on port 7272. Another application may be using that port.");
            if (Array.IndexOf(args, "--no-browser") < 0) Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            return 0;
        } catch (Exception e) { MessageBox.Show(e.Message, "DevHub", MessageBoxButtons.OK, MessageBoxIcon.Error); return 1; }
    }
    static bool IsHub(string url) {
        try {
            var request = (HttpWebRequest)WebRequest.Create(url + "/api/user");
            request.Timeout = 800;
            using (var response = request.GetResponse())
            using (var reader = new StreamReader(response.GetResponseStream()))
                return reader.ReadToEnd().Contains("\"app_name\":\"DevHub\"");
        } catch { return false; }
    }
}
