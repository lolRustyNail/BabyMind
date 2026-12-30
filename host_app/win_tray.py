"""Win32 tray and draggable, non-activating status card. Owned by one message thread."""
import ctypes as c
import io
import threading
from ctypes import wintypes as w

from PIL import ImageWin

from .companion import WIDTH, HEIGHT, COMMANDS, card_image, new_notification, summary, tray_art

user = c.WinDLL('user32', use_last_error=True)
shell = c.WinDLL('shell32', use_last_error=True)
gdi = c.WinDLL('gdi32', use_last_error=True)
kernel = c.WinDLL('kernel32', use_last_error=True)
PTR = c.c_void_p
INT = c.c_int
UINT = w.UINT
HWND = w.HWND
LP, WP = w.LPARAM, w.WPARAM
WNDPROC = c.WINFUNCTYPE(LP, HWND, UINT, WP, LP)
ENUMPROC = c.WINFUNCTYPE(w.BOOL, HWND, LP)
WM_CLOSE, WM_TIMER, WM_PAINT = 0x10, 0x113, 0xF
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONUP = 0x201, 0x202, 0x205
TRAY, ACTION, STOP = 0x8001, 0x8002, 0x8003
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 1, 2, 4, 16
SW_HIDE, SW_SHOWNOACTIVATE, SW_RESTORE = 0, 4, 9


class WindowClass(c.Structure):
    _fields_ = [('style', UINT), ('proc', WNDPROC), ('extra', INT), ('winExtra', INT),
                ('instance', PTR), ('icon', PTR), ('cursor', PTR), ('background', PTR),
                ('menu', w.LPCWSTR), ('name', w.LPCWSTR)]


class IconData(c.Structure):
    _fields_ = [('size', w.DWORD), ('hwnd', HWND), ('uid', UINT), ('flags', UINT),
                ('callback', UINT), ('icon', PTR), ('tip', c.c_wchar*128),
                ('state', w.DWORD), ('mask', w.DWORD), ('info', c.c_wchar*256),
                ('timeout', UINT), ('title', c.c_wchar*64), ('infoFlags', w.DWORD),
                ('guid', c.c_byte*16), ('balloon', PTR)]


class Paint(c.Structure):
    _fields_ = [('dc', w.HDC), ('erase', w.BOOL), ('rect', w.RECT), ('restore', w.BOOL),
                ('update', w.BOOL), ('reserved', c.c_byte*32)]


def bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype = result
    fn.argtypes = args
    return fn


module = bind(kernel, 'GetModuleHandleW', PTR, w.LPCWSTR)
notify_icon = bind(shell, 'Shell_NotifyIconW', w.BOOL, w.DWORD, c.POINTER(IconData))
round_rect = bind(gdi, 'CreateRoundRectRgn', PTR, INT, INT, INT, INT, INT, INT)
delete_obj = bind(gdi, 'DeleteObject', w.BOOL, PTR)
for name, result, *args in (
    ('RegisterClassW', w.ATOM, c.POINTER(WindowClass)),
    ('UnregisterClassW', w.BOOL, w.LPCWSTR, PTR),
    ('LoadCursorW', PTR, PTR, PTR), ('DestroyIcon', w.BOOL, PTR),
    ('CreateIconFromResourceEx', PTR, PTR, w.DWORD, w.BOOL, w.DWORD, INT, INT, UINT),
    ('CreateWindowExW', HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
     INT, INT, INT, INT, HWND, PTR, PTR, PTR),
    ('DestroyWindow', w.BOOL, HWND), ('DefWindowProcW', LP, HWND, UINT, WP, LP),
    ('SystemParametersInfoW', w.BOOL, UINT, UINT, PTR, UINT),
    ('SetWindowRgn', INT, HWND, PTR, w.BOOL),
    ('BeginPaint', w.HDC, HWND, c.POINTER(Paint)), ('EndPaint', w.BOOL, HWND, c.POINTER(Paint)),
    ('InvalidateRect', w.BOOL, HWND, PTR, w.BOOL),
    ('GetMessageW', INT, c.POINTER(w.MSG), HWND, UINT, UINT),
    ('TranslateMessage', w.BOOL, c.POINTER(w.MSG)), ('DispatchMessageW', LP, c.POINTER(w.MSG)),
    ('RegisterWindowMessageW', UINT, w.LPCWSTR),
    ('PostMessageW', w.BOOL, HWND, UINT, WP, LP), ('PostQuitMessage', None, INT),
    ('SendMessageW', LP, HWND, UINT, WP, LP),
    ('SendMessageTimeoutW', LP, HWND, UINT, WP, LP, UINT, UINT, c.POINTER(WP)),
    ('SetTimer', WP, HWND, WP, UINT, PTR), ('KillTimer', w.BOOL, HWND, WP),
    ('GetCursorPos', w.BOOL, c.POINTER(w.POINT)), ('ReleaseCapture', w.BOOL),
    ('ShowWindow', w.BOOL, HWND, INT), ('ShowWindowAsync', w.BOOL, HWND, INT),
    ('IsWindowVisible', w.BOOL, HWND), ('SetForegroundWindow', w.BOOL, HWND),
    ('GetWindowThreadProcessId', w.DWORD, HWND, c.POINTER(w.DWORD)),
    ('EnumWindows', w.BOOL, ENUMPROC, LP), ('GetWindowTextW', INT, HWND, w.LPWSTR, INT),
    ('CreatePopupMenu', PTR), ('DestroyMenu', w.BOOL, PTR),
    ('AppendMenuW', w.BOOL, PTR, UINT, WP, w.LPCWSTR),
    ('TrackPopupMenu', UINT, PTR, UINT, INT, INT, INT, HWND, PTR),
):
    bind(user, name, result, *args)


def _pid(hwnd):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
    return pid.value


def find_main(pid, exclude):
    """Never select a window by title alone or touch the user's own Chrome profile."""
    found = []
    @ENUMPROC
    def visit(hwnd, unused):
        if hwnd != exclude and _pid(hwnd) == pid and user.IsWindowVisible(hwnd):
            buf = c.create_unicode_buffer(512)
            user.GetWindowTextW(hwnd, buf, len(buf))
            if 'BabyMind' in buf.value:
                found.append(hwnd)
                return False
        return True
    user.EnumWindows(visit, 0)
    return found[0] if found else None


def _icon(color):
    stream = io.BytesIO()
    tray_art(color).save(stream, 'PNG')
    blob = stream.getvalue()
    icon = user.CreateIconFromResourceEx(blob, len(blob), True, 0x30000, 32, 32, 0)
    if not icon:
        raise c.WinError(c.get_last_error())
    return icon


class WindowsTray:
    def __init__(self, service, pid):
        self.service, self.pid = service, pid
        self.hwnd = self.main = None
        self.seen_main = False
        self.registered = self.parked = self.floating = self.notify = False
        self._thread = threading.Thread(target=self._run, name='babymind-desktop', daemon=True)
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._icons = {}
        self._last = self._dib = self._notified = None
        self._restart = user.RegisterWindowMessageW('TaskbarCreated')

    def start(self):
        self._thread.start()
        self._ready.wait(2)

    def stop(self):
        self._stop.set()
        if self.hwnd:
            user.PostMessageW(self.hwnd, STOP, 0, 0)
        self._thread.join(timeout=3)

    def status(self):
        return dict(available=bool(self.registered and self.main), floating=self.floating,
                    parked=self.parked, notify=self.notify)

    def command(self, code, value):
        # Give the UI thread exclusive ownership of handles and state changes.
        result = WP()
        if (not self.registered or not self.hwnd or
                not user.SendMessageTimeoutW(self.hwnd, ACTION, code, int(value), 3, 1800, c.byref(result))
                or not result.value):
            raise ValueError('桌面暂时无法响应，请确认主窗口和系统托盘可用。')

    def _window(self, show):
        if not self.main or _pid(self.main) != self.pid:
            return False
        if not show and not self.registered:
            return False
        if not user.ShowWindowAsync(self.main, SW_RESTORE if show else SW_HIDE):
            return False
        self.parked = not show
        if show:
            user.SetForegroundWindow(self.main)
        return True

    def _action(self, code, enabled):
        if code in (COMMANDS['hide'], COMMANDS['restore']):
            return self._window(code == COMMANDS['restore'])
        if code == COMMANDS['floating']:
            self.floating = enabled
            self._last = None
            self._tick()
            user.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if enabled else SW_HIDE)
        elif code == COMMANDS['notify']:
            self._notified = self.service.device_status()['alerts']['sequence']
            self.notify = enabled
        else:
            return False
        return True

    def _icon_data(self, flags):
        return IconData(size=c.sizeof(IconData), hwnd=self.hwnd, uid=1, flags=flags, callback=TRAY)

    def _balloon(self, message):
        data = self._icon_data(NIF_INFO)
        data.title = 'BabyMind · 松果看护'
        data.info = message
        data.infoFlags = 0x11  # NIIF_INFO | NIIF_NOSOUND, sound is opt-in on the host.
        notify_icon(NIM_MODIFY, c.byref(data))

    def _tick(self):
        if self.main and _pid(self.main) != self.pid:
            self.main = None
            self.parked = False
        if not self.main:
            self.main = find_main(self.pid, self.hwnd)
            if self.main:
                self.seen_main = True
        status = self.service.device_status()
        details = summary(status)
        if self._last != details or not self.registered:
            title, fps, info, tone, pending = details
            data = self._icon_data(NIF_MESSAGE | NIF_ICON | NIF_TIP)
            data.icon = self._icons['pending' if pending else tone]
            data.tip = 'BabyMind · ' + '  '.join(filter(None, (title, fps))) + '\n' + info
            self.registered = bool(notify_icon(NIM_MODIFY if self.registered else NIM_ADD, c.byref(data)))
            if not self.registered and self.parked:
                self._window(True)
            if self.floating:
                self._dib = ImageWin.Dib(card_image(details))
                user.InvalidateRect(self.hwnd, None, False)
            self._last = details
        if self.notify and self.registered:
            message = new_notification(status, self._notified)
            if message:
                self._balloon(message)
        self._notified = status['alerts']['sequence']

    def _menu(self):
        menu = user.CreatePopupMenu()
        if not menu:
            return
        try:
            quiet = self.service.device_status()['alerts']['quiet']
            items = [(1, '打开松果看护'), (2, '隐藏悬浮窗' if self.floating else '显示悬浮窗'),
                     (3, '恢复提醒' if quiet else '静音 15 分钟'), (0, None), (4, '退出松果看护')]
            for code, title in items:
                user.AppendMenuW(menu, 0 if code else 0x800, code, title)
            point = w.POINT()
            user.GetCursorPos(c.byref(point))
            user.SetForegroundWindow(self.hwnd)
            code = user.TrackPopupMenu(menu, 0x102, point.x, point.y, 0, self.hwnd, None)
            user.PostMessageW(self.hwnd, 0, 0, 0)
            if code == 1:
                self._window(True)
            elif code == 2:
                self._action(COMMANDS['floating'], not self.floating)
            elif code == 3:
                self.service.alert_action({'op':'resume' if quiet else 'quiet'})
                self._tick()
            elif code == 4 and self.main and _pid(self.main) == self.pid:
                self._window(True)
                user.PostMessageW(self.main, WM_CLOSE, 0, 0)
        finally:
            user.DestroyMenu(menu)

    def _dispatch(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_TIMER:
                if self._stop.is_set():
                    user.PostQuitMessage(0)
                else:
                    self._tick()
            elif msg == TRAY:
                if lp in (WM_LBUTTONUP, 0x405):  # tray click or balloon click
                    self._window(True)
                elif lp == WM_RBUTTONUP:
                    self._menu()
            elif msg == ACTION:
                return int(self._action(wp, bool(lp)))
            elif msg == STOP:
                user.PostQuitMessage(0)
            elif msg == WM_CLOSE:
                self._action(COMMANDS['floating'], False)
            elif msg == self._restart and self.hwnd and msg:
                self.registered = False
                self._tick()
            elif msg == WM_PAINT:
                paint = Paint()
                dc = user.BeginPaint(hwnd, c.byref(paint))
                try:
                    if dc and self._dib:
                        self._dib.draw(dc, (0,0,WIDTH,HEIGHT))
                finally:
                    user.EndPaint(hwnd, c.byref(paint))
            elif msg == WM_LBUTTONDOWN:
                x = lp & 0xffff
                if x >= 269:
                    self._action(COMMANDS['floating'], False)
                elif x >= 225 or x < 64:
                    self._window(True)
                else:
                    point = w.POINT()
                    user.GetCursorPos(c.byref(point))
                    user.ReleaseCapture()
                    pos = ((point.y & 0xffff) << 16) | (point.x & 0xffff)
                    user.SendMessageW(hwnd, 0xA1, 2, pos)  # WM_NCLBUTTONDOWN, HTCAPTION
            elif msg == WM_RBUTTONUP:
                self._menu()
            else:
                return user.DefWindowProcW(hwnd, msg, wp, lp)
        except Exception as exc:
            print('桌面功能暂时不可用。', type(exc).__name__, flush=True)
            user.PostQuitMessage(1)
        return 0

    def _run(self):
        instance = module(None)
        name = f'BabyMindTray_{id(self):x}'
        handler = WNDPROC(self._dispatch)
        wc = WindowClass(proc=handler, instance=instance, name=name, cursor=user.LoadCursorW(None, 32512))
        try:
            if not user.RegisterClassW(c.byref(wc)):
                raise c.WinError(c.get_last_error())
            for key, color in [('ok','#23785b'), ('idle','#92816b'), ('warn','#b94232'), ('pending','#e26b26')]:
                self._icons[key] = _icon(color)
            area = w.RECT()
            user.SystemParametersInfoW(48, 0, c.byref(area), 0)
            # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, WS_POPUP.
            self.hwnd = user.CreateWindowExW(0x08000088, name, '松果看护悬浮窗', 0x80000000,
                                            max(0,area.right-WIDTH-22), max(0,area.bottom-HEIGHT-22),
                                            WIDTH, HEIGHT, None, None, instance, None)
            if not self.hwnd:
                raise c.WinError(c.get_last_error())
            region = round_rect(0,0,WIDTH+1,HEIGHT+1,36,36)
            if region and not user.SetWindowRgn(self.hwnd, region, False):
                delete_obj(region)
            if not user.SetTimer(self.hwnd, 1, 1000, None):
                raise c.WinError(c.get_last_error())
            self._tick()
            self._ready.set()
            message = w.MSG()
            while not self._stop.is_set() and user.GetMessageW(c.byref(message), None, 0, 0) > 0:
                user.TranslateMessage(c.byref(message))
                user.DispatchMessageW(c.byref(message))
        except Exception as exc:
            print('系统托盘不可用。', type(exc).__name__, flush=True)
        finally:
            self._ready.set()
            self.registered = False
            if self.parked:
                self._window(True)
            if self.hwnd:
                user.KillTimer(self.hwnd, 1)
                notify_icon(NIM_DELETE, c.byref(self._icon_data(0)))
                user.DestroyWindow(self.hwnd)
                self.hwnd = None
            for icon in self._icons.values():
                user.DestroyIcon(icon)
            user.UnregisterClassW(name, instance)
