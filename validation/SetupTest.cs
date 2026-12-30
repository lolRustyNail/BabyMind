// Compare versions and exercise the real shortcut switch in an isolated test folder.
using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Windows.Forms;

internal static class SetupTest {
    static void Check(bool ok) { if (!ok) throw new InvalidDataException("Unexpected installer state"); }

    static void RejectUnsafeArchive(Packages packages, string root, string previous) {
        // The test archive has its own matching outer hash but an escaping file
        // path. Even if extraction were broken, the destination is inside this
        // harness's isolated versions directory, never the real install root.
        using (var bytes = new MemoryStream()) {
            using (var zip = new ZipArchive(bytes, ZipArchiveMode.Create, true)) {
                var manifest = zip.CreateEntry("BabyMind-PC-99.0.0/manifest.json");
                using (var writer = new StreamWriter(manifest.Open())) writer.Write("{}");
                var escape = zip.CreateEntry("BabyMind-PC-99.0.0/../unsafe-test.txt");
                using (var writer = new StreamWriter(escape.Open())) writer.Write("synthetic");
            }
            bytes.Position=0;
            string digest=Packages.Hash(bytes);
            bytes.Position=0;
            bool rejected=false;
            try { packages.Install(bytes,"99.0.0",digest); }
            catch (InvalidDataException) { rejected=true; }
            Check(rejected && packages.Current()==previous);
            Check(!Directory.Exists(Path.Combine(root,"99.0.0")));
            Check(!File.Exists(Path.Combine(root,"unsafe-test.txt")));
            Check(!Directory.EnumerateDirectories(root,".stage-*").Any());
        }
    }

    [STAThread]
    static int Main(string[] args) {
        string temp=args[0];
        if (!Directory.Exists(temp) || Directory.EnumerateFileSystemEntries(temp).Any()) return 1;
        string root=Path.Combine(temp,"versions");
        var packages=new Packages(root, Path.Combine(temp,"menu","BabyMind 松果看护.lnk"));
        Check(packages.Current()==null);
        for (int i=1;i<=2;i++) {
            string version=args[i+2];
            string sha=File.ReadAllText(args[i]+".sha256").Split(' ')[0];
            using (var zip=File.OpenRead(args[i])) packages.Install(zip,version,sha);
            packages.SelectVersion(version);
            Check(packages.Current()==version);
        }
        Check(packages.Versions().Count()==2);
        packages.SelectVersion(args[3]);
        Check(packages.Current()==args[3]);
        string active = Path.Combine(root,args[4]);
        // A real previous launch can generate this cache. It must not block rollback.
        string cache = Path.Combine(active, @"app\host_app\__pycache__");
        Directory.CreateDirectory(cache);
        string cached = Path.Combine(cache, "__init__.cpython-312.pyc");
        File.WriteAllText(cached, "synthetic cache, never executed");
        packages.SelectVersion(args[4]);
        Check(packages.Current()==args[4]);
        packages.SelectVersion(args[3]);
        Check(packages.Current()==args[3]);

        // A module that could execute at startup is NOT legitimate app data.
        // Verify both installation of an existing version and selection fail closed.
        string extra = Path.Combine(active, @"app\sitecustomize.py");
        File.WriteAllText(extra, "# synthetic unexpected file");
        bool rejected=false;
        try { packages.SelectVersion(args[4]); }
        catch (InvalidDataException) { rejected=true; }
        Check(rejected && packages.Current()==args[3]);
        rejected=false;
        string expectedSha = File.ReadAllText(args[2]+".sha256").Split(' ')[0];
        using (var zip=File.OpenRead(args[2])) {
            try { packages.Install(zip,args[4],expectedSha); }
            catch (InvalidDataException) { rejected=true; }
        }
        Check(rejected && packages.Current()==args[3]);
        File.Delete(extra);
        // A cache without a listed Python source must also be refused.
        string unexpectedCache=Path.Combine(cache,"not_in_manifest.cpython-312.pyc");
        File.WriteAllText(unexpectedCache,"synthetic unlisted cache");
        rejected=false;
        try { packages.SelectVersion(args[4]); }
        catch (InvalidDataException) { rejected=true; }
        Check(rejected && packages.Current()==args[3]);
        File.Delete(unexpectedCache);
        rejected=false;
        using (var zip=File.OpenRead(args[2])) {
            try { packages.Install(zip,args[4],new string('0',64)); }
            catch (InvalidDataException) { rejected=true; }
        }
        Check(rejected && packages.Current()==args[3]);
        string target=Path.Combine(root,args[4],@"app\host_app\__init__.py");
        File.AppendAllText(target,"# broken");
        rejected=false;
        try { packages.SelectVersion(args[4]); }
        catch (InvalidDataException) { rejected=true; }
        Check(rejected && packages.Current()==args[3]);
        RejectUnsafeArchive(packages,root,args[3]);
        Console.WriteLine("PASS isolated install, upgrade, rollback, checksum rejection, allowed source cache, extra code/cache rejection, damaged file rejection, unsafe path rejected without stage residue");
        return 0;
    }
}
