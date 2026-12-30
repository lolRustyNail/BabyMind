using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Forms;

// Keep each release intact. The Start menu shortcut is the single active-version pointer.
internal sealed class Packages {
    readonly string root, shortcut;
    public Packages(string folder, string link) {
        root = Path.GetFullPath(folder);
        shortcut = link;
    }

    static bool Valid(string version) {
        Version value;
        return version != null && Regex.IsMatch(version, @"^\d+\.\d+\.\d+$")
            && Version.TryParse(version, out value) && value.ToString() == version;
    }
    string Folder(string version) {
        if (!Valid(version)) throw new InvalidDataException();
        return Path.Combine(root, version);
    }
    string Target(string version) { return Path.Combine(Folder(version), "BabyMind.exe"); }
    public IEnumerable<string> Versions() {
        if (!Directory.Exists(root)) return new string[0];
        return Directory.GetDirectories(root).Select(s => Path.GetFileName(s))
            .Where(v => Valid(v) && File.Exists(Path.Combine(Folder(v), ".installed")))
            .OrderByDescending(v => new Version(v));
    }
    static dynamic Link(string path) {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        return shell.CreateShortcut(path);
    }
    public string Current() {
        if (!File.Exists(shortcut)) return null;
        string path = Link(shortcut).TargetPath;
        string version = Path.GetFileName(Path.GetDirectoryName(path));
        if (Valid(version) && String.Equals(path, Target(version), StringComparison.OrdinalIgnoreCase))
            return version;
        throw new IOException("快捷方式已被其他程序占用，请先检查开始菜单。");
    }
    internal static string Hash(Stream input) {
        using (SHA256 algo = SHA256.Create())
            return BitConverter.ToString(algo.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
    }
    static string Child(string dir, string relative) {
        if (String.IsNullOrEmpty(relative) || relative.Contains(":") || relative.Contains("\\") ||
            Path.IsPathRooted(relative)) throw new InvalidDataException();
        foreach (string part in relative.Split('/'))
            if (part.Length == 0 || part == "." || part == ".." || part.EndsWith(".") ||
                part.EndsWith(" ") || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                Regex.IsMatch(part.Split('.')[0], @"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$",
                    RegexOptions.IgnoreCase))
                throw new InvalidDataException();
        string full = Path.GetFullPath(Path.Combine(dir, relative));
        if (!full.StartsWith(dir + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException();
        return full;
    }
    static FileAttributes PlainAttributes(string path) {
        FileAttributes attr = File.GetAttributes(path);
        if ((attr & FileAttributes.ReparsePoint) != 0) throw new InvalidDataException();
        return attr;
    }
    static HashSet<string> Files(string dir) {
        var found = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var pending = new Stack<string>();
        pending.Push(dir);
        while (pending.Count != 0) {
            string sub = pending.Pop();
            if ((PlainAttributes(sub) & FileAttributes.Directory) == 0) throw new InvalidDataException();
            foreach (string child in Directory.EnumerateFileSystemEntries(sub)) {
                if ((PlainAttributes(child) & FileAttributes.Directory) != 0) pending.Push(child);
                else if (!found.Add(child)) throw new InvalidDataException();
            }
        }
        return found;
    }
    // Prior releases can add Python bytecode during a normal launch. Only allow
    // this narrowly defined cache of a source already covered by the manifest.
    static bool SourceCache(string path, HashSet<string> sources) {
        string cache = Path.GetDirectoryName(path);
        if (!String.Equals(Path.GetFileName(cache), "__pycache__", StringComparison.OrdinalIgnoreCase))
            return false;
        var match = Regex.Match(Path.GetFileName(path), @"^(.+)\.cpython-312(?:\.opt-[12])?\.pyc$");
        return match.Success && sources.Contains(Path.Combine(Path.GetDirectoryName(cache), match.Groups[1].Value + ".py"));
    }
    public sealed class Entry {
        public string path { get; set; }
        public string sha256 { get; set; }
        public long? size { get; set; }
    }
    public sealed class Manifest {
        public string version { get; set; }
        public Entry[] files { get; set; }
    }
    static void Verify(string dir, string version, string expected) {
        if (expected == null || !Regex.IsMatch(expected, @"^[a-f0-9]{64}$")) throw new InvalidDataException();
        // Inspect without following junctions before opening manifest or source files.
        var actual = Files(dir);
        string manifest = Path.Combine(dir, "manifest.json"), marker = Path.Combine(dir, ".installed");
        if (!actual.Remove(manifest) || !actual.Remove(marker)) throw new InvalidDataException();
        using (var input = File.OpenRead(manifest))
            if (Hash(input) != expected) throw new InvalidDataException();
        var info = new JavaScriptSerializer().Deserialize<Manifest>(File.ReadAllText(manifest));
        if (info == null || info.version != version || info.files == null || info.files.Length < 3 ||
            File.ReadAllText(marker) != expected) throw new InvalidDataException();
        var listed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in info.files) {
            if (item == null || item.sha256 == null || !Regex.IsMatch(item.sha256, @"^[a-f0-9]{64}$") ||
                !item.size.HasValue || item.size.Value < 0) throw new InvalidDataException();
            string file = Child(dir, item.path);
            if (!listed.Add(file) || !actual.Remove(file)) throw new InvalidDataException();
            using (var input = File.OpenRead(file))
                if (input.Length != item.size.Value || Hash(input) != item.sha256) throw new InvalidDataException();
        }
        foreach (var rel in new[]{"BabyMind.exe", "BabyMindDemo.exe", "runtime/python/python.exe",
                                 "runtime/python/python312._pth", "app/host_app/__init__.py"})
            if (!listed.Contains(Child(dir, rel))) throw new InvalidDataException();
        if (actual.Any(path => !SourceCache(path, listed))) throw new InvalidDataException();
    }
    public void Install(Stream package, string version, string digest) {
        string dest = Folder(version), prefix = "BabyMind-PC-" + version + "/";
        if (Directory.Exists(root)) PlainAttributes(root);
        if (Hash(package) != digest) throw new InvalidDataException();
        package.Position = 0;
        using (ZipArchive zip = new ZipArchive(package, ZipArchiveMode.Read, true)) {
            var manifest = zip.GetEntry(prefix + "manifest.json");
            if (manifest == null) throw new InvalidDataException();
            string expected;
            using (var input = manifest.Open()) expected = Hash(input);
            if (Directory.Exists(dest)) { Verify(dest, version, expected); return; }
            Directory.CreateDirectory(root);
            string stage = Path.Combine(root, ".stage-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(stage);
            try {
                foreach (var entry in zip.Entries) {
                    if (!entry.FullName.StartsWith(prefix, StringComparison.Ordinal)) throw new InvalidDataException();
                    string relative = entry.FullName.Substring(prefix.Length);
                    string file = Child(stage, relative);
                    Directory.CreateDirectory(Path.GetDirectoryName(file));
                    using (var input = entry.Open())
                    using (var output = File.Open(file, FileMode.CreateNew, FileAccess.Write))
                        input.CopyTo(output);
                }
                File.WriteAllText(Path.Combine(stage, ".installed"), expected);
                Verify(stage, version, expected);
                Directory.Move(stage, dest);
            } finally {
                if (Directory.Exists(stage)) Directory.Delete(stage, true);
            }
        }
    }
    public void SelectVersion(string version) {
        string folder = Folder(version), marker = Path.Combine(folder, ".installed");
        PlainAttributes(root);
        PlainAttributes(folder);
        PlainAttributes(marker);
        Verify(folder, version, File.ReadAllText(marker));
        string previous = Current();
        string menu = Path.GetDirectoryName(shortcut);
        Directory.CreateDirectory(menu);
        string temp = Path.Combine(menu, Guid.NewGuid().ToString("N") + ".lnk");
        try {
            dynamic link = Link(temp);
            link.TargetPath = Target(version);
            link.WorkingDirectory = folder;
            link.Description = "BabyMind 松果看护 " + version;
            link.Save();
            if (previous == null) File.Move(temp, shortcut);
            else File.Replace(temp, shortcut, null);
        } finally {
            if (File.Exists(temp)) File.Delete(temp);
        }
    }
}

internal sealed class Setup : Form {
    readonly Packages packages;
    readonly Label status, detail;
    readonly ComboBox choices;
    readonly Button install, change;
    readonly string version, digest;
    static Stream Resource(string name) {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }
    static string Read(string name) {
        using (var input = new StreamReader(Resource(name))) return input.ReadToEnd().Trim();
    }
    Label Caption(int y, int height, string text) {
        var label = new Label { Left=28, Top=y, Width=466, Height=height, Text=text };
        Controls.Add(label);
        return label;
    }
    Button ActionButton(int x, int y, int width, string text) {
        var b = new Button { Left=x, Top=y, Width=width, Height=40, Text=text,
            FlatStyle=FlatStyle.Flat, BackColor=Color.FromArgb(36,98,81), ForeColor=Color.White };
        b.FlatAppearance.BorderSize = 0;
        Controls.Add(b);
        return b;
    }
    Setup(Packages store, string release, string sha) {
        packages=store; version=release; digest=sha;
        Text="BabyMind · 安装与版本管理";
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition=FormStartPosition.CenterScreen;
        Font=new Font("Microsoft YaHei UI", 10f);
        ForeColor=Color.FromArgb(36,62,56);
        BackColor=Color.FromArgb(255,252,246);
        FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false;
        ClientSize=new Size(520,398);
        Caption(26,40,"松果看护    " + version).Font=new Font(Font.FontFamily,17,FontStyle.Bold);
        status=Caption(78,30,"");
        install=ActionButton(28,114,464,"");
        Caption(175,26,"切换已安装版本");
        choices=new ComboBox { Left=28, Top=211, Width=294, DropDownStyle=ComboBoxStyle.DropDownList };
        Controls.Add(choices);
        change=ActionButton(338,205,154,"切换版本");
        detail=Caption(265,109,"");
        install.Click += (s,e) => Apply(version, true);
        change.Click += (s,e) => Apply((string)choices.SelectedItem, false);
        RefreshVersions();
    }
    void RefreshVersions() {
        string current=packages.Current();
        status.Text="当前用户  ·  "+(current == null ? "尚未安装" : "开始菜单版本 " + current)+"   /   离线安装包 "+version;
        install.Text=current == null ? "安装到此电脑" : current == version ? "校验当前版本" :
            new Version(version) > new Version(current) ? "升级到 " + version : "安装并回退到 " + version;
        choices.Items.Clear();
        foreach (string v in packages.Versions()) if (v != current) choices.Items.Add(v);
        change.Enabled=choices.Enabled=choices.Items.Count>0;
        if (choices.Enabled) choices.SelectedIndex=0;
        else choices.Text="";
        detail.Text=(change.Enabled ? "切换后从开始菜单打开所选版本。" : "暂无其他已安装版本。") +
            "\n安装位置为 %LOCALAPPDATA%\\BabyMind-PC\\versions。\n保留已有版本与本机设置。独立解压的版本和模型不自动迁移。\n请保留安装包，日后可重新打开来切换版本。";
    }
    void Apply(string selected, bool unpack) {
        if (selected == null) return;
        bool check=unpack && selected==packages.Current();
        if (!check && MessageBox.Show("将开始菜单的松果看护切换到 "+selected+"？\n已打开的窗口仍使用原版本，退出后再从开始菜单启动即可。",
            Text, MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK) return;
        try {
            UseWaitCursor=true;
            detail.Text="正在校验程序文件，请稍候…";
            detail.Refresh();
            if (unpack) using (var stream=Resource("payload")) packages.Install(stream,version,digest);
            if (!check) packages.SelectVersion(selected);
            RefreshVersions();
            detail.Text=check ? "程序文件校验通过。" : "已切换到 "+selected+"。请从开始菜单打开「BabyMind 松果看护」。\n保留此安装包，可随时重新打开并切换已安装版本。";
        } catch (Exception) {
            detail.Text="未能完成操作。请核对安装包、磁盘空间与开始菜单权限。\n如版本文件损坏，请先保留该版本文件夹的副本再重新安装。";
        } finally { UseWaitCursor=false; }
    }
    [STAThread]
    static int Main(string[] args) {
        try {
            string[] meta=Read("release").Split(' ');
            if (args.Length==1 && args[0]=="--verify") {
                using (var s=Resource("payload")) return Packages.Hash(s)==meta[1] ? 0 : 1;
            }
            if (args.Length!=0) return 1;
            var store=new Packages(
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"BabyMind-PC\versions"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),"BabyMind 松果看护.lnk"));
            Application.EnableVisualStyles();
            Application.Run(new Setup(store,meta[0],meta[1]));
            return 0;
        } catch (Exception) {
            if (args.Length==0) MessageBox.Show("无法读取安装包或开始菜单快捷方式。请检查文件和当前用户权限。","松果看护");
            return 1;
        }
    }
}
