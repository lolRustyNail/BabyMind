# -*- coding: utf-8 -*-
"""Build and verify the portable Windows release of the BabyMind PC companion.

The release is self-contained for Windows x64:
  - host_app (sources + responsive UI) and the minimal device modules it imports
    (board_link / carelog / questions / vision face-review helper);
  - the official Python 3.12.7 embeddable runtime (pinned URL + SHA-256);
  - Pillow 13.0.0 copied from the project virtualenv for frames and image handling;
  - optionally, the pinned Microsoft WebView2 SDK and the native Windows shell
    (requires the existing Evergreen WebView2 Runtime; Chrome/Edge remain fallback);
  - usage notes, validation record and a per-file manifest.

No business data, pairing material, camera logs, tests or outputs are included.
Use:
  .venv\\Scripts\\python.exe -X utf8 build_host_release.py
"""
import argparse
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RELEASE_NAME = 'BabyMind-PC'
PYTHON_VERSION = '3.12.7'
PYTHON_URL = 'https://www.python.org/ftp/python/3.12.7/python-3.12.7-embed-amd64.zip'
PYTHON_SHA256 = '0d57bb6cb078b74d23dbfe91f77d6780d45bed328911609f1f7ee2ba1606bf44'
PYTHON_ARCHIVE = 'python-3.12.7-embed-amd64.zip'
PILLOW_VERSION = '13.0.0'
WEBVIEW2_VERSION = '1.0.3650.58'
WEBVIEW2_PACKAGE_SHA256 = '911a472128c82ac8baa0c486c23342cc9dd6e7dc50d754e676726642ca065c60'
WEBVIEW2_PACKAGE_URL = ('https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/'
                        + WEBVIEW2_VERSION + '/microsoft.web.webview2.'
                        + WEBVIEW2_VERSION + '.nupkg')
NATIVE_WINDOW_DIR = 'native-window'
NATIVE_HOST = NATIVE_WINDOW_DIR + '/BabyMindWindow.exe'
# Exact x64 .NET Framework assets from the verified Microsoft-signed NuGet package.
# Do not ship arbitrary SDK files, other architectures, or an installer/runtime.
WEBVIEW2_FILES = {
    'Microsoft.Web.WebView2.Core.dll': ('lib/net462/Microsoft.Web.WebView2.Core.dll',
        '2b999d1775004e98b32f281f4518f3952df650970748527ef5b54fa9979d6c9c'),
    'Microsoft.Web.WebView2.WinForms.dll': ('lib/net462/Microsoft.Web.WebView2.WinForms.dll',
        'bbc50575b6a191fd433df854227921937f256e91a81b47c697d95ea8ed027ff6'),
    'WebView2Loader.dll': ('runtimes/win-x64/native/WebView2Loader.dll',
        '8427b1fc58ec707813e5c0a51eb5d69397bb333250a7b891be4d3b123f1e0f1c'),
    'LICENSE.txt': ('LICENSE.txt',
        '0af8f1b807512aae39c2ac1aa4d0cae65cabecb6fd554b8439a5162a0d6eca55'),
    'NOTICE.txt': ('NOTICE.txt',
        '106423785c5b7eba0a8e61d1837f2132e9c828e20ad530f565d981c1df60dd90'),
}
CAMERA_FIRMWARE = '0.3.2'
ZIP_DATE = (2026, 12, 20, 0, 0, 0)
APP_FILES = (
    'app/host_app/__init__.py',
    'app/host_app/__main__.py',
    'app/host_app/ui/index.html',
    'app/host_app/ui/app.js',
    'app/host_app/ui/devices.js',
    'app/host_app/ui/devices.css',
    'app/host_app/preferences.py',
    'app/host_app/ui/system.js',
    'app/host_app/ui/setup.js',
    'app/host_app/ui/report.js',
    'app/host_app/report.py',
    'app/host_app/ui/trends.js',
    'app/host_app/ui/workspace.css',
    'app/host_app/alerts.py',
    'app/host_app/companion.py',
    'app/host_app/win_tray.py',
    'app/host_app/intercom.py',
    'app/host_app/ui/intercom.js',
    'app/host_app/ui/intercom.css',
    'app/host_app/ui/capture.js',
    'app/host_app/ui/baby_rig.js',
    'app/host_app/ui/avatar.js',
    'app/host_app/ui/pose_continuity.js',
    'app/host_app/ui/style.css',
    'app/host_app/ui/ai.js',
    'app/host_app/ui/ai.css',
    'app/host_app/ui/story.js',
    'app/host_app/device.py',
    'app/host_app/service.py',
    'app/host_app/story.py',
    'app/host_app/ai/__init__.py',
    'app/host_app/ai/types.py',
    'app/host_app/ai/settings.py',
    'app/host_app/ai/key_store.py',
    'app/host_app/ai/gate.py',
    'app/host_app/ai/limits.py',
    'app/host_app/ai/usage.py',
    'app/host_app/ai/transport.py',
    'app/host_app/ai/map.py',
    'app/host_app/ai/local.py',
    'app/host_app/ai/mock.py',
    'app/host_app/ai/service.py',
    'app/pineacam_app/monitor/board_link.py',
    'app/pineacam_app/monitor/carelog.py',
    'app/pineacam_app/monitor/questions.py',
    'app/pineacam_app/monitor/vision.py',
    'app/pineacam_app/monitor/retrieval.py',
    'app/pineacam_app/monitor/speaker.py',
)
MINIMAL_DEVICE_MODULES = (
    'pineacam_app/babymind/deploy.py',
    'pineacam_app/monitor/board_link.py',
    'pineacam_app/monitor/carelog.py',
    'pineacam_app/monitor/questions.py',
    'pineacam_app/monitor/vision.py',
    'pineacam_app/monitor/retrieval.py',
    'pineacam_app/monitor/speaker.py',
)
OPTIONAL_PACKAGE_FILES = (
    'pineacam_app/__init__.py',
    'pineacam_app/monitor/__init__.py',
)
DOC_SOURCES = (
    ('docs/上位机使用说明.md', '使用说明.md'),
    ('docs/上位机验证记录.md', '验证记录.md'),
)
LICENSE_NOTE = """BabyMind 电脑端发布包 · 第三方组件许可说明

本发布包包含以下第三方组件，均按其原始许可随包分发：

1. Python 3.12.7（Windows embeddable package，python.org）
   - 许可：Python Software Foundation License Version 2
   - 许可全文：runtime/python/LICENSE.txt
   - 来源：https://www.python.org/ftp/python/3.12.7/python-3.12.7-embed-amd64.zip
   - SHA-256：{python_sha}

2. Pillow {pillow_version}（用于演示抽帧绘制、上传前帧重编码与图像处理）
   - 许可：MIT-CMU / HPND
   - 许可全文：runtime/site-packages/pillow-{pillow_version}.dist-info/licenses/LICENSE
   - 来源：项目 .venv 中已安装的 pillow=={pillow_version}

3. jsQR 1.4.0 用于在电脑本地识别相机配对码
   - Apache License 2.0 全文位于 app/host_app/ui/jsQR.js 文件开头
   - https://github.com/cozmo/jsQR

BabyMind 自有代码使用 AGPL-3.0-only，见 LICENSE。第三方与素材范围见 THIRD_PARTY.md。
""".replace('\r\n', '\n')


class ReleaseError(Exception):
    """Build or verification failed with a user-readable message."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_version(root=ROOT):
    text = (Path(root) / 'host_app' / '__init__.py').read_text(encoding='utf-8')
    match = re.search(r"^__version__\s*=\s*'([0-9]+\.[0-9]+\.[0-9]+)'", text, re.M)
    if not match:
        raise ReleaseError('host_app/__init__.py has no __version__')
    return match.group(1)


HOST_SOURCE_SUFFIXES = frozenset(('.py', '.js', '.css', '.html'))


def _plain_source(path, root):
    # The package may contain only local source files, not files reached through
    # a symlink/junction into a different tree (including ignored private data).
    relative = path.relative_to(root)
    walk = root
    for part in relative.parts:
        walk = walk / part
        if walk.is_symlink() or getattr(walk, 'is_junction', lambda: False)():
            raise ReleaseError('release source uses a link: ' + relative.as_posix())


def select_sources(root=ROOT):
    """Return (source path, archive path) pairs for the release application tree."""
    root = Path(root)
    selected = []
    host_dir = root / 'host_app'
    _plain_source(host_dir, root)
    if not host_dir.is_dir():
        raise ReleaseError('host_app directory is missing')
    directories = [host_dir]
    while directories:
        for path in directories.pop().iterdir():
            if path.name == '__pycache__' or path.suffix in ('.pyc', '.pyo'):
                continue
            _plain_source(path, root)
            rel = path.relative_to(root).as_posix()
            if path.is_dir():
                directories.append(path)
            elif path.is_file():
                if path.suffix not in HOST_SOURCE_SUFFIXES:
                    raise ReleaseError('unexpected non-source file in host_app: ' + rel)
                selected.append((path, 'app/' + rel))
    for rel in MINIMAL_DEVICE_MODULES:
        path = root / rel
        _plain_source(path, root)
        if not path.is_file():
            raise ReleaseError('required module is missing: ' + rel)
        selected.append((path, 'app/' + rel))
    for rel in OPTIONAL_PACKAGE_FILES:
        path = root / rel
        _plain_source(path, root)
        if path.is_file():
            selected.append((path, 'app/' + rel))
    for rel, dest in DOC_SOURCES:
        path = root / rel
        _plain_source(path, root)
        if not path.is_file():
            raise ReleaseError('required document is missing: ' + rel)
        selected.append((path, dest))
    selected.sort(key=lambda item: item[1])
    return selected


def validate_sources(sources):
    names = {dest for _, dest in sources}
    missing = [name for name in APP_FILES if name not in names]
    missing += [dest for _, dest in DOC_SOURCES if dest not in names]
    if missing:
        raise ReleaseError('release is missing: ' + ', '.join(missing))


PRIVATE_IPV4_RE = re.compile(
    r'(?<![\d.])(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}'
    r'|192\.168\.\d{1,3}\.\d{1,3}'
    r'|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?!\d)')
LAN_CIDR_RE = re.compile(
    r'(?<![\d./])(?:192\.168\.0\.0/16|10\.0\.0\.0/8|172\.16\.0\.0/12)(?![\w/])')
DEVICE_HOSTNAME_RE = re.compile(r'(?i)\bmaixcam2-[0-9a-z]+\b')
CONFIG_SCAN_SUFFIXES = ('.py', '.js', '.html', '.css', '.md', '.txt', '.json', '.cmd')


def device_specific_values(text):
    """Return hard-coded device network literals found in source or docs."""
    return sorted(set(PRIVATE_IPV4_RE.findall(LAN_CIDR_RE.sub('', text)))
                  | set(DEVICE_HOSTNAME_RE.findall(text)))


def validate_device_neutral(sources):
    """Refuse to package device-specific IPs or mDNS names.

    LAN CIDR constants (e.g. 192.168.0.0/16) and loopback examples are allowed;
    camera addresses and paired identities belong in the local runtime config.
    """
    errors = []
    for src, dest in sources:
        forbidden = _forbidden_reason(str(dest).replace('\\', '/'))
        if forbidden:
            errors.append('%s (%s)' % (dest, forbidden))
            continue
        if Path(dest).suffix.lower() not in CONFIG_SCAN_SUFFIXES:
            continue
        try:
            text = Path(src).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            errors.append('%s cannot be verified as UTF-8' % dest)
            continue
        values = device_specific_values(text)
        if values:
            errors.append('%s contains %d device-specific value(s)' % (dest, len(values)))
    if errors:
        raise ReleaseError('release contains device-specific configuration: ' + '; '.join(errors))


def launcher_script(extra_args):
    """Batch file run by double-click inside an extracted release."""
    if not extra_args or any(ord(ch) > 127 for ch in extra_args):
        raise ReleaseError('launcher arguments must be ASCII')
    return (
        '@echo off\r\n'
        'setlocal\r\n'
        'cd /d "%~dp0"\r\n'
        'if not exist "runtime\\python\\python.exe" (\r\n'
        '  echo [BabyMind] Bundled runtime not found. Please extract the whole zip again.\r\n'
        '  pause\r\n'
        '  exit /b 1\r\n'
        ')\r\n'
        f'"runtime\\python\\python.exe" -X utf8 -m host_app {extra_args} %*\r\n'
        'if errorlevel 1 pause\r\n'
        'endlocal\r\n'
    )


def patch_pth(text):
    """Configure python312._pth for the extracted app and Pillow."""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or line.startswith('import '):
            continue
        if line not in lines:
            lines.append(line)
    for extra in (r'..\site-packages', r'..\..\app'):
        if extra not in lines:
            lines.append(extra)
    lines.append('import site')
    return '\n'.join(lines) + '\n'


def find_pillow_source(root=ROOT):
    """Locate an installed Pillow (PIL + dist-info) with compiled extensions."""
    candidates = [Path(root) / '.venv' / 'Lib' / 'site-packages']
    try:
        import PIL  # type: ignore
        candidates.append(Path(PIL.__file__).resolve().parent.parent)
    except Exception:
        pass
    for site in candidates:
        pil = site / 'PIL'
        dist = site / f'pillow-{PILLOW_VERSION}.dist-info'
        if (pil / '__init__.py').is_file() and dist.is_dir() and list(pil.glob('_imaging*.pyd')):
            return site, pil, dist
    raise ReleaseError('Pillow %s is not installed in .venv (PIL + .pyd not found)' % PILLOW_VERSION)


def _ignore_cache(directory, names):
    ignored = []
    for name in names:
        if name == '__pycache__' or name.endswith(('.pyc', '.pyo')):
            ignored.append(name)
    return ignored


def ensure_runtime_zip(output_dir, runtime_zip=None):
    """Return a verified embeddable-Python zip, downloading to output/_cache if needed."""
    if runtime_zip:
        path = Path(runtime_zip)
        if not path.is_file():
            raise ReleaseError('runtime zip not found: %s' % path)
    else:
        cache = Path(output_dir) / '_cache'
        cache.mkdir(parents=True, exist_ok=True)
        path = cache / PYTHON_ARCHIVE
        if not path.is_file():
            print('[runtime] downloading %s' % PYTHON_URL, flush=True)
            temp = path.with_suffix(path.suffix + '.part')
            try:
                with urllib.request.urlopen(PYTHON_URL, timeout=90) as response, open(temp, 'wb') as out:
                    shutil.copyfileobj(response, out)
                os.replace(temp, path)
            finally:
                if temp.exists():
                    temp.unlink()
    actual = sha256_file(path)
    if actual != PYTHON_SHA256:
        raise ReleaseError('runtime zip SHA-256 mismatch: %s' % actual)
    return path


def prepare_runtime(stage, runtime_zip, root=ROOT):
    runtime_root = stage / 'runtime'
    python_dir = runtime_root / 'python'
    python_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(runtime_zip) as zf:
        bad = zf.testzip()
        if bad:
            raise ReleaseError('runtime zip is corrupt at ' + bad)
        for info in zf.infolist():
            name = info.filename
            if name.startswith('/') or '..' in name.replace('\\', '/').split('/'):
                raise ReleaseError('unsafe runtime zip entry: ' + name)
        zf.extractall(python_dir)
    pth = python_dir / 'python312._pth'
    if not (python_dir / 'python.exe').is_file() or not pth.is_file():
        raise ReleaseError('unexpected runtime zip layout')
    pth.write_bytes(patch_pth(pth.read_text(encoding='utf-8')).replace('\n', '\r\n').encode('ascii'))
    site, pil_src, dist_src = find_pillow_source(root)
    site_dir = runtime_root / 'site-packages'
    site_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(pil_src, site_dir / 'PIL', ignore=_ignore_cache)
    shutil.copytree(dist_src, site_dir / dist_src.name, ignore=_ignore_cache)
    return {'python': PYTHON_VERSION, 'pillow': PILLOW_VERSION, 'pillow_source': str(site)}


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


def build_launchers(root, stage):
    from pineacam_app.babymind.appearance import mark
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    with tempfile.TemporaryDirectory() as tmp:
        icon = Path(tmp) / 'BabyMind.ico'
        mark(256).save(icon, format='ICO')
        for name, mode in [('BabyMind', 'LIVE'), ('BabyMindDemo', 'DEMO')]:
            subprocess.run([str(compiler), '/nologo', '/target:winexe', '/optimize+', '/codepage:65001',
                            '/reference:System.Windows.Forms.dll', '/define:'+mode, '/win32icon:'+str(icon),
                            '/out:'+str(stage / (name+'.exe')), str(root / 'windows/Launcher.cs')], check=True)


def _native_paths(paths):
    return {path for path in paths if path.casefold() == NATIVE_WINDOW_DIR
            or path.casefold().startswith(NATIVE_WINDOW_DIR + '/')}


def _native_required():
    return {NATIVE_HOST} | {NATIVE_WINDOW_DIR + '/' + name for name in WEBVIEW2_FILES}


def _native_metadata(paths):
    present = _native_paths(paths)
    if not present:
        return {'native_window': False, 'webview2_sdk': None}
    if present != _native_required():
        raise ReleaseError('native window must contain exactly the pinned host, SDK and license files')
    return {'native_window': True, 'webview2_sdk': WEBVIEW2_VERSION,
            'webview2_package_sha256': WEBVIEW2_PACKAGE_SHA256}


def _native_manifest_errors(manifest, paths, digest=None):
    try:
        expected = _native_metadata(paths)
    except ReleaseError as exc:
        return [str(exc)]
    errors = []
    # Old, browser-only manifests did not include native metadata.
    enabled = manifest.get('native_window', False)
    if type(enabled) is not bool or enabled != expected['native_window']:
        errors.append('native_window manifest flag does not match packaged files')
    if manifest.get('webview2_sdk') != expected['webview2_sdk']:
        errors.append('native window SDK version mismatch')
    if manifest.get('webview2_package_sha256') != expected.get('webview2_package_sha256'):
        errors.append('native window SDK package hash mismatch')
    if expected['native_window']:
        items = manifest.get('files') or []
        if not isinstance(items, list):
            return errors + ['native window manifest file list malformed']
        files = {}
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('path'), str):
                continue
            rel = item['path']
            if rel in files and rel in _native_required():
                errors.append('duplicate native window manifest file: ' + rel)
            files[rel] = item.get('sha256')
        for name, (_, pinned) in WEBVIEW2_FILES.items():
            rel = NATIVE_WINDOW_DIR + '/' + name
            if files.get(rel) != pinned or (digest is not None and digest(rel) != pinned):
                errors.append('native window SDK file SHA-256 mismatch: ' + rel)
    return errors


def extract_webview2_sdk(package, dest):
    """Read only the pinned, redistributable SDK assets from an explicit local NuGet package.

    The approved SHA-256 identifies the Microsoft/NuGet author- and repository-signed
    package. No download, installer, registry changes or package-manager invocation.
    """
    package, dest = Path(package), Path(dest)
    if not package.is_file():
        raise ReleaseError('WebView2 package not found: %s' % package)
    if sha256_file(package) != WEBVIEW2_PACKAGE_SHA256:
        raise ReleaseError('WebView2 package SHA-256 mismatch (expected signed SDK %s)' % WEBVIEW2_VERSION)
    assets = {}
    try:
        with zipfile.ZipFile(package) as zf:
            for name, (member, pinned) in WEBVIEW2_FILES.items():
                if zf.namelist().count(member) != 1:
                    raise ReleaseError('WebView2 package missing or duplicate required member: ' + member)
                data = zf.read(member)
                if sha256_bytes(data) != pinned:
                    raise ReleaseError('WebView2 SDK file SHA-256 mismatch: ' + member)
                assets[name] = data
    except zipfile.BadZipFile as exc:
        raise ReleaseError('invalid WebView2 package') from exc
    dest.mkdir(parents=True, exist_ok=True)
    for name, data in assets.items():
        (dest / name).write_bytes(data)


def build_native_window(root, stage, package):
    from pineacam_app.babymind.appearance import mark
    root = Path(root)
    source = root / 'windows' / 'NativeHost.cs'
    _plain_source(source, root)
    if not source.is_file():
        raise ReleaseError('native window host source is missing')
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    target = Path(stage) / NATIVE_WINDOW_DIR
    extract_webview2_sdk(package, target)
    manifest = source.with_suffix('.manifest')
    _plain_source(manifest, root)
    args = ['/win32manifest:' + str(manifest)] if manifest.is_file() else []
    with tempfile.TemporaryDirectory() as tmp:
        icon = Path(tmp) / 'BabyMind.ico'
        mark(256).save(icon, format='ICO')
        refs = ['System', 'System.Core', 'System.Drawing', 'System.Windows.Forms',
                'System.Web.Extensions', 'Microsoft.CSharp', 'System.Net.Http']
        subprocess.run([str(compiler), '/nologo', '/target:winexe', '/platform:x64',
                        '/optimize+', '/codepage:65001', '/win32icon:' + str(icon),
                        '/out:' + str(target / 'BabyMindWindow.exe'),
                        *['/reference:' + name + '.dll' for name in refs],
                        *['/reference:' + str(target / name) for name in WEBVIEW2_FILES
                          if name.startswith('Microsoft.') and name.endswith('.dll')],
                        *args, str(source)], check=True)


def compile_setup(root, output, resources=(), harness=None):
    from pineacam_app.babymind.appearance import mark
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    with tempfile.TemporaryDirectory() as tmp:
        icon = Path(tmp) / 'BabyMind.ico'
        mark(256).save(icon, format='ICO')
        refs = ['System.Windows.Forms', 'System.Drawing', 'Microsoft.CSharp',
                'System.IO.Compression', 'System.Web.Extensions']
        args = ['/target:exe', '/main:SetupTest', str(harness)] if harness else ['/target:winexe']
        subprocess.run([str(compiler), '/nologo', '/optimize+', '/codepage:65001',
                        '/win32icon:'+str(icon), '/out:'+str(output),
                        *['/reference:'+name+'.dll' for name in refs],
                        *['/resource:'+str(file)+','+name for file, name in resources],
                        *args, str(root / 'windows/Setup.cs')], check=True)


def build_setup(root, zip_path, version, digest):
    output = zip_path.with_name(f'BabyMind-Setup-{version}.exe')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        release = Path(tmp) / 'release.txt'
        release.write_text(version+' '+digest, encoding='ascii')
        binary = Path(tmp) / output.name
        compile_setup(root, binary, [(zip_path, 'payload'), (release, 'release')])
        subprocess.run([str(binary.resolve()), '--verify'], check=True, timeout=30)
        binary.replace(output)
    sha = sha256_file(output)
    output.with_suffix('.exe.sha256').write_text(sha+'  '+output.name+'\n', encoding='ascii')
    return dict(setup=output.name, setup_sha256=sha, setup_size=output.stat().st_size)


def stage_tree(root, stage, runtime_zip, webview2_package=None):
    """Populate the staging directory; return manifest metadata (without files list)."""
    root = Path(root)
    version = read_version(root)
    sources = select_sources(root)
    validate_sources(sources)
    validate_device_neutral(sources)
    for src, dest in sources:
        target = stage / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
    for notice in ('LICENSE', 'THIRD_PARTY.md'):
        source = root / notice
        _plain_source(source, root)
        shutil.copyfile(source, stage / notice)
    runtime = prepare_runtime(stage, runtime_zip, root)
    build_launchers(root, stage)
    if webview2_package:
        build_native_window(root, stage, webview2_package)
    write_text(stage / 'Host.cmd', launcher_script('--window'))
    write_text(stage / 'HostDemo.cmd', launcher_script('--demo --window'))
    write_text(stage / '第三方许可说明.txt',
               LICENSE_NOTE.format(python_sha=PYTHON_SHA256, pillow_version=PILLOW_VERSION))
    if webview2_package:
        # LICENSE and NOTICE are unmodified beside the native SDK binaries.
        note = stage / NATIVE_WINDOW_DIR / 'NOTICE.txt'
        if not note.is_file():
            raise ReleaseError('WebView2 NOTICE was not staged')
    return {'version': version, 'python': runtime['python'], 'pillow': runtime['pillow']}


def collect_manifest(stage, version):
    """Hash every staged file (manifest.json itself excluded)."""
    stage = Path(stage)
    files = []
    for path in sorted(stage.rglob('*'), key=lambda p: p.relative_to(stage).as_posix()):
        if not path.is_file():
            continue
        rel = path.relative_to(stage).as_posix()
        if rel == 'manifest.json':
            continue
        files.append({'path': rel, 'size': path.stat().st_size, 'sha256': sha256_file(path)})
    native = _native_metadata(item['path'] for item in files)
    errors = _native_manifest_errors({**native, 'files': files}, [item['path'] for item in files])
    if errors:
        raise ReleaseError('; '.join(errors))
    return {
        'name': RELEASE_NAME,
        'version': version,
        'platform': 'windows-x64',
        'compatible_camera_firmware': CAMERA_FIRMWARE,
        'python': PYTHON_VERSION,
        'pillow': PILLOW_VERSION,
        **native,
        'documents': [dest for _, dest in DOC_SOURCES],
        'files': files,
    }


def write_manifest(stage, manifest):
    payload = json.dumps(manifest, ensure_ascii=False, indent=2) + '\n'
    (Path(stage) / 'manifest.json').write_bytes(payload.encode('utf-8'))


def write_archive(stage, root_name, zip_path):
    """Write a deterministic zip (fixed timestamps/order) with root folder prefix."""
    stage = Path(stage)
    entries = []
    for path in stage.rglob('*'):
        if path.is_file():
            rel = path.relative_to(stage).as_posix()
            entries.append((rel, path))
    entries.sort(key=lambda item: item[0])
    zip_path = Path(zip_path)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    temp = zip_path.with_name(zip_path.name + '.tmp')
    if temp.exists():
        temp.unlink()
    with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, path in entries:
            info = zipfile.ZipInfo(f'{root_name}/{rel}', date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            zf.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    os.replace(temp, zip_path)
    return zip_path


def _forbidden_reason(rel):
    parts = rel.casefold().split('/')
    leaf = parts[-1]
    if (leaf in ('camera.json', 'ai.json', 'ai.key', '.env', 'known_hosts') or leaf.startswith(('.env.', 'secrets.', 'id_rsa', 'id_ed25519'))
            or leaf.endswith('.dpapi') or '.dpapi.' in leaf):
        return 'private settings'
    if '__pycache__' in parts:
        return 'Python cache directory'
    if leaf.endswith(('.pyc', '.pyo')):
        return 'compiled Python bytecode'
    if leaf.endswith(('.sqlite', '.sqlite3', '.db', '.pem', '.key', '.crt', '.cer',
                      '.p12', '.pfx', '.jks')):
        return 'database or key material'
    if leaf.endswith(('.gguf', '.safetensors', '.onnx', '.pt', '.pth', '.axmodel')):
        return 'model weights'
    if leaf in ('token', 'cert.pem', 'bm.cfg', 'bm.new'):
        return 'pairing material'
    if any(p in ('outputs', 'datasets', 'models', 'tests', 'runs', '.git', '.cache', '.ssh',
                 'node_modules', 'build', 'dist') for p in parts[:-1]):
        return 'development-only directory'
    if leaf.endswith(('.wav', '.mp3', '.aac', '.mp4', '.mov', '.avi', '.mkv', '.webm',
                      '.jpg', '.jpeg', '.png', '.webp', '.bmp', '.m4v', '.jsonl', '.log',
                      '.tmp', '.bak', '.tflite', '.mud')):
        return 'media, log or development file'
    return ''


def check_archive(zip_path):
    """Structural verification; returns a list of problems (empty means OK)."""
    errors = []
    try:
        with zipfile.ZipFile(zip_path) as zf:
            bad = zf.testzip()
            if bad:
                errors.append('corrupt zip entry: ' + bad)
            names = zf.namelist()
            if len(names) != len(set(names)):
                errors.append('duplicate zip entries')
            manifest_entries = [n for n in names if n.endswith('/manifest.json') and n.count('/') == 1]
            if len(manifest_entries) != 1:
                return errors + ['expected one top-level manifest.json']
            root_name = manifest_entries[0][:-len('/manifest.json')]
            if not re.fullmatch(r'[A-Za-z0-9._-]+', root_name):
                errors.append('unexpected root folder: ' + root_name)
            actual = set()
            for name in names:
                if name.endswith('/'):
                    continue
                if not name.startswith(root_name + '/') or '\\' in name:
                    errors.append('entry outside root folder: ' + name)
                    continue
                rel = name[len(root_name) + 1:]
                if not rel or rel.startswith('/') or '..' in rel.split('/'):
                    errors.append('unsafe entry path: ' + name)
                    continue
                reason = _forbidden_reason(rel)
                if reason:
                    errors.append('forbidden entry (%s): %s' % (reason, rel))
                actual.add(rel)
            for required in APP_FILES + ('BabyMind.exe', 'BabyMindDemo.exe', 'Host.cmd', 'HostDemo.cmd', 'manifest.json',
                                         '使用说明.md', '验证记录.md',
                                         'runtime/python/python.exe', 'runtime/python/python312._pth',
                                         'runtime/site-packages/PIL/__init__.py'):
                if required not in actual:
                    errors.append('missing entry: ' + required)
            try:
                manifest = json.loads(zf.read(manifest_entries[0]).decode('utf-8'))
            except Exception as exc:
                return errors + ['manifest.json is unreadable: %s' % exc]
            if manifest.get('version') != read_version():
                errors.append('manifest version does not match host_app.__version__')
            listed = set()
            for item in manifest.get('files') or []:
                if not isinstance(item, dict) or not isinstance(item.get('path'), str):
                    errors.append('manifest file entry is malformed')
                    continue
                listed.add(item['path'])
            errors.extend(_native_manifest_errors(manifest, actual,
                lambda rel: sha256_bytes(zf.read(root_name + '/' + rel))))
            expected = actual - {'manifest.json'}
            if listed != expected:
                missing = sorted(expected - listed)[:3]
                extra = sorted(listed - expected)[:3]
                errors.append('manifest file list mismatch (missing=%s extra=%s)' % (missing, extra))
    except zipfile.BadZipFile as exc:
        errors.append('not a zip archive: %s' % exc)
    return errors


def verify_extracted(pkg_dir):
    """Compare extracted files to the manifest; return list of errors."""
    errors = []
    pkg_dir = Path(pkg_dir)
    manifest_path = pkg_dir / 'manifest.json'
    if not manifest_path.is_file():
        return ['manifest.json is missing after extraction']
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    listed = set()
    for item in manifest.get('files') or []:
        rel = item.get('path', '')
        listed.add(rel)
        path = pkg_dir / rel
        if not path.is_file():
            errors.append('listed file missing after extraction: ' + rel)
            continue
        if path.stat().st_size != item.get('size'):
            errors.append('size mismatch: ' + rel)
        elif sha256_file(path) != item.get('sha256'):
            errors.append('sha256 mismatch: ' + rel)
    actual = set()
    for path in pkg_dir.rglob('*'):
        if path.is_file():
            rel = path.relative_to(pkg_dir).as_posix()
            if rel != 'manifest.json':
                actual.add(rel)
    for rel in sorted(actual - listed):
        errors.append('unexpected file after extraction: ' + rel)
    errors.extend(_native_manifest_errors(manifest, actual,
                  lambda rel: sha256_file(pkg_dir / rel)))
    return errors


def _http(port, method, path, token, payload=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=20)
    headers = {'Authorization': 'Bearer ' + token}
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    try:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        conn.close()


def smoke_package(pkg_dir, timeout=45):
    """Run the extracted package's bundled runtime and exercise the demo API."""
    pkg_dir = Path(pkg_dir)
    exe = pkg_dir / 'runtime' / 'python' / 'python.exe'
    proc = None
    output_lines = []
    checks = []
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    env.pop('PYTHONHOME', None)
    # Even demo voice references have an app-data path. Keep the smoke test's
    # preferences in a fresh local sandbox, with no inherited live credentials.
    for name in ('BABYMIND_CAM_IP', 'BABYMIND_CAM_MDNS', 'BABYMIND_CAM_IDENTITY',
                 'BABYMIND_MAP_KEY', 'MAP_API_KEY'):
        env.pop(name, None)
    env['BABYMIND_CONFIG_DIR'] = str(pkg_dir.parent / 'smoke-config')
    env['HF_HUB_OFFLINE'] = '1'
    env['TRANSFORMERS_OFFLINE'] = '1'
    for name in ('BabyMind.exe','BabyMindDemo.exe'):
        subprocess.run([str(pkg_dir / name), '--version'],cwd=pkg_dir,env=env,check=True,timeout=20)

    manifest = json.loads((pkg_dir / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('native_window'):
        # Version query must exit before creating a WinForms/WebView2 window.
        # The Evergreen runtime is not required for the portable package check.
        subprocess.run([str(pkg_dir / NATIVE_HOST), '--version'], cwd=pkg_dir, env=env,
                       check=True, timeout=20)
        checks.append({'name': 'native-window-binary',
                       'detail': 'version query + pinned WebView2 SDK ' + WEBVIEW2_VERSION})

    def run_text(args, limit=30):
        return subprocess.run(args, cwd=str(pkg_dir), env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                              errors='replace', timeout=limit)

    try:
        res = run_text([str(exe), '--version'])
        if res.returncode != 0 or ('Python ' + PYTHON_VERSION) not in res.stdout:
            raise ReleaseError('bundled python --version failed: ' + res.stdout.strip())
        checks.append({'name': 'bundled-python', 'detail': res.stdout.strip()})

        probe = ('import host_app, PIL; from host_app.demo import DemoDevice; '
                 'print(host_app.__version__, PIL.__version__, PIL.__file__)')
        res = run_text([str(exe), '-c', probe])
        line = res.stdout.strip().splitlines()[-1] if res.stdout.strip() else ''
        if res.returncode != 0 or not line.startswith('%s %s ' % (read_version(), PILLOW_VERSION)):
            raise ReleaseError('bundled import probe failed: ' + res.stdout.strip())
        if 'site-packages' not in line:
            raise ReleaseError('Pillow was not loaded from the bundled site-packages')
        checks.append({'name': 'app-and-pillow-import', 'detail': 'version=Pillow ' + PILLOW_VERSION})

        proc = subprocess.Popen(
            [str(exe), '-X', 'utf8', '-m', 'host_app', '--demo', '--no-open', '--port', '0'],
            cwd=str(pkg_dir), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding='utf-8', errors='replace', bufsize=1)

        def pump():
            try:
                for line in proc.stdout:
                    output_lines.append(line)
            except Exception:
                pass

        reader = threading.Thread(target=pump, name='release-smoke-stdout', daemon=True)
        reader.start()
        deadline = time.time() + timeout
        match = None
        while time.time() < deadline:
            text = ''.join(output_lines)
            match = re.search(r'http://127\.0\.0\.1:(\d+)/\?t=([0-9a-f]{16,})', text)
            if match:
                break
            if proc.poll() is not None:
                raise ReleaseError('bundled app exited early: ' + text.strip())
            time.sleep(0.1)
        if not match:
            raise ReleaseError('bundled app did not print its local address: ' + ''.join(output_lines).strip())
        port, token = int(match.group(1)), match.group(2)

        overview = None
        for _ in range(60):
            status, _, data = _http(port, 'GET', '/api/overview', token)
            if status == 200:
                body = json.loads(data.decode('utf-8'))
                if body.get('online'):
                    overview = body
                    break
            if proc.poll() is not None:
                raise ReleaseError('bundled app stopped before becoming ready')
            time.sleep(0.2)
        if overview is None:
            raise ReleaseError('bundled app never reported online in demo mode')
        if overview.get('mode') != 'demo' or overview.get('demo') is not True:
            raise ReleaseError('unexpected overview mode: %r' % overview.get('mode'))
        checks.append({'name': 'overview', 'detail': 'online=%s mode=%s version=%s' % (
            overview.get('online'), overview.get('mode'), overview.get('version'))})

        status, _, data = _http(port, 'GET', '/api/pose', token)
        pose = json.loads(data)
        if status != 200 or not pose.get('demo') or len(pose.get('points', [])) != 17 or 'image' in pose:
            raise ReleaseError('bundled point-only pose unavailable')
        checks.append({'name': 'avatar', 'detail': '17 synthetic joints, no image'})
        status, _, data = _http(port, 'GET', '/api/frame', token)
        frame = json.loads(data)
        if status != 200 or not frame.get('demo') or not frame.get('image', '').startswith('data:image/jpeg;base64,'):
            raise ReleaseError('bundled demo preview unavailable')
        if len(frame['poses'][0]) != 34 or len(frame['roi']) != 4:
            raise ReleaseError('bundled demo overlays unavailable')
        checks.append({'name': 'live-preview', 'detail': 'synthetic JPEG, pose and region'})

        for asset in ('/devices.css', '/devices.js', '/intercom.js', '/intercom.css', '/capture.js',
                      '/story.js', '/pose_continuity.js', '/system.js', '/trends.js', '/workspace.css',
                      '/setup.js', '/report.js'):
            status, _, data = _http(port, 'GET', asset, token)
            if status != 200 or len(data) < 500:
                raise ReleaseError('missing UI asset ' + asset)
        status, _, data = _http(port, 'GET', '/api/system', token)
        if status != 200 or not json.loads(data).get('demo'):
            raise ReleaseError('bundled system settings unavailable')
        status, _, data = _http(port, 'GET', '/api/trends?days=7', token)
        if status != 200 or len(json.loads(data).get('days', [])) != 7:
            raise ReleaseError('bundled care trends unavailable')
        status, _, data = _http(port, 'GET', '/api/report', token)
        report = json.loads(data)
        if status != 200 or not report.get('demo') or 'alert_count' not in report or 'care_count' not in report:
            raise ReleaseError('bundled daily report unavailable')
        status, _, _ = _http(port, 'POST', '/api/setup', '0' * 48,
                              {'confirm': True, 'epoch': 0, 'ip': '10.0.0.8', 'expected': ''})
        if status != 403:
            raise ReleaseError('bundled setup authorization guard unavailable')
        checks.append({'name':'daily-workspace', 'detail':'synthetic report and trends; setup authorization'})
        status, _, data = _http(port, 'GET', '/api/story/status', token)
        audio = json.loads(data)
        if (status != 200 or not audio.get('demo') or not audio.get('intercom')
                or not audio.get('listen', {}).get('allowed') or audio.get('state') != 'idle'):
            raise ReleaseError('bundled demo audio unavailable or unexpectedly active')
        status, _, data = _http(port, 'GET', '/api/device', token)
        device = json.loads(data)
        if (status != 200 or device.get('mode') != 'demo' or len(device.get('roi', [])) != 4
                or 'image' in device or not device.get('recording') or device['alerts']['settings']['chime']
                or device.get('desktop', {}).get('available') is not False):
            raise ReleaseError('invalid device status or unexpected chime setting')
        status, _, _ = _http(port, 'POST', '/api/desktop', token, {'op':'hide'})
        if status != 409:
            raise ReleaseError('browser-only session unexpectedly exposed a native desktop')
        checks.append({'name':'desktop-fallback', 'detail':'no native control without a desktop window'})
        status, _, data = _http(port, 'POST', '/api/alerts', token, {'op': 'test'})
        if status != 200 or json.loads(data)['alerts']['items'][0]['kind'] != 'test':
            raise ReleaseError('bundled reminder test failed')
        checks.append({'name': 'device-alerts', 'detail': 'device UI, metadata without images, test alert'})

        status, _, data = _http(port, 'GET', '/diary.js', token)
        if status != 200 or len(data) < 500:
            raise ReleaseError('static diary.js was not served')
        checks.append({'name': 'static-ui', 'detail': 'diary.js %d bytes' % len(data)})

        status, _, data = _http(port, 'GET', '/ai.js', token)
        if status != 200 or len(data) < 500:
            raise ReleaseError('static ai.js was not served')
        status, _, data = _http(port, 'GET', '/api/ai/status', token)
        if status != 200:
            raise ReleaseError('GET /api/ai/status returned %d' % status)
        ai_state = json.loads(data.decode('utf-8'))
        ai_map = ai_state.get('map') or {}
        if (ai_state.get('active') != 'local' or ai_state.get('cloudEnabled') is not False
                or (ai_state.get('consent') or {}).get('granted') is not False
                or ai_map.get('keyConfigured') is not False
                or ai_map.get('model') != 'MiniCPM-V-4.7-35B-A3B'):
            raise ReleaseError('unexpected default AI settings in release smoke')
        checks.append({'name': 'ai-defaults', 'detail': 'active=%s cloud=%s consent=%s model=%s' % (
            ai_state.get('active'), ai_state.get('cloudEnabled'),
            (ai_state.get('consent') or {}).get('granted'), ai_map.get('model'))})

        status, _, data = _http(port, 'GET', '/api/diary', token)
        if status != 200:
            raise ReleaseError('GET /api/diary returned %d' % status)
        day = json.loads(data.decode('utf-8'))
        if not day.get('demo') or not isinstance(day.get('narrative'), list) or not day.get('activity'):
            raise ReleaseError('diary payload is incomplete')
        activity = day.get('activity') or {}
        checks.append({'name': 'diary', 'detail': 'date=%s records=%d clips=%d activity_kinds=%d body=%s' % (
            day.get('date'), len(day.get('care', {}).get('records') or []),
            len(day.get('clips') or []), len(activity.get('stats') or []), activity.get('body'))})

        status, _, data = _http(port, 'POST', '/api/ask', token, {'q': '今天动了多少次？'})
        if status != 200:
            raise ReleaseError('POST /api/ask returned %d' % status)
        answer = json.loads(data.decode('utf-8'))
        if not answer.get('answer') or answer.get('demo') is not True:
            raise ReleaseError('ask payload is incomplete')
        checks.append({'name': 'ask', 'detail': 'engine=%s answer=%s' % (
            answer.get('engine'), answer.get('answer', '')[:60])})

        today = day.get('date')
        status, headers, data = _http(
            port, 'GET', '/api/export?kind=diary&from=%s&to=%s' % (today, today), token)
        if status != 200 or not data.startswith(b'\xef\xbb\xbf'):
            raise ReleaseError('diary export is not a BOM-prefixed markdown download')
        disposition = headers.get('content-disposition', '')
        if 'attachment' not in disposition or ('babymind-diary-%s-%s.md' % (today.replace('-', ''), today.replace('-', ''))) not in disposition:
            raise ReleaseError('diary export has an unexpected attachment name: ' + disposition)
        checks.append({'name': 'diary-export', 'detail': 'bytes=%d filename=%s' % (
            len(data), disposition.split('filename=')[-1].strip('"'))})

        status, headers, data = _http(port, 'GET', '/api/overview', '0' * 48)
        if status != 403:
            raise ReleaseError('bad token was not rejected with 403 (got %d)' % status)
        checks.append({'name': 'auth', 'detail': 'bad token -> 403'})
        return {'ok': True, 'checks': checks}
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
            try:
                proc.stdout.close()
            except Exception:
                pass
        time.sleep(0.1)


def verify_package(zip_path):
    """Full release verification: structure, manifest hashes, runtime smoke test."""
    errors = check_archive(zip_path)
    if errors:
        return {'ok': False, 'errors': errors, 'checks': []}
    with tempfile.TemporaryDirectory(prefix='babymind-release-verify-') as tmp:
        with zipfile.ZipFile(zip_path) as zf:
            root_name = next(n[:-len('/manifest.json')] for n in zf.namelist()
                             if n.endswith('/manifest.json') and n.count('/') == 1)
            zf.extractall(tmp)
        pkg_dir = Path(tmp) / root_name
        errors = verify_extracted(pkg_dir)
        if errors:
            return {'ok': False, 'errors': errors[:20], 'checks': []}
        try:
            smoke = smoke_package(pkg_dir)
        except Exception as exc:
            return {'ok': False, 'errors': ['smoke test failed: %s' % exc], 'checks': []}
        return {'ok': True, 'root': root_name, 'errors': [], 'checks': smoke['checks']}


def build_release(output_dir, runtime_zip=None, verify=True, root=ROOT, webview2_package=None):
    """Build the zip, sidecar checksum and release json. Returns an info dict."""
    root = Path(root)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    version = read_version(root)
    root_name = f'{RELEASE_NAME}-{version}'
    zip_path = output_dir / f'{root_name}.zip'
    runtime = ensure_runtime_zip(output_dir, runtime_zip)
    stage = Path(tempfile.mkdtemp(prefix='.stage-', dir=str(output_dir)))
    try:
        meta = stage_tree(root, stage, runtime, webview2_package=webview2_package)
        manifest = collect_manifest(stage, meta['version'])
        write_manifest(stage, manifest)
        write_archive(stage, root_name, zip_path)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    zip_sha = sha256_file(zip_path)
    zip_size = zip_path.stat().st_size
    (output_dir / (zip_path.name + '.sha256')).write_bytes(
        ('%s  %s\n' % (zip_sha, zip_path.name)).encode('ascii'))
    info = {
        'name': RELEASE_NAME,
        'version': version,
        'root': root_name,
        'zip': str(zip_path),
        'zip_sha256': zip_sha,
        'zip_size': zip_size,
        'entries': len(manifest['files']) + 1,
        'python': meta['python'],
        'pillow': meta['pillow'],
        **{key: manifest[key] for key in ('native_window', 'webview2_sdk', 'webview2_package_sha256')
           if key in manifest},
        'built_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'verification': {'requested': bool(verify)},
    }
    if verify:
        result = verify_package(zip_path)
        result['requested'] = True
        info['verification'] = result
        if not result.get('ok'):
            (output_dir / f'{root_name}.release.json').write_text(
                json.dumps(info, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            raise ReleaseError('release verification failed: ' + '; '.join(result.get('errors') or ['unknown']))
        info.update(build_setup(root, zip_path, version, zip_sha))
    (output_dir / f'{root_name}.release.json').write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return info


def native_sdk(output):
    """Cache the exact x64 WebView2 SDK package. Extraction rechecks each DLL."""
    cache = Path(output).resolve() / '_cache'
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / WEBVIEW2_PACKAGE_URL.rsplit('/', 1)[1]
    if not target.is_file():
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            temp = Path(folder) / target.name
            with urllib.request.urlopen(WEBVIEW2_PACKAGE_URL, timeout=90) as response, temp.open('wb') as f:
                shutil.copyfileobj(response, f)
            if sha256_file(temp) != WEBVIEW2_PACKAGE_SHA256:
                raise ReleaseError('WebView2 package checksum mismatch')
            temp.replace(target)
    if sha256_file(target) != WEBVIEW2_PACKAGE_SHA256:
        raise ReleaseError('Unexpected WebView2 SDK in ' + str(cache))
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build and verify the portable BabyMind PC release')
    parser.add_argument('--native', action='store_true', help='build WebView2 host with the pinned SDK')
    parser.add_argument('--output', default=str(ROOT / 'outputs' / 'release'),
                        help='output directory (default: outputs/release)')
    parser.add_argument('--runtime-zip', default='',
                        help='use this python-3.12.7-embed-amd64.zip instead of the cache/download')
    parser.add_argument('--webview2-package', default='',
                        help='explicit Microsoft.Web.WebView2 %s .nupkg (no download); '
                             'omit to build a browser-fallback-only release' % WEBVIEW2_VERSION)
    parser.add_argument('--no-verify', action='store_true', help='skip extraction and smoke test')
    args = parser.parse_args(argv)
    try:
        info = build_release(args.output, runtime_zip=args.runtime_zip or None, verify=not args.no_verify,
                             webview2_package=args.webview2_package or (native_sdk(args.output) if args.native else None))
    except Exception as exc:
        print('[error] %s' % exc, file=sys.stderr)
        return 1
    size_mib = info['zip_size'] / (1024.0 * 1024.0)
    print('[build] %s %s (backend: bundled Python %s + Pillow %s)' % (
        info['name'], info['version'], info['python'], info['pillow']))
    print('[zip] %s (%.2f MiB, %d files)' % (info['zip'], size_mib, info['entries']))
    print('[sha256] %s' % info['zip_sha256'])
    print('[native-window] %s' % ('WebView2 SDK ' + info['webview2_sdk']
                                  if info['native_window'] else 'browser fallback only'))
    if info.get('setup'):
        print('[setup] %s (%s)' % (info['setup'], info['setup_sha256']))
    verification = info.get('verification') or {}
    if verification.get('requested'):
        if verification.get('ok'):
            print('[verify] OK: manifest hashes, bundled runtime and demo API smoke test')
            for item in verification.get('checks') or []:
                print('  - %s: %s' % (item['name'], item['detail']))
        else:
            print('[verify] FAILED: %s' % '; '.join(verification.get('errors') or []))
            return 1
    else:
        print('[verify] skipped (--no-verify)')
    print('[release-json] %s' % (Path(args.output) / (info['root'] + '.release.json')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
