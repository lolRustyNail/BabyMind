import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host_app import __main__ as entry
from host_app import desktop


class FakeProc:
    def __init__(self, quick=None, window_exc=None):
        self.quick = quick
        self.window_exc = window_exc
        self.calls = []
        self.terminated = False

    def wait(self, timeout=None):
        self.calls.append(('wait', timeout))
        if timeout is not None:
            if self.quick is None:
                raise subprocess.TimeoutExpired('browser', timeout)
            return self.quick
        if self.window_exc is not None:
            raise self.window_exc
        return 0

    def terminate(self):
        self.terminated = True
        self.calls.append(('terminate', None))


class CapturePipe:
    def __init__(self):
        self.data = b''
        self.closed = False

    def write(self, data):
        self.data += data

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeNative(FakeProc):
    def __init__(self, marker, state, exitcode=0):
        super().__init__(quick=None)
        self.stdin = CapturePipe()
        self.pid = 753
        self.state = state
        self.exitcode = exitcode
        self.exited = False
        if state:
            Path(marker).write_text(state,encoding='utf-8')

    def poll(self):
        return self.exitcode if self.exited or self.state in ('failed','closed') else None

    def wait(self, timeout=None):
        self.calls.append(('wait', timeout))
        self.exited = True
        return self.exitcode


class TestDesktopDiscovery(unittest.TestCase):
    def test_windows_candidates_order_and_override(self):
        env = {'ProgramFiles': r'C:\PF', 'LOCALAPPDATA': r'C:\Local'}
        existing = {
            r'C:\PF\Google\Chrome\Application\chrome.exe',
            r'C:\Local\Microsoft\Edge\Application\msedge.exe',
        }
        found = desktop.candidate_browsers(env=env, platform='win32', exists=lambda p: p in existing)
        self.assertEqual(found, [
            r'C:\PF\Google\Chrome\Application\chrome.exe',
            r'C:\Local\Microsoft\Edge\Application\msedge.exe',
        ])
        self.assertEqual(desktop.find_browser(env=env, platform='win32', exists=lambda p: p in existing),
                         r'C:\PF\Google\Chrome\Application\chrome.exe')

        override = {'BABYMIND_BROWSER': '"D:/Apps/Chromium/chrome.exe"'}
        self.assertEqual(desktop.candidate_browsers(env=override, platform='win32',
                                                    exists=lambda p: p == 'D:/Apps/Chromium/chrome.exe'),
                         ['D:/Apps/Chromium/chrome.exe'])
        self.assertEqual(desktop.candidate_browsers(env={'BABYMIND_BROWSER': 'D:/missing.exe'},
                                                    platform='win32', exists=lambda p: False), [])

    def test_mac_and_linux_candidates(self):
        mac_path = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
        found = desktop.candidate_browsers(env={'HOME': '/Users/baby'}, platform='darwin',
                                           exists=lambda p: p == mac_path)
        self.assertEqual(found, [mac_path])

        which = lambda name: '/usr/bin/chromium' if name == 'chromium' else None
        self.assertEqual(desktop.candidate_browsers(env={}, platform='linux', which=which), ['/usr/bin/chromium'])
        self.assertIsNone(desktop.find_browser(env={}, platform='linux', which=lambda name: None))

    def test_profile_dir_per_platform(self):
        self.assertEqual(desktop.profile_dir(env={'LOCALAPPDATA': r'C:\Local'}, platform='win32'),
                         Path(r'C:\Local\BabyMind\desktop-window'))
        self.assertEqual(desktop.profile_dir(env={'HOME': '/Users/baby'}, platform='darwin'),
                         Path('/Users/baby/Library/Application Support/BabyMind/desktop-window'))
        self.assertEqual(desktop.profile_dir(env={'HOME': '/home/baby', 'XDG_CONFIG_HOME': '/cfg'}, platform='linux'),
                         Path('/cfg/BabyMind/desktop-window'))
        self.assertEqual(desktop.profile_dir(env={'HOME': '/home/baby'}, platform='linux'),
                         Path('/home/baby/.config/BabyMind/desktop-window'))

    def test_native_host_only_packaged_windows_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            module=root/'app'/'host_app'/'desktop.py'
            exe=root/'native-window'/'BabyMindWindow.exe'
            exe.parent.mkdir()
            self.assertIsNone(desktop.native_host_path(platform='win32',module_file=module))
            exe.touch()
            self.assertEqual(desktop.native_host_path(platform='win32',module_file=module),exe)
            self.assertIsNone(desktop.native_host_path(platform='linux',module_file=module))
            self.assertIsNone(desktop.native_host_path(platform='win32',module_file=root/'host_app'/'desktop.py'))

    def test_browser_args(self):
        args = desktop.browser_args('http://127.0.0.1:8765/?t=abc', Path('/tmp/profile'), (1320, 860))
        self.assertEqual(args[0], '--app=http://127.0.0.1:8765/?t=abc')
        self.assertTrue(any(a.startswith('--user-data-dir=') and a.endswith('profile') for a in args), args)
        self.assertIn('--window-size=1320,860', args)
        self.assertIn('--no-first-run', args)
        self.assertIn('--no-default-browser-check', args)


class FakeWebview:
    def __init__(self, fail=False):
        self.fail = fail
        self.window = None
        self.started = False

    def create_window(self, title, url, **kwargs):
        self.window = (title, url, kwargs)

    def start(self):
        self.started = True
        if self.fail:
            raise RuntimeError('no GUI backend')


class TestOpenWindow(unittest.TestCase):
    def test_native_ready_owns_lifecycle_and_token_stdin_only(self):
        launched=[]
        url='http://127.0.0.1:9/?t=synthetic-secret'
        def launch(argv, **kwargs):
            proc=FakeNative(argv[argv.index('--ready')+1],'ready',exitcode=9)
            launched.append((argv,kwargs,proc))
            return proc
        webview=FakeWebview()
        with tempfile.TemporaryDirectory() as tmp:
            result=desktop.open_window(url,native_host=Path(tmp)/'BabyMindWindow.exe',
                                       native_popen=launch,profile=Path(tmp)/'isolated',webview=webview,env={})
        self.assertEqual(result,'window-closed') # already opened; do not spawn another browser on crash
        self.assertFalse(webview.started)
        argv,kwargs,proc=launched[0]
        self.assertFalse(any('synthetic-secret' in arg for arg in argv))
        self.assertEqual(proc.stdin.data,(url+'\n').encode('utf8'))
        self.assertTrue(proc.stdin.closed)
        self.assertEqual(kwargs['stdin'],subprocess.PIPE)
        self.assertEqual(proc.calls,[('wait',None)])

    def test_native_start_failure_and_explicit_compatibility_fallback(self):
        started=[]
        def launch(argv, **kwargs):
            proc=FakeNative(argv[argv.index('--ready')+1],'failed',exitcode=2)
            started.append(proc)
            return proc
        with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
            webview=FakeWebview()
            result=desktop.open_window('http://127.0.0.1:9/?t=x',native_host=Path(tmp)/'host.exe',
                                      native_popen=launch,profile=Path(tmp)/'isolated',webview=webview,env={})
            self.assertEqual(result,'window-closed')
            self.assertTrue(webview.started)
            self.assertEqual(len(started),1)
            webview=FakeWebview()
            result=desktop.open_window('http://127.0.0.1:9/?t=x',native_host=Path(tmp)/'host.exe',
                                      native_popen=launch,profile=Path(tmp)/'isolated',webview=webview,
                                      env={'BABYMIND_WINDOW_MODE':'browser'})
            self.assertTrue(webview.started)
            self.assertEqual(len(started),1)

    def test_native_early_close_does_not_open_fallback(self):
        def launch(argv, **kwargs):
            return FakeNative(argv[argv.index('--ready')+1],'closed')
        with tempfile.TemporaryDirectory() as tmp:
            webview=FakeWebview()
            result=desktop.open_window('http://127.0.0.1:9/?t=x',native_host=Path(tmp)/'host.exe',
                                       native_popen=launch,profile=Path(tmp)/'isolated',webview=webview,env={})
        self.assertEqual(result,'window-closed')
        self.assertFalse(webview.started)

    def test_native_start_timeout_terminates_only_launched_process(self):
        started=[]
        def launch(argv, **kwargs):
            proc=FakeNative(argv[argv.index('--ready')+1],'')
            started.append(proc)
            return proc
        with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()), \
                patch.object(desktop.time,'monotonic',side_effect=[0,30]):
            result=desktop.open_window('http://127.0.0.1:9/?t=x',native_host=Path(tmp)/'host.exe',
                                      native_popen=launch,profile=Path(tmp)/'isolated',webview=FakeWebview(),env={})
        self.assertEqual(result,'window-closed')
        self.assertTrue(started[0].terminated)

    def test_pywebview_preferred(self):
        webview = FakeWebview()
        proc_called = []
        result = desktop.open_window('http://127.0.0.1:9/?t=x', webview=webview,
                                     popen=lambda *a, **k: proc_called.append(a))
        self.assertEqual(result, 'window-closed')
        self.assertTrue(webview.started)
        title, url, kwargs = webview.window
        self.assertEqual(title, desktop.APP_TITLE)
        self.assertEqual(url, 'http://127.0.0.1:9/?t=x')
        self.assertEqual((kwargs['width'], kwargs['height']), desktop.WINDOW_SIZE)
        self.assertEqual(kwargs['min_size'], desktop.MIN_SIZE)
        self.assertEqual(proc_called, [])

    def test_pywebview_failure_falls_back_to_browser_window(self):
        webview = FakeWebview(fail=True)
        proc = FakeProc(quick=None)
        launched = []

        def popen(argv, **kwargs):
            launched.append((argv, kwargs))
            return proc

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            result = desktop.open_window('http://127.0.0.1:9/?t=x', webview=webview, popen=popen,
                                         profile=Path(tmp) / 'prof',
                                         env={'BABYMIND_BROWSER': r'C:\Chrome\chrome.exe'},
                                         platform='win32', exists=lambda p: p == r'C:\Chrome\chrome.exe')
            self.assertTrue((Path(tmp) / 'prof').is_dir())
        self.assertEqual(result, 'window-closed')
        self.assertIn('pywebview', out.getvalue())
        self.assertEqual(len(launched), 1)
        self.assertEqual(launched[0][0][0], r'C:\Chrome\chrome.exe')

    def test_browser_window_waits_until_closed(self):
        proc = FakeProc(quick=None)
        launched = []

        def popen(argv, **kwargs):
            launched.append((argv, kwargs))
            return proc

        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'nested' / 'profile'
            result = desktop.open_window('http://127.0.0.1:9/?t=x', webview=False, popen=popen,
                                         profile=profile, env={'BABYMIND_BROWSER': 'C:/Chrome/chrome.exe'},
                                         exists=lambda p: p == 'C:/Chrome/chrome.exe')
            self.assertTrue(profile.is_dir())
        self.assertEqual(result, 'window-closed')
        argv, kwargs = launched[0]
        self.assertEqual(argv[0], 'C:/Chrome/chrome.exe')
        self.assertIn('--app=http://127.0.0.1:9/?t=x', argv)
        self.assertIn(f'--user-data-dir={profile}', argv)
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertEqual(kwargs['stdout'], subprocess.DEVNULL)
        self.assertEqual(proc.calls, [('wait', desktop.QUICK_EXIT_SECONDS), ('wait', None)])

    def test_browser_quick_exit_falls_back(self):
        for code, message in ((0, None), (3, '退出码 3')):
            proc = FakeProc(quick=code)
            with contextlib.redirect_stdout(io.StringIO()) as out, tempfile.TemporaryDirectory() as tmp:
                result = desktop.open_window('http://127.0.0.1:9/?t=x', webview=False,
                                             popen=lambda *a, **k: proc, profile=Path(tmp) / 'p',
                                             env={'BABYMIND_BROWSER': 'C:/Chrome/chrome.exe'},
                                             exists=lambda p: p == 'C:/Chrome/chrome.exe')
            self.assertEqual(result, 'fallback')
            if message is None:
                self.assertEqual(out.getvalue(), '')
            else:
                self.assertIn(message, out.getvalue())

    def test_no_browser_or_launch_failure_falls_back(self):
        called = []
        result = desktop.open_window('http://127.0.0.1:9/?t=x', webview=False,
                                     popen=lambda *a, **k: called.append(a), env={}, platform='linux',
                                     which=lambda name: None)
        self.assertEqual(result, 'fallback')
        self.assertEqual(called, [])

        def bad_popen(*a, **k):
            raise OSError('cannot execute')

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            result = desktop.open_window('http://127.0.0.1:9/?t=x', webview=False, popen=bad_popen,
                                         profile=Path(tmp) / 'p', env={'BABYMIND_BROWSER': 'C:/Chrome/chrome.exe'},
                                         exists=lambda p: p == 'C:/Chrome/chrome.exe')
        self.assertEqual(result, 'fallback')
        self.assertIn('无法启动浏览器独立窗口', out.getvalue())

    def test_keyboard_interrupt_stops_browser_process(self):
        proc = FakeProc(quick=None, window_exc=KeyboardInterrupt())
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KeyboardInterrupt):
                desktop.open_window('http://127.0.0.1:9/?t=x', webview=False,
                                    popen=lambda *a, **k: proc, profile=Path(tmp) / 'p',
                                    env={'BABYMIND_BROWSER': 'C:/Chrome/chrome.exe'},
                                    exists=lambda p: p == 'C:/Chrome/chrome.exe')
        self.assertTrue(proc.terminated)

    def test_pywebview_import_failure_is_none(self):
        with patch.dict('sys.modules', {'webview': None}):
            self.assertIsNone(desktop._load_webview())


class FakeService:
    instances = []

    def __init__(self, device=None, demo=False, ai=None):
        self.ai = ai
        self.device = device
        self.demo = demo
        self.started = False
        self.stopped = False
        FakeService.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class FakeServer:
    instances = []

    def __init__(self, service, port=0):
        self.service = service
        self.port = port or 8765
        self.token = 'a' * 48
        self.url = f'http://127.0.0.1:{self.port}/?t={self.token}'
        self.started = False
        self.closed = False
        FakeServer.instances.append(self)

    def start(self):
        self.started = True
        return self

    def close(self):
        self.closed = True
        self.service.stop()


class TestEntrypoint(unittest.TestCase):
    def setUp(self):
        FakeService.instances = []
        FakeServer.instances = []

    def run_main(self, argv, window_result='fallback', sleep_exc=KeyboardInterrupt):
        out = io.StringIO()
        with patch.object(entry, 'DemoDevice', object), \
             patch.object(entry, 'Service', FakeService), \
             patch.object(entry, 'HostServer', FakeServer), \
             patch.object(entry.desktop, 'open_window', return_value=window_result) as open_window, \
             patch.object(entry.webbrowser, 'open') as browser_open, \
             patch.object(entry.time, 'sleep', side_effect=sleep_exc) as sleep, \
             contextlib.redirect_stdout(out):
            try:
                code = entry.main(argv)
            except KeyboardInterrupt:
                code = None
        return code, out.getvalue(), open_window, browser_open, sleep

    def test_parser(self):
        args = entry.build_parser().parse_args(['--demo', '--window', '--no-open', '--port', '8123'])
        self.assertTrue(args.demo and args.window and args.no_open)
        self.assertEqual(args.port, 8123)

    def test_version_flag(self):
        self.assertEqual(entry.__version__, '0.12.3')
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            entry.build_parser().parse_args(['--version'])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn('host_app 0.12.3', out.getvalue())

    def test_invalid_port(self):
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(entry.main(['--port', '70000']), 2)
        self.assertIn('端口', out.getvalue())

    def test_window_closed_exits_and_cleans_up(self):
        code, out, open_window, browser_open, sleep = self.run_main(['--demo', '--window'], window_result='window-closed')
        self.assertEqual(code, 0)
        open_window.assert_called_once()
        self.assertEqual(open_window.call_args.kwargs['title'], desktop.APP_TITLE)
        self.assertEqual(open_window.call_args.args[0], 'http://127.0.0.1:8765/?t=' + 'a' * 48)
        browser_open.assert_not_called()
        sleep.assert_not_called()
        self.assertTrue(FakeServer.instances[0].started)
        self.assertTrue(FakeServer.instances[0].closed)
        self.assertTrue(FakeService.instances[0].stopped)
        self.assertIn('演示模式', out)
        self.assertIn('电脑端地址', out)

    def test_window_fallback_opens_default_browser_and_keeps_serving(self):
        code, out, open_window, browser_open, sleep = self.run_main(['--window'], window_result='fallback')
        self.assertEqual(code, 0)
        open_window.assert_called_once()
        browser_open.assert_called_once_with('http://127.0.0.1:8765/?t=' + 'a' * 48)
        sleep.assert_called_once_with(3600)
        self.assertIn('已改用默认浏览器打开', out)
        self.assertIn('已停止电脑端', out)
        self.assertTrue(FakeServer.instances[0].closed)

    def test_window_fallback_no_open_prints_manual_hint(self):
        code, out, _, browser_open, _ = self.run_main(['--window', '--no-open'], window_result='fallback')
        self.assertEqual(code, 0)
        browser_open.assert_not_called()
        self.assertIn('请在浏览器中打开上面的地址', out)

    def test_default_mode_opens_browser_tab(self):
        code, out, open_window, browser_open, sleep = self.run_main([])
        self.assertEqual(code, 0)
        open_window.assert_not_called()
        browser_open.assert_called_once()
        self.assertTrue(FakeServer.instances[0].closed)

    def test_no_open_skips_browser(self):
        code, out, _, browser_open, sleep = self.run_main(['--no-open'])
        self.assertEqual(code, 0)
        browser_open.assert_not_called()
        sleep.assert_called_once_with(3600)


if __name__ == '__main__':
    unittest.main()
