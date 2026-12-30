"""Standalone desktop window launcher for the local PC companion.

Order of preference:
1. Bundled Windows WebView2/DWM native window, if initialized successfully.
2. pywebview (when installed): a native window owned by this process.
3. A Chromium-based browser in app mode (Chrome / Edge / Chromium) with a
   dedicated profile, avoiding the user's normal browser session.
4. Default browser: the caller opens the URL and keeps serving until Ctrl+C.

The browser app-mode profile only holds the page's own UI preference (theme)
and a session token that ends with the window; no business data is stored here.
"""
import os
import posixpath
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .companion import attach

APP_TITLE = 'BabyMind · 松果看护'
WINDOW_SIZE = (1320, 860)
MIN_SIZE = (980, 660)
QUICK_EXIT_SECONDS = 2.5
NATIVE_READY_SECONDS = 20

_WIN_RELATIVE = (
    r'Google\Chrome\Application\chrome.exe',
    r'Microsoft\Edge\Application\msedge.exe',
    r'Chromium\Application\chrome.exe',
)
_MAC_APPS = (
    'Google Chrome.app/Contents/MacOS/Google Chrome',
    'Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    'Chromium.app/Contents/MacOS/Chromium',
)
_NIX_COMMANDS = ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser',
                 'microsoft-edge', 'microsoft-edge-stable')


def _env(env, key):
    """Windows environment keys are case-insensitive; fake envs in tests are not."""
    value = env.get(key)
    if value:
        return value
    for name, other in env.items():
        if name.lower() == key.lower() and other:
            return other
    return ''


def candidate_browsers(env=None, platform=None, exists=None, which=None):
    """Return Chromium-based browser executables that exist, in preference order."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    exists = os.path.exists if exists is None else exists
    override = (_env(env, 'BABYMIND_BROWSER') or '').strip().strip('"')
    if override:
        return [override] if exists(override) else []
    found = []
    if platform.startswith('win'):
        roots = [_env(env, 'PROGRAMFILES'), _env(env, 'PROGRAMFILES(X86)'), _env(env, 'LOCALAPPDATA')]
        for rel in _WIN_RELATIVE:
            for root in roots:
                if not root:
                    continue
                path = os.path.join(root, rel)
                if path not in found and exists(path):
                    found.append(path)
    elif platform == 'darwin':
        homes = ['/Applications',
                 posixpath.join((_env(env, 'HOME') or str(Path.home())).replace('\\', '/'), 'Applications')]
        for rel in _MAC_APPS:
            for home in homes:
                path = posixpath.join(home, rel)
                if path not in found and exists(path):
                    found.append(path)
    else:
        probe = which or (lambda name: None)
        for name in _NIX_COMMANDS:
            path = probe(name)
            if path and path not in found:
                found.append(path)
    return found


def find_browser(env=None, platform=None, exists=None, which=None):
    candidates = candidate_browsers(env=env, platform=platform, exists=exists, which=which)
    return candidates[0] if candidates else None


def profile_dir(env=None, platform=None):
    """Dedicated profile folder so app mode never attaches to the user's browser session."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    home = _env(env, 'HOME') or env.get('USERPROFILE') or str(Path.home())
    if platform.startswith('win'):
        base = _env(env, 'LOCALAPPDATA') or _env(env, 'APPDATA') or home
        return Path(base) / 'BabyMind' / 'desktop-window'
    if platform == 'darwin':
        return Path(home) / 'Library' / 'Application Support' / 'BabyMind' / 'desktop-window'
    base = _env(env, 'XDG_CONFIG_HOME') or os.path.join(home, '.config')
    return Path(base) / 'BabyMind' / 'desktop-window'


def browser_args(url, profile, size=WINDOW_SIZE):
    """Chromium app-mode arguments: no tabs, fixed window, dedicated profile."""
    return [
        f'--app={url}',
        f'--user-data-dir={profile}',
        f'--window-size={int(size[0])},{int(size[1])}',
        '--no-first-run',
        '--no-default-browser-check',
        '--disable-sync',
        '--disable-background-networking',
        '--disable-features=TranslateUI',
    ]


def native_host_path(platform=None, module_file=None):
    """Only discover our packaged host; never search PATH or installed apps."""
    platform = sys.platform if platform is None else platform
    if not platform.startswith('win'):
        return None
    app = Path(module_file or __file__).resolve().parent.parent
    if app.name != 'app':
        return None
    exe = app.parent / 'native-window' / 'BabyMindWindow.exe'
    return exe if exe.is_file() else None


def native_profile_dir(env=None, platform=None):
    return profile_dir(env=env, platform=platform).with_name('desktop-window-native')


def _load_webview():
    try:
        import webview  # type: ignore
    except Exception:
        return None
    return webview


def _stop_process(proc):
    try:
        proc.terminate()
    except Exception:
        pass


def _run_native(exe, url, size, env, platform, profile, service, popen=None):
    """Wait for a private readiness marker, then use the existing tray lifecycle.

    Never pass the local server token on the native process command line. Only an
    initialization failure falls back automatically; a successfully opened window
    closing or crashing ends this service session instead of opening another one.
    """
    launch = popen or subprocess.Popen
    proc = None
    ready = False
    try:
        prof = Path(profile) if profile is not None else native_profile_dir(env, platform)
        prof.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='babymind-window-') as work:
            marker = Path(work) / 'ready'
            proc = launch([str(exe), '--profile', str(prof), '--ready', str(marker),
                           '--width', str(int(size[0])), '--height', str(int(size[1]))],
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                proc.stdin.write((url + '\n').encode('utf-8'))
                proc.stdin.flush()
            finally:
                proc.stdin.close()
            deadline = time.monotonic() + NATIVE_READY_SECONDS
            while time.monotonic() < deadline:
                try:
                    state = marker.read_text(encoding='utf-8').strip()
                except (OSError, UnicodeError):
                    state = ''
                if state == 'closed':
                    proc.wait(timeout=3)
                    return 'window-closed'
                if state == 'ready':
                    ready = True
                    break
                if state == 'failed' or proc.poll() is not None:
                    break
                time.sleep(0.05)
            if not ready:
                return 'fallback'
            with attach(service, proc.pid):
                proc.wait()
            return 'window-closed'
    except KeyboardInterrupt:
        if proc is not None:
            _stop_process(proc)
        raise
    except (OSError, subprocess.SubprocessError, ValueError):
        return 'window-closed' if ready else 'fallback'
    finally:
        if proc is not None and not ready and proc.poll() is None:
            _stop_process(proc)
            try:
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass


def _run_webview(webview, url, title, size, service):
    webview.create_window(title, url, width=int(size[0]), height=int(size[1]), min_size=MIN_SIZE)
    with attach(service, os.getpid()):
        webview.start()
    return 'window-closed'


def open_window(url, title=APP_TITLE, size=WINDOW_SIZE, env=None, platform=None, exists=None, which=None,
                profile=None, webview=None, popen=None, service=None, native_host=None,
                native_popen=None):
    """Open a standalone window for `url`.

    Returns 'window-closed' when the window/pywebview session ended and the app
    should exit, or 'fallback' when the caller should open the default browser
    (or keep serving manually under --no-open).
    """
    native = native_host_path(platform) if native_host is None else native_host
    # An explicit existing browser override is honored (including diagnostic
    # fallback); no user browser preferences are changed.
    settings = os.environ if env is None else env
    prefer_browser = (_env(settings, 'BABYMIND_WINDOW_MODE') or '').strip().lower() == 'browser'
    if native and not prefer_browser and not (_env(settings, 'BABYMIND_BROWSER') or '').strip():
        result = _run_native(native, url, size, env, platform, profile, service, native_popen)
        if result == 'window-closed':
            return result
        print('原生窗口未能初始化，改用兼容窗口。', flush=True)
    if webview is None:
        webview = _load_webview()
    elif webview is False:
        webview = None
    if webview is not None:
        try:
            return _run_webview(webview, url, title, size, service)
        except Exception as exc:  # missing GUI backend, creation failure, ...
            print(f'独立窗口（pywebview）启动失败：{exc}，改用浏览器窗口。', flush=True)
    browser = find_browser(env=env, platform=platform, exists=exists, which=which)
    if not browser:
        return 'fallback'
    prof = Path(profile) if profile is not None else profile_dir(env=env, platform=platform)
    try:
        prof.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    launch = popen or subprocess.Popen
    try:
        proc = launch([browser, *browser_args(url, prof, size)],
                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:
        print(f'无法启动浏览器独立窗口（{browser}）：{exc}', flush=True)
        return 'fallback'
    with attach(service, getattr(proc, 'pid', None)) as tray:
        try:
            code = proc.wait(timeout=QUICK_EXIT_SECONDS)
            if code == 0 and tray and tray.seen_main:
                return 'window-closed'
        except subprocess.TimeoutExpired:
            try:
                proc.wait()
            except KeyboardInterrupt:
                _stop_process(proc)
                raise
            return 'window-closed'
        except KeyboardInterrupt:
            _stop_process(proc)
            raise
    # Returned right away: the launcher handed off to another instance or failed.
    if code not in (0, None):
        print(f'浏览器独立窗口启动失败（退出码 {code}）。', flush=True)
    return 'fallback'
