import hashlib
import json
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

import build_host_release as build

ROOT = Path(__file__).resolve().parent.parent
USAGE_DOC = ROOT / 'docs' / '上位机使用说明.md'
RECORD_DOC = ROOT / 'docs' / '上位机验证记录.md'
REQUIRED_STUBS = build.APP_FILES + (
    'BabyMind.exe', 'BabyMindDemo.exe',
    'Host.cmd', 'HostDemo.cmd', '使用说明.md', '验证记录.md',
    'runtime/python/python.exe', 'runtime/python/python312._pth',
    'runtime/site-packages/PIL/__init__.py',
)


def make_stage(tmp, version=None):
    stage = Path(tmp) / 'stage'
    for rel in REQUIRED_STUBS:
        path = stage / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(('stub:' + rel).encode('utf-8'))
    manifest = build.collect_manifest(stage, version or build.read_version())
    build.write_manifest(stage, manifest)
    return stage, manifest


class TestReleaseSources(unittest.TestCase):
    def test_select_sources_maps_and_excludes_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel, text in (
                ('host_app/__init__.py', "__version__ = '0.3.2'\n"),
                ('host_app/__main__.py', ''),
                ('host_app/ui/index.html', '<!doctype html>'),
                ('host_app/ui/app.js', ''),
                ('host_app/ui/__pycache__/app.cpython-312.pyc', 'x'),
                ('host_app/debug.pyc', 'x'),
                ('pineacam_app/monitor/board_link.py', ''),
                ('pineacam_app/babymind/deploy.py', ''),
                ('pineacam_app/monitor/carelog.py', ''),
                ('pineacam_app/monitor/questions.py', ''),
                ('pineacam_app/monitor/vision.py', '# face_review helper used by MAP parsing'),
                ('pineacam_app/monitor/retrieval.py', '# read-only visual search'),
                ('pineacam_app/monitor/speaker.py', '# bounded WAV speaker playback'),
                ('docs/上位机使用说明.md', 'usage'),
                ('docs/上位机验证记录.md', 'record'),
                ('outputs/validation/health.jsonl', '{}'),
                ('datasets/raw/x.mp4', 'x'),
            ):
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding='utf-8')
            sources = build.select_sources(root)
            dests = [dest for _, dest in sources]
            self.assertIn('app/host_app/__init__.py', dests)
            self.assertIn('app/host_app/ui/index.html', dests)
            self.assertIn('app/pineacam_app/monitor/board_link.py', dests)
            self.assertIn('app/pineacam_app/monitor/carelog.py', dests)
            self.assertIn('app/pineacam_app/monitor/questions.py', dests)
            self.assertIn('使用说明.md', dests)
            self.assertIn('验证记录.md', dests)
            self.assertEqual(dests, sorted(dests))
            joined = '\n'.join(dests)
            self.assertNotIn('__pycache__', joined)
            self.assertNotIn('.pyc', joined)
            self.assertIn('app/pineacam_app/monitor/vision.py', dests)
            self.assertNotIn('tests/', joined)
            self.assertNotIn('outputs/', joined)
            self.assertNotIn('datasets/', joined)
            for src, dest in sources:
                self.assertTrue(src.is_file(), src)

    def test_select_sources_rejects_unexpected_private_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host = root / 'host_app'
            host.mkdir()
            for name in ('synthetic.wav', 'synthetic.jsonl', 'synthetic.log'):
                path = host / name
                path.write_bytes(b'synthetic, non-source data')
                with self.assertRaises(build.ReleaseError) as ctx:
                    build.select_sources(root)
                self.assertIn('unexpected non-source file', str(ctx.exception))
                path.unlink()

    def test_select_sources_requires_docs_and_device_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'host_app').mkdir()
            (root / 'host_app' / '__init__.py').write_text("__version__='0.3.2'\n", encoding='utf-8')
            with self.assertRaises(build.ReleaseError):
                build.select_sources(root)

    def test_validate_sources_reports_missing_files(self):
        with self.assertRaises(build.ReleaseError) as ctx:
            build.validate_sources([('a', 'app/host_app/__init__.py')])
        self.assertIn('missing', str(ctx.exception))

    def test_launcher_scripts(self):
        demo = build.launcher_script('--demo --window')
        host = build.launcher_script('--window')
        for text, flags in ((demo, '--demo --window'), (host, '--window')):
            text.encode('ascii')
            self.assertTrue(text.startswith('@echo off\r\n'))
            self.assertIn('cd /d "%~dp0"\r\n', text)
            self.assertIn('if not exist "runtime\\python\\python.exe"', text)
            self.assertIn('"runtime\\python\\python.exe" -X utf8 -m host_app ' + flags + ' %*\r\n', text)
            self.assertIn('if errorlevel 1 pause\r\n', text)
            self.assertIn('pause', text.split('if not exist', 1)[1])
        self.assertNotIn('--demo', host)
        with self.assertRaises(build.ReleaseError):
            build.launcher_script('')
        with self.assertRaises(build.ReleaseError):
            build.launcher_script('--演示')

    def test_patch_pth_is_idempotent(self):
        default = 'python312.zip\r\n.\r\n# Uncomment to run site.main() automatically\r\n#import site\r\n'
        once = build.patch_pth(default)
        self.assertEqual(once.splitlines(), ['python312.zip', '.', '..\\site-packages', '..\\..\\app', 'import site'])
        self.assertEqual(build.patch_pth(once), once)

    def test_docs_exist_and_cover_essential_topics(self):
        usage = USAGE_DOC.read_text(encoding='utf-8')
        record = RECORD_DOC.read_text(encoding='utf-8')
        for needle in ('HostDemo.cmd', 'Host.cmd', '0.3.2', '松果 CAM 设备端', '不建主数据库',
                       '31 天', 'BABYMIND_CAM_IP', 'BABYMIND_BROWSER', '夜览', 'manifest.json',
                       '0.12.3', 'AI 与隐私', 'BABYMIND_MAP_KEY', 'ai.json'):
            self.assertIn(needle, usage)
        for needle in ('自动化测试', '真机', '发布包', '验证', '边界', '.sha256'):
            self.assertIn(needle, record)

    def test_host_app_version_matches_release_name(self):
        self.assertEqual(build.read_version(), '0.12.3')
        self.assertEqual(build.CAMERA_FIRMWARE, '0.3.2')


class TestNativeWindowRelease(unittest.TestCase):
    def fixture_sdk(self, tmp, omit=None):
        # The synthetic package never downloads or reads a runtime profile.
        package = Path(tmp) / 'fixture.nupkg'
        files = {}
        with zipfile.ZipFile(package, 'w') as zf:
            for name, (member, _) in build.WEBVIEW2_FILES.items():
                data = ('fixture:' + name).encode('ascii')
                files[name] = (member, hashlib.sha256(data).hexdigest())
                if name != omit:
                    zf.writestr(member, data)
            zf.writestr('other/never-extract.txt', b'not required')
        return package, files

    def test_explicit_pinned_sdk_extracts_only_x64_license_and_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            package, files = self.fixture_sdk(tmp)
            dest = Path(tmp) / 'native-window'
            with mock.patch.object(build, 'WEBVIEW2_PACKAGE_SHA256', build.sha256_file(package)), \
                 mock.patch.object(build, 'WEBVIEW2_FILES', files):
                build.extract_webview2_sdk(package, dest)
                self.assertEqual(set(path.name for path in dest.iterdir()), set(files))
                for name, (_, digest) in files.items():
                    self.assertEqual(build.sha256_file(dest / name), digest)

    def test_sdk_rejects_wrong_package_without_creating_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            package, _ = self.fixture_sdk(tmp)
            dest = Path(tmp) / 'native-window'
            with self.assertRaisesRegex(build.ReleaseError, 'package SHA-256 mismatch'):
                build.extract_webview2_sdk(package, dest)
            self.assertFalse(dest.exists())

    def test_sdk_rejects_missing_and_wrong_member_hash_without_partial_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            package, files = self.fixture_sdk(tmp, omit='NOTICE.txt')
            dest = Path(tmp) / 'native-window'
            with mock.patch.object(build, 'WEBVIEW2_PACKAGE_SHA256', build.sha256_file(package)), \
                 mock.patch.object(build, 'WEBVIEW2_FILES', files):
                with self.assertRaisesRegex(build.ReleaseError, 'missing or duplicate'):
                    build.extract_webview2_sdk(package, dest)
            self.assertFalse(dest.exists())
            package, files = self.fixture_sdk(tmp)
            member, _ = files['WebView2Loader.dll']
            files['WebView2Loader.dll'] = member, '0' * 64
            with mock.patch.object(build, 'WEBVIEW2_PACKAGE_SHA256', build.sha256_file(package)), \
                 mock.patch.object(build, 'WEBVIEW2_FILES', files):
                with self.assertRaisesRegex(build.ReleaseError, 'file SHA-256 mismatch'):
                    build.extract_webview2_sdk(package, dest)
            self.assertFalse(dest.exists())

    def test_native_archive_requires_exact_files_and_pinned_sdk(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, old = make_stage(tmp)
            self.assertIs(old['native_window'], False)
            self.assertIsNone(old['webview2_sdk'])
            self.assertNotIn('webview2_package_sha256', old)
            package, files = self.fixture_sdk(tmp)
            dest = stage / build.NATIVE_WINDOW_DIR
            with mock.patch.object(build, 'WEBVIEW2_PACKAGE_SHA256', build.sha256_file(package)), \
                 mock.patch.object(build, 'WEBVIEW2_FILES', files):
                build.extract_webview2_sdk(package, dest)
                with self.assertRaisesRegex(build.ReleaseError, 'exactly'):
                    build.collect_manifest(stage, build.read_version())
                (dest / 'BabyMindWindow.exe').write_bytes(b'fixture shell')
                manifest = build.collect_manifest(stage, build.read_version())
                self.assertIs(manifest['native_window'], True)
                self.assertEqual(manifest['webview2_sdk'], build.WEBVIEW2_VERSION)
                self.assertEqual(manifest['webview2_package_sha256'], build.sha256_file(package))
                build.write_manifest(stage, manifest)
                archive = Path(tmp) / 'native.zip'
                build.write_archive(stage, 'BabyMind-PC-' + build.read_version(), archive)
                self.assertEqual(build.check_archive(archive), [])
                self.assertEqual(build.verify_extracted(stage), [])

                manifest['native_window'] = False
                build.write_manifest(stage, manifest)
                build.write_archive(stage, 'BabyMind-PC-' + build.read_version(), archive)
                self.assertTrue(any('native_window manifest flag' in e for e in build.check_archive(archive)))

                manifest['native_window'] = True
                build.write_manifest(stage, manifest)
                (dest / 'WebView2Loader.dll').write_bytes(b'tampered SDK')
                build.write_archive(stage, 'BabyMind-PC-' + build.read_version(), archive)
                self.assertTrue(any('SDK file SHA-256 mismatch' in e for e in build.check_archive(archive)))
                self.assertTrue(any('SDK file SHA-256 mismatch' in e for e in build.verify_extracted(stage)))

                (dest / 'unexpected.dll').write_bytes(b'extra')
                with self.assertRaisesRegex(build.ReleaseError, 'exactly'):
                    build.collect_manifest(stage, build.read_version())
                build.write_archive(stage, 'BabyMind-PC-' + build.read_version(), archive)
                self.assertTrue(any('exactly' in e for e in build.check_archive(archive)))

class TestArchive(unittest.TestCase):
    def test_manifest_and_archive_are_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, manifest = make_stage(tmp)
            paths = [item['path'] for item in manifest['files']]
            self.assertEqual(paths, sorted(paths))
            self.assertNotIn('manifest.json', paths)
            sample = next(item for item in manifest['files'] if item['path'] == 'Host.cmd')
            self.assertEqual(sample['size'], len(b'stub:Host.cmd'))
            self.assertEqual(sample['sha256'], hashlib.sha256(b'stub:Host.cmd').hexdigest())

            repo_version = build.read_version()
            root_name = 'BabyMind-PC-' + repo_version
            one = Path(tmp) / 'one.zip'
            two = Path(tmp) / 'two.zip'
            build.write_archive(stage, root_name, one)
            build.write_archive(stage, root_name, two)
            self.assertEqual(build.sha256_file(one), build.sha256_file(two))
            self.assertEqual(build.check_archive(one), [])
            with zipfile.ZipFile(one) as zf:
                self.assertIsNone(zf.testzip())
                names = zf.namelist()
                self.assertIn(root_name + '/manifest.json', names)
                self.assertIn(root_name + '/HostDemo.cmd', names)
                info = zf.getinfo(root_name + '/Host.cmd')
                self.assertEqual(info.date_time, build.ZIP_DATE)
                self.assertTrue(all(name.startswith(root_name + '/') for name in names))

    def test_check_archive_rejects_cache_and_manifest_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, _ = make_stage(tmp)
            root_name = 'BabyMind-PC-' + build.read_version()
            good = Path(tmp) / 'good.zip'
            build.write_archive(stage, root_name, good)
            self.assertEqual(build.check_archive(good), [])

            extra = stage / 'app' / 'host_app' / '__pycache__' / 'x.pyc'
            extra.parent.mkdir(parents=True)
            extra.write_bytes(b'x')
            bad = Path(tmp) / 'bad.zip'
            build.write_archive(stage, root_name, bad)
            errors = build.check_archive(bad)
            self.assertTrue(any('forbidden entry' in e and '__pycache__' in e for e in errors), errors)
            self.assertTrue(any('manifest file list mismatch' in e for e in errors), errors)

    def test_check_archive_rejects_bad_manifest_version_and_bad_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, _ = make_stage(tmp, version='9.9.9')
            root_name = 'BabyMind-PC-9.9.9'
            wrong = Path(tmp) / 'wrong.zip'
            build.write_archive(stage, root_name, wrong)
            errors = build.check_archive(wrong)
            self.assertTrue(any('manifest version' in e for e in errors), errors)

            corrupt = Path(tmp) / 'corrupt.zip'
            corrupt.write_bytes(b'not a zip file')
            self.assertTrue(any('not a zip archive' in e for e in build.check_archive(corrupt)))

    def test_verify_extracted_detects_tamper_and_extra_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, _ = make_stage(tmp)
            root_name = 'BabyMind-PC-' + build.read_version()
            archive = Path(tmp) / 'pkg.zip'
            build.write_archive(stage, root_name, archive)
            extract = Path(tmp) / 'extract'
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(extract)
            pkg = extract / root_name
            self.assertEqual(build.verify_extracted(pkg), [])

            (pkg / 'Host.cmd').write_bytes(b'tampered')
            (pkg / 'extra.txt').write_text('extra', encoding='utf-8')
            errors = build.verify_extracted(pkg)
            self.assertTrue(any('Host.cmd' in e and ('size mismatch' in e or 'sha256 mismatch' in e) for e in errors), errors)
            self.assertTrue(any('unexpected file' in e and 'extra.txt' in e for e in errors), errors)

    def test_release_sources_are_device_neutral(self):
        sources = build.select_sources(ROOT)
        build.validate_device_neutral(sources)
        for src, dest in sources:
            if dest.endswith(('.py', '.js', '.html', '.css', '.md', '.txt')):
                text = Path(src).read_text(encoding='utf-8')
                self.assertEqual(build.device_specific_values(text), [], dest)

    def test_device_specific_literals_are_rejected_but_cidr_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad = root / 'bad.py'
            bad.write_text("IDENTITY='10.23.45.67'\nNAME='maixcam2-testfixture.local'\n", encoding='utf-8')
            with self.assertRaises(build.ReleaseError) as ctx:
                build.validate_device_neutral([(bad, 'app/bad.py')])
            message = str(ctx.exception)
            self.assertIn('app/bad.py', message)
            self.assertNotIn('10.23.45.67', message)
            self.assertNotIn('maixcam2-testfixture', message)
            good = root / 'good.py'
            good.write_text("NETS=('192.168.0.0/16','10.0.0.0/8','172.16.0.0/12')\nHOST='127.0.0.1'\n", encoding='utf-8')
            build.validate_device_neutral([(good, 'app/good.py')])

    def test_scan_rejects_unreadable_text_and_private_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'a.js'
            for content in (None, b'\xff\xfe', b'https://10.23.45.67/health', b'http://10.23.45.67/24/test'):
                if content is not None:
                    path.write_bytes(content)
                with self.subTest(content=content), self.assertRaises(build.ReleaseError):
                    build.validate_device_neutral([(path, 'a.js')])

    def test_forbidden_reason_rules(self):
        cases = {
            'app/host_app/__pycache__/x.pyc': 'Python cache',
            'app/host_app/old.pyc': 'bytecode',
            'data/care.db': 'database',
            'certs/token': 'pairing',
            'app/Camera.JSON': 'private',
            'app/ai.json': 'private',
            'app/ai.dpapi': 'private',
            'app/ai.key': 'private',
            'app/.env.development': 'private',
            'certs/secret.KEY': 'key',
            'certs/cert.pem': 'key',
            'tests/test_x.py': 'development-only',
            'outputs/log.txt': 'development-only',
            'app/host_app/outputs/report.txt': 'development-only',
            'app/host_app/synthetic.wav': 'media, log',
            'app/host_app/synthetic.jsonl': 'media, log',
            'app/host_app/secrets.py': 'private',
        }
        for rel, expected in cases.items():
            self.assertIn(expected, build._forbidden_reason(rel), rel)
        self.assertEqual(build._forbidden_reason('app/host_app/ui/index.html'), '')
        self.assertEqual(build._forbidden_reason('manifest.json'), '')


if __name__ == '__main__':
    unittest.main()
