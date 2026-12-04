using System;
using System.Diagnostics;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Web.Script.Serialization;

internal sealed class Setup : Form {
    readonly TextBox destination = new TextBox();
    readonly Button install = new Button();
    readonly Button browse = new Button();
    readonly ProgressBar progress = new ProgressBar();
    readonly Label status = new Label();
    bool running;
    [STAThread] static int Main(string[] args) {
        Application.EnableVisualStyles();
        try {
            // Used by packaging verification; it never registers or launches anything.
            if (args.Length == 2 && args[0] == "--extract") { Extract(Path.GetFullPath(args[1]), null); return 0; }
            if (args.Length == 1 && args[0] == "--verify") { Extract(null, null, true); return 0; }
            if (args.Length == 2 && args[0] == "--extract-core") { Extract(Path.GetFullPath(args[1]), null, false, true); return 0; }
            Application.Run(new Setup()); return 0;
        } catch (Exception e) { Console.Error.WriteLine(e); return 1; }
    }
    Setup() {
        Text = "Install DevHub"; ClientSize = new Size(590, 275);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Controls.Add(new Label { Text = "DevHub — all your local tools", Font = new Font("Segoe UI", 17), Left = 24, Top = 18, Width = 550, Height = 40 });
        Controls.Add(new Label { Text = "Installs the complete workspace, Python and Node.js.\nChoose a writable folder. No administrator access is required.", Left = 26, Top = 66, Width = 540, Height = 42 });
        destination.SetBounds(26, 119, 442, 26);
        destination.Text = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "DevHub");
        browse.Text = "Browse…"; browse.SetBounds(480, 117, 82, 28);
        browse.Click += delegate { using (var d = new FolderBrowserDialog()) { d.Description = "Choose an empty folder for DevHub"; if (d.ShowDialog() == DialogResult.OK) destination.Text = d.SelectedPath; } };
        progress.SetBounds(26, 162, 536, 18); status.SetBounds(26, 186, 536, 30);
        status.Text = "Includes saved configuration. Keep this installer private.";
        install.Text = "Install"; install.SetBounds(446, 225, 116, 32);
        install.Click += async delegate {
            try {
                string target = Path.GetFullPath(destination.Text.Trim());
                running = true; install.Enabled = browse.Enabled = destination.Enabled = false;
                status.Text = "Installing…";
                await Task.Run(() => Extract(target, (done, total) => BeginInvoke((Action)(() => { progress.Value = (int)(done * 100L / Math.Max(total, 1)); }))));
                Shortcut(target);
                status.Text = "Installed successfully. Opening DevHub…";
                Process.Start(new ProcessStartInfo(Path.Combine(target, "DevHub.exe")) { UseShellExecute = true });
                running = false; Close();
            } catch (Exception e) { running = false; MessageBox.Show(e.Message, "Installation failed", MessageBoxButtons.OK, MessageBoxIcon.Error); install.Enabled = browse.Enabled = destination.Enabled = true; status.Text = "Installation did not complete. Choose a new empty folder to retry."; }
        };
        Controls.AddRange(new Control[] { destination, browse, progress, status, install });
        FormClosing += (s,e) => { if (running) e.Cancel = true; };
    }
    static void Shortcut(string target) {
        // Windows Script Host is used only to create shortcuts; no scripts are run.
        Type type = Type.GetTypeFromProgID("WScript.Shell");
        object shell = Activator.CreateInstance(type);
        foreach (string folder in new [] { Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Environment.GetFolderPath(Environment.SpecialFolder.Programs) }) {
            object link = type.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { Path.Combine(folder, "DevHub.lnk") });
            link.GetType().InvokeMember("TargetPath", BindingFlags.SetProperty, null, link, new object[] { Path.Combine(target, "DevHub.exe") });
            link.GetType().InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, link, new object[] { target });
            link.GetType().InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
        }
    }
    static void Extract(string target, Action<int,int> report, bool verify = false, bool core = false) {
        if (!verify && Directory.Exists(target) && Directory.EnumerateFileSystemEntries(target).GetEnumerator().MoveNext())
            throw new IOException("Choose an empty folder so existing projects and settings are preserved.");
        string exe = Assembly.GetExecutingAssembly().Location;
        using (var input = File.OpenRead(exe)) {
            input.Seek(-16, SeekOrigin.End);
            var reader = new BinaryReader(input);
            long length = reader.ReadInt64();
            if (Encoding.ASCII.GetString(reader.ReadBytes(8)) != "DEVHUB01" || length <= 0 || length > input.Length - 16)
                throw new InvalidDataException("The installer payload is missing or damaged.");
            using (var slice = new SliceStream(input, input.Length - 16 - length, length))
            using (var zip = new ZipArchive(slice, ZipArchiveMode.Read)) {
                var aliases = new Dictionary<string,string>();
                var aliasEntry = zip.GetEntry("devhub-payload-aliases.json");
                if (aliasEntry != null) {
                    using (var stream = aliasEntry.Open())
                    using (var text = new StreamReader(stream))
                        aliases = new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.Deserialize<Dictionary<string,string>>(text.ReadToEnd());
                }
                if (verify) {
                    foreach (string required in new [] { "DevHub.exe", "hub/hub.py", "runtime/python/python.exe", "devhub-install-manifest.json" }) {
                        var entry = zip.GetEntry(aliases.ContainsKey(required) ? aliases[required] : required);
                        if (entry == null) throw new InvalidDataException("Missing required payload: " + required);
                        using (var stream = entry.Open()) { byte[] buffer = new byte[8192]; while (stream.Read(buffer, 0, buffer.Length) > 0) { } }
                    }
                    Console.WriteLine("Verified native payload: " + zip.Entries.Count + " entries");
                    return;
                }
                Directory.CreateDirectory(target);
                string prefix = Path.GetFullPath(target).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                int done = 0;
                int total = zip.Entries.Count + aliases.Count;
                foreach (var entry in zip.Entries) {
                    if (core && !(entry.FullName == "DevHub.exe" || entry.FullName == "devhub-install-manifest.json" || entry.FullName.StartsWith("hub/") || entry.FullName.StartsWith("runtime/python/") || entry.FullName.StartsWith("runtime/packages/hub/"))) continue;
                    string output = Path.GetFullPath(Path.Combine(prefix, entry.FullName));
                    if (!output.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Invalid payload path.");
                    if (entry.Name.Length == 0) Directory.CreateDirectory(output);
                    else { Directory.CreateDirectory(Path.GetDirectoryName(output)); using (var source = entry.Open()) using (var dest = File.Create(output)) source.CopyTo(dest); }
                    if (report != null && (++done % 100 == 0 || done == total)) report(done, total);
                }
                // Identical content is stored once. Materialize every original
                // pathname, including aliases whose source is outside --extract-core.
                foreach (var alias in aliases) {
                    if (core && !(alias.Key == "DevHub.exe" || alias.Key.StartsWith("hub/") || alias.Key.StartsWith("runtime/python/") || alias.Key.StartsWith("runtime/packages/hub/"))) continue;
                    string output = Path.GetFullPath(Path.Combine(prefix, alias.Key));
                    if (!output.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Invalid alias path.");
                    var entry = zip.GetEntry(alias.Value);
                    if (entry == null) throw new InvalidDataException("Missing alias content: " + alias.Value);
                    Directory.CreateDirectory(Path.GetDirectoryName(output));
                    using (var source = entry.Open()) using (var dest = File.Create(output)) source.CopyTo(dest);
                    if (report != null && (++done % 100 == 0 || done == total)) report(done, total);
                }
            }
        }
    }
    sealed class SliceStream : Stream {
        readonly Stream input; readonly long start, length; long position;
        public SliceStream(Stream input, long start, long length) { this.input = input; this.start = start; this.length = length; }
        public override bool CanRead { get { return true; } } public override bool CanSeek { get { return true; } } public override bool CanWrite { get { return false; } }
        public override long Length { get { return length; } } public override long Position { get { return position; } set { Seek(value, SeekOrigin.Begin); } }
        public override int Read(byte[] b, int offset, int count) { input.Position = start + position; int n = input.Read(b, offset, (int)Math.Min(count, length - position)); position += n; return n; }
        public override long Seek(long offset, SeekOrigin origin) { long p = origin == SeekOrigin.Begin ? offset : origin == SeekOrigin.Current ? position + offset : length + offset; if (p < 0 || p > length) throw new IOException("Invalid seek"); position = p; return p; }
        public override void Flush() { } public override void SetLength(long value) { throw new NotSupportedException(); } public override void Write(byte[] b, int o, int c) { throw new NotSupportedException(); }
    }
}
