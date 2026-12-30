"""Opt-in Windows native-window QA. Uses only isolated synthetic DemoDevice data.

Run from the source tree:
    python -m validation.native_window --host <BabyMindWindow.exe> --work-dir <isolated directory>
The harness never takes a desktop screenshot or targets an unrelated window.
It tests Win32 hit zones and system-command semantics, not physical mouse travel.
"""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from PIL import Image, ImageStat, ImageGrab


if sys.platform != "win32":
    raise SystemExit("Windows-native validation requires Windows")

user = c.WinDLL("user32", use_last_error=True)
gdi = c.WinDLL("gdi32", use_last_error=True)
dwm = c.WinDLL("dwmapi", use_last_error=True)

HWND, WP, LP = w.HWND, c.c_size_t, c.c_ssize_t
ENUM = c.WINFUNCTYPE(w.BOOL, HWND, LP)


def bind(dll, name, result, args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args
    return f


enum_windows = bind(user, "EnumWindows", w.BOOL, [ENUM, LP])
window_pid = bind(user, "GetWindowThreadProcessId", w.DWORD, [HWND, c.POINTER(w.DWORD)])
window_text = bind(user, "GetWindowTextW", c.c_int, [HWND, w.LPWSTR, c.c_int])
visible = bind(user, "IsWindowVisible", w.BOOL, [HWND])
is_window = bind(user, "IsWindow", w.BOOL, [HWND])
is_zoomed = bind(user, "IsZoomed", w.BOOL, [HWND])
is_iconic = bind(user, "IsIconic", w.BOOL, [HWND])
rect_of = bind(user, "GetWindowRect", w.BOOL, [HWND, c.POINTER(w.RECT)])
client_to_screen = bind(user, "ClientToScreen", w.BOOL, [HWND, c.POINTER(w.POINT)])
get_window_long = bind(user, "GetWindowLongW", c.c_long, [HWND, c.c_int])
set_pos = bind(user, "SetWindowPos", w.BOOL, [HWND, HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT])
post_message = bind(user, "PostMessageW", w.BOOL, [HWND, w.UINT, WP, LP])
send_timeout = bind(user, "SendMessageTimeoutW", LP, [HWND, w.UINT, WP, LP, w.UINT, w.UINT, c.POINTER(WP)])
print_window = bind(user, "PrintWindow", w.BOOL, [HWND, w.HDC, w.UINT])
get_dc = bind(user, "GetWindowDC", w.HDC, [HWND])
release_dc = bind(user, "ReleaseDC", c.c_int, [HWND, w.HDC])
compatible_dc = bind(gdi, "CreateCompatibleDC", w.HDC, [w.HDC])
compatible_bitmap = bind(gdi, "CreateCompatibleBitmap", w.HBITMAP, [w.HDC, c.c_int, c.c_int])
select_object = bind(gdi, "SelectObject", w.HGDIOBJ, [w.HDC, w.HGDIOBJ])
delete_dc = bind(gdi, "DeleteDC", w.BOOL, [w.HDC])
delete_object = bind(gdi, "DeleteObject", w.BOOL, [w.HGDIOBJ])
dwm_attr = bind(dwm, "DwmGetWindowAttribute", c.c_long, [HWND, w.DWORD, c.c_void_p, w.DWORD])
get_foreground = bind(user,"GetForegroundWindow",HWND,[])
set_foreground = bind(user,"SetForegroundWindow",w.BOOL,[HWND])
window_from_point = bind(user,"WindowFromPoint",HWND,[w.POINT])
get_ancestor = bind(user,"GetAncestor",HWND,[HWND,w.UINT])
is_child=bind(user,"IsChild",w.BOOL,[HWND,HWND])
child_from_point=bind(user,"ChildWindowFromPointEx",HWND,[HWND,w.POINT,w.UINT])
screen_to_client=bind(user,"ScreenToClient",w.BOOL,[HWND,c.POINTER(w.POINT)])

monitor_from_window = bind(user,"MonitorFromWindow",w.HANDLE,[HWND,w.DWORD])


class MonitorInfo(c.Structure):
    _fields_ = [("size",w.DWORD),("monitor",w.RECT),("work",w.RECT),("flags",w.DWORD)]


class WindowPlacement(c.Structure):
    _fields_ = [("length",w.UINT),("flags",w.UINT),("show",w.UINT),
                ("min_position",w.POINT),("max_position",w.POINT),("normal",w.RECT)]


monitor_info = bind(user,"GetMonitorInfoW",w.BOOL,[w.HANDLE,c.POINTER(MonitorInfo)])
window_placement = bind(user,"GetWindowPlacement",w.BOOL,[HWND,c.POINTER(WindowPlacement)])



class BitmapInfoHeader(c.Structure):
    _fields_ = [("size", w.DWORD), ("width", c.c_long), ("height", c.c_long),
                ("planes", w.WORD), ("bit_count", w.WORD), ("compression", w.DWORD),
                ("size_image", w.DWORD), ("x_ppm", c.c_long), ("y_ppm", c.c_long),
                ("used", w.DWORD), ("important", w.DWORD)]


get_dibits = bind(gdi, "GetDIBits", c.c_int,
                  [w.HDC, w.HBITMAP, w.UINT, w.UINT, c.c_void_p, c.c_void_p, w.UINT])


def check_owner(hwnd, pid):
    owner = w.DWORD()
    if not is_window(hwnd) or not window_pid(hwnd, c.byref(owner)) or owner.value != pid:
        raise RuntimeError("test HWND no longer belongs to child process")


def owned_window(pid):
    found = []

    @ENUM
    def visit(hwnd, _):
        owner = w.DWORD()
        if window_pid(hwnd, c.byref(owner)) and owner.value == pid and visible(hwnd):
            title = c.create_unicode_buffer(256)
            window_text(hwnd, title, len(title))
            if "BabyMind" in title.value:
                found.append(hwnd)
        return True

    enum_windows(visit, 0)
    if len(found) > 1:
        raise RuntimeError("ambiguous owned BabyMind windows")
    return found[0] if found else None


def until(predicate, timeout=10, message="condition not reached"):
    stop = time.monotonic() + timeout
    while time.monotonic() < stop:
        result = predicate()
        if result:
            return result
        time.sleep(.06)
    raise RuntimeError(message)


def window_rect(hwnd, pid):
    check_owner(hwnd, pid)
    r = w.RECT()
    if not rect_of(hwnd, c.byref(r)):
        raise c.WinError(c.get_last_error())
    return (r.left, r.top, r.right, r.bottom)


def capture(hwnd, pid, dst):
    """Render the exact HWND to a private memory bitmap; never read the desktop."""
    check_owner(hwnd, pid)
    x0, y0, x1, y1 = window_rect(hwnd, pid)
    width, height = x1-x0, y1-y0
    if not (40 <= width <= 8192 and 40 <= height <= 8192):
        raise RuntimeError("implausible window dimensions")
    dc = get_dc(hwnd)
    mem = compatible_dc(dc)
    bmp = compatible_bitmap(dc, width, height)
    previous = select_object(mem, bmp)
    try:
        if not print_window(hwnd, mem, 2):  # PW_RENDERFULLCONTENT
            raise RuntimeError("PrintWindow failed")
        select_object(mem, previous)
        data = c.create_string_buffer(width*height*4)
        header = BitmapInfoHeader(c.sizeof(BitmapInfoHeader), width, -height, 1, 32,
                                  0, width*height*4, 0, 0, 0, 0)
        if get_dibits(mem, bmp, 0, height, data, c.byref(header), 0) != height:
            raise RuntimeError("GetDIBits failed")
        image = Image.frombuffer("RGB", (width, height), data.raw, "raw", "BGRX", 0, 1)
        if max(ImageStat.Stat(image.resize((64, 64))).stddev) < 3:
            raise RuntimeError("owned-window capture is blank")
        image.save(dst, "PNG")
        return [width, height]
    finally:
        select_object(mem, previous)
        delete_object(bmp)
        delete_dc(mem)
        release_dc(hwnd, dc)


def rect_list(r):
    return [r.left,r.top,r.right,r.bottom]


def placement(hwnd,pid):
    check_owner(hwnd,pid)
    p=WindowPlacement()
    p.length=c.sizeof(p)
    if not window_placement(hwnd,c.byref(p)):
        raise RuntimeError("GetWindowPlacement failed")
    return dict(window_rect=list(window_rect(hwnd,pid)), normal_rect=rect_list(p.normal),
                show=p.show,flags=p.flags,min_position=[p.min_position.x,p.min_position.y],
                max_position=[p.max_position.x,p.max_position.y])


def composed_capture(hwnd,pid,dst):
    """Screen-composited region only if its entire clipped DWM rect is owned.
    A small inset excludes rounded corners and invisible resize margins.
    Never force foreground; never take a desktop-wide or other-app screenshot.
    """
    check_owner(hwnd,pid)
    if get_foreground()!=hwnd or is_iconic(hwnd) or not visible(hwnd):
        return {"captured":False,"reason":"target is not foreground and visible"}
    frame=w.RECT()
    if dwm_attr(hwnd,9,c.byref(frame),c.sizeof(frame)) != 0:
        return {"captured":False,"reason":"DWM visible frame bounds unavailable"}
    info=MonitorInfo();info.size=c.sizeof(info)
    if not monitor_info(monitor_from_window(hwnd,2),c.byref(info)):
        return {"captured":False,"reason":"monitor bounds unavailable"}
    mon=info.monitor
    if not (mon.left<=frame.left<frame.right<=mon.right and
            mon.top<=frame.top<frame.bottom<=mon.bottom):
        return {"captured":False,"reason":"visible frame spans/outside monitor"}
    l,t,r,b=frame.left+7,frame.top+3,frame.right-7,frame.bottom-7
    if r-l<100 or b-t<100:
        return {"captured":False,"reason":"invalid clipped frame"}
    # Verify dense ownership grid, all boundary samples, and the native
    # caption zone. Abort rather than risk including an unrelated window.
    xs=list(range(l,r,7))+[r-1]
    ys=list(range(t,b,7))+[b-1]
    def all_owned():
        if get_foreground()!=hwnd:
            return False
        for y in ys:
            for x in xs:
                child=window_from_point(w.POINT(x,y))
                if not child or get_ancestor(child,2)!=hwnd:
                    return False
        return get_foreground()==hwnd
    if not all_owned():
        return {"captured":False,"reason":"non-owned or covered point inside target frame"}
    image=ImageGrab.grab(bbox=(l,t,r,b), all_screens=True)
    if get_foreground()!=hwnd or not all_owned():
        return {"captured":False,"reason":"target ownership changed during capture"}
    image.save(dst,"PNG")
    return {"captured":True,"size":list(image.size),"clipped_visible_frame":[l,t,r,b]}


def packed_point(x, y):
    return (int(x) & 0xffff) | ((int(y) & 0xffff) << 16)


def hit(hwnd, pid, x, y):
    check_owner(hwnd, pid)
    result = WP()
    if not send_timeout(hwnd, 0x84, 0, packed_point(x, y), 3, 1200, c.byref(result)):
        raise RuntimeError("WM_NCHITTEST timeout")
    return LP(result.value).value


def webview_region_hits(hwnd,pid):
    """Probe WindowFromPoint only when it belongs to the launched window;
    if occluded, descend its own child tree using relative coordinates.
    WebView2 may handle app-region inside Chromium rather than native hit
    test messages; these measurements are diagnostic, not physical mouse QA.
    """
    check_owner(hwnd,pid)
    l,t,r,b=window_rect(hwnd,pid)
    dpi_fn=getattr(user,"GetDpiForWindow",None)
    dpi=96
    if dpi_fn:
        dpi_fn.argtypes,dpi_fn.restype=[HWND],w.UINT
        dpi=int(dpi_fn(hwnd)) or 96
    scale=dpi/96
    # Locations correspond to the fixed 1320x860 native demo's initial header.
    # The toolbar in narrow maximized views can wrap, so probe only initial.
    coords={"brand":(100,30),"page_title":(310,28),
            "bell":(690,42),"theme":(790,42)}
    out={}
    for name,(cx,cy) in coords.items():
        x,y=l+round(cx*scale),t+round(cy*scale)
        if not(l<=x<r and t<=y<b):
            out[name]={"available":False,"reason":"point outside actual window"}
            continue
        p=w.POINT(x,y)
        target=window_from_point(p)
        screen_owned=bool(target and get_ancestor(target,2)==hwnd)
        if not screen_owned:
            # Do not interact with the other visible HWND. Find only a child
            # of the target without querying its title or unrelated windows.
            target=hwnd
            for _ in range(12):
                point=w.POINT(x,y)
                if not screen_to_client(target,c.byref(point)):
                    break
                nxt=child_from_point(target,point,0x7)
                if not nxt or nxt==target or not is_child(hwnd,nxt):
                    break
                target=nxt
        check_owner(hwnd,pid)
        if target!=hwnd and not is_child(hwnd,target):
            out[name]={"available":False,"reason":"point not in owned window tree"}
            continue
        response=WP()
        ok=send_timeout(target,0x84,0,packed_point(x,y),3,1000,c.byref(response))
        value=LP(response.value).value if ok else None
        out[name]={"available":bool(ok),"screen_owned":screen_owned,
            "child_target":target!=hwnd,"hit":value,
            "parent_hit":hit(hwnd,pid,x,y) if value==-1 else None}
    return out


def cmd(hwnd, pid, value):
    check_owner(hwnd, pid)
    if not post_message(hwnd, 0x112, value, 0):
        raise c.WinError(c.get_last_error())


def check_hit_regions(hwnd, pid):
    l, t, r, b = window_rect(hwnd, pid)
    cw, ch = r-l, b-t
    dpi_fn = getattr(user, "GetDpiForWindow", None)
    if dpi_fn:
        dpi_fn.argtypes, dpi_fn.restype = [HWND], w.UINT
        dpi = int(dpi_fn(hwnd))
    else:
        dpi = 96
    style = int(get_window_long(hwnd, -16)) & 0xffffffff
    # Preserve true caption + window sizing and system buttons. The host's
    # WM_NCCALCSIZE may extend content into the caption while retaining styles.
    style_bits = dict(thickframe=bool(style & 0x40000), caption=(style & 0xc00000)==0xc00000,
                      sysmenu=bool(style & 0x80000), minimize=bool(style & 0x20000),
                      maximize=bool(style & 0x10000))
    cap = w.RECT()
    code = dwm_attr(hwnd, 5, c.byref(cap), c.sizeof(cap))
    bounds = (cap.left, cap.top, cap.right, cap.bottom)
    if code != 0 or not (cap.right > cap.left and cap.bottom > cap.top):
        raise RuntimeError("DWM caption-button bounds unavailable")
    by = t + (cap.top+cap.bottom)//2
    dx = (cap.right-cap.left)/3
    captions = [hit(hwnd, pid, l+cap.left+int(dx*(i+.5)), by) for i in range(3)]
    edge = {
        "left": hit(hwnd, pid, l+1,t+ch//2),
        "right": hit(hwnd, pid, r-2,t+ch//2),
        "top": hit(hwnd, pid, l+cw//2,t+1),
        "bottom": hit(hwnd, pid, l+cw//2,b-2),
        "top_left": hit(hwnd,pid,l+1,t+1),
        "top_right": hit(hwnd,pid,r-2,t+1),
        "bottom_left": hit(hwnd,pid,l+1,b-2),
        "bottom_right": hit(hwnd,pid,r-2,b-2),
    }
    client = w.POINT(0,0)
    if not client_to_screen(hwnd,c.byref(client)):
        raise RuntimeError("ClientToScreen failed")
    return dict(dpi=dpi, style=style_bits, caption_bounds=list(bounds),
                client_origin_from_window=[client.x-l,client.y-t],
                caption_hits=captions, caption_expected=[8,9,20],
                edges=edge, edge_expected=dict(left=10,right=11,top=12,bottom=15,
                                               top_left=13,top_right=14,bottom_left=16,bottom_right=17))


def run(host, work_dir, activate=False):
    # Use a fresh profile and synthetic-only server. No real address/model/key
    # configuration is consulted by DemoDevice or the explicit AI demo service.
    from host_app.ai.service import AIService
    from host_app.demo import DemoDevice
    from host_app.story import StoryManager
    from host_app.service import Service
    from host_app.server import HostServer
    from host_app.companion import attach, COMMANDS

    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    profile, config = work / "profile", work / "config"
    if profile.exists() or config.exists():
        raise ValueError("native QA requires a fresh work directory")
    profile.mkdir()
    config.mkdir()
    ready = work / "native-ready.txt"
    if ready.exists():
        raise ValueError("native QA readiness marker already exists")
    os.environ["BABYMIND_CONFIG_DIR"] = str(config)
    tmp=work/"tmp"
    tmp.mkdir()
    for key in ("TEMP","TMP","TMPDIR"):
        os.environ[key]=str(tmp)
    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    # Only this process becomes per-monitor DPI aware; never alter OS display settings.
    awareness = getattr(user, "SetProcessDpiAwarenessContext", None)
    if awareness:
        awareness.argtypes, awareness.restype = [c.c_void_p], w.BOOL
        awareness(c.c_void_p(-4))
    story = StoryManager(directory=config/"story", demo=True)
    ai = AIService(demo=True, directory=config/"ai", env={})
    device = DemoDevice()
    service = Service(device=device, demo=True, ai=ai, story=story)
    pose_lock=threading.Lock()
    pose_reads=[0]
    original_pose=service.pose
    def counted_pose(*args,**kwargs):
        with pose_lock:
            pose_reads[0]+=1
        return original_pose(*args,**kwargs)
    def pose_count():
        with pose_lock:
            return pose_reads[0]
    service.pose=counted_pose
    service.poll_once()
    service.start()
    server = HostServer(service).start()
    results = {"checks": {}, "limitations": [
        "No physical/global mouse or keyboard input; native hit tests and WM_SYSCOMMAND only.",
        "No OS DPI setting changes or multi-monitor repositioning; current-monitor DPI only.",
        "No global Windows Snap-layout gestures; native maximize/restore/sizing styles and hit zones verified.",
        "Capture exact owned synthetic HWND only, never whole-screen or unrelated windows."]}
    process = None
    failures = []

    def record(name, action, predicate=lambda value: True):
        try:
            value = action()
            success = bool(predicate(value))
            results["checks"][name] = {"pass": success, "value": value}
            if not success:
                failures.append(name)
        except Exception as exc:
            results["checks"][name] = {"pass": False, "error": type(exc).__name__ + ": " + str(exc)}
            failures.append(name)

    try:
        command = [str(Path(host).resolve()), "--profile", str(profile), "--ready", str(ready),
                   "--width", "1320", "--height", "860"]
        # The one-time auth URL is sent privately through stdin, never logged.
        env = dict(os.environ)
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
            "--disable-background-networking --disable-component-update --disable-sync --mute-audio "
            "--no-first-run --no-default-browser-check --host-resolver-rules=\"MAP * ~NOTFOUND, EXCLUDE 127.0.0.1\"")
        with (work/"host-output.log").open("wb") as log:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=log, stderr=log,
                                       cwd=str(work), env=env, creationflags=subprocess.CREATE_NO_WINDOW)
            process.stdin.write((server.url + "\n").encode("utf-8"))
            process.stdin.close()
            def startup():
                if process.poll() is not None:
                    raise RuntimeError("native host exited before ready: " + str(process.returncode))
                return ready.read_text(encoding="utf-8-sig").strip() if ready.is_file() else None
            marker = until(startup, 30, "native ready marker timed out")
            if marker != "ready":
                raise RuntimeError("native host reported startup failure")
            hwnd = until(lambda: owned_window(process.pid), 12, "owned native window not found")
            with attach(service, process.pid) as tray:
                time.sleep(2)
                record("visible_synthetic_pose_polling",lambda:until(lambda:pose_count() if pose_count()>=2 else None,8,
                    "visible demo page did not request poses"),lambda count:count>=2)
                baserect = window_rect(hwnd, process.pid)
                results["initial_window_size"] = [baserect[2]-baserect[0], baserect[3]-baserect[1]]
                results["initial_placement"] = placement(hwnd,process.pid)
                record("initial_owned_synthetic_window", lambda:capture(hwnd,process.pid,work/"native-initial.png"))
                if activate:
                    check_owner(hwnd,process.pid)
                    results["owned_activation_requested"]=bool(set_foreground(hwnd))
                    time.sleep(.3)
                results["composed_capture"] = composed_capture(hwnd,process.pid,work/"native-composed.png")
                results["webview_region_hits"] = webview_region_hits(hwnd,process.pid)
                record("native_caption_and_sizing_hits", lambda:check_hit_regions(hwnd,process.pid),
                       lambda data: all(data["style"].values()) and data["caption_hits"]==data["caption_expected"]
                       and data["edges"]==data["edge_expected"])
                def visible_glyphs():
                    a,t,b,d=results["checks"]["native_caption_and_sizing_hits"]["value"]["caption_bounds"]
                    with Image.open(work/"native-initial.png") as im:
                        spans=[]
                        for i in range(3):
                            x=int(a+(b-a)*(i+.5)/3);y=(t+d)//2
                            box=im.convert("L").crop((x-8,y-8,x+9,y+9))
                            low,high=box.getextrema();spans.append(high-low)
                    return spans
                record("three_visible_caption_glyphs",visible_glyphs,lambda ranges:min(ranges)>45)
                def caption_click(index, expected, drag_out=False):
                    # Send messages only to the created fixture HWND, never global mouse input.
                    data=check_hit_regions(hwnd,process.pid)
                    l,t,r,b=window_rect(hwnd,process.pid)
                    a,u,z,v=data["caption_bounds"]
                    sx=l+int(a+(z-a)*(index+.5)/3);sy=t+(u+v)//2
                    check_owner(hwnd,process.pid)
                    if hit(hwnd,process.pid,sx,sy)!=expected:raise RuntimeError("wrong caption target")
                    point=w.POINT(sx,sy)
                    if not screen_to_client(hwnd,c.byref(point)):raise RuntimeError("screen_to_client failed")
                    if not post_message(hwnd,0xA1,expected,packed_point(sx,sy)):raise RuntimeError("caption down failed")
                    if drag_out:point.x=40;point.y=75
                    if not post_message(hwnd,0x202,0,packed_point(point.x,point.y)):raise RuntimeError("caption up failed")
                def drag_out():
                    caption_click(2,20,True)
                    time.sleep(.2)
                    check_owner(hwnd,process.pid)
                    return process.poll() is None
                record("close_drag_out_cancels",drag_out, bool)
                def maximize():
                    caption_click(1,9)
                    until(lambda:is_zoomed(hwnd), 5, "SC_MAXIMIZE ignored")
                    time.sleep(.35)
                    return capture(hwnd,process.pid,work/"native-maximized.png")
                record("native_maximize", maximize)
                def restore():
                    cmd(hwnd,process.pid,0xf120)
                    until(lambda:not is_zoomed(hwnd) and not is_iconic(hwnd), 5, "SC_RESTORE ignored")
                    time.sleep(.5)
                    return placement(hwnd,process.pid)
                def restored(data):
                    cur=data["window_rect"]
                    wh=[cur[2]-cur[0],cur[3]-cur[1]]
                    return wh==results["initial_window_size"] and data["normal_rect"]==results["initial_placement"]["normal_rect"]
                record("native_restore",restore,restored)
                def minimize():
                    caption_click(0,8)
                    until(lambda:is_iconic(hwnd),5,"SC_MINIMIZE ignored")
                    return True
                record("native_minimize",minimize)
                def pause_measurement():
                    time.sleep(.65)  # let one already in-flight poll finish
                    start=pose_count()
                    time.sleep(1.15)
                    end=pose_count()
                    return {"before":start,"after":end,"delta":end-start}
                record("minimized_pose_poll_pauses",pause_measurement,lambda v:v["delta"]<=1)
                before_restore=pose_count()
                record("native_restore_from_minimized",restore,restored)
                record("restored_pose_poll_resumes",lambda:until(lambda:pose_count()-before_restore if pose_count()>before_restore else None,8,
                    "pose polling did not resume after restore"),lambda count:count>0)

                def caption_doubleclick():
                    # A targeted native non-client double-click message exercises
                    # the OS/host behavior without injecting global mouse input.
                    l,t,r,b=window_rect(hwnd,process.pid)
                    check_owner(hwnd,process.pid)
                    if not post_message(hwnd,0xA3,2,packed_point(l+80,t+18)):
                        raise RuntimeError("caption double-click post failed")
                    until(lambda:is_zoomed(hwnd),5,"caption double-click did not maximize")
                    if not post_message(hwnd,0xA3,2,packed_point(l+80,t+18)):
                        raise RuntimeError("caption double-click restore post failed")
                    until(lambda:not is_zoomed(hwnd),5,"caption double-click did not restore")
                    return True
                record("native_caption_doubleclick",caption_doubleclick)
                def move():
                    l,t,r,b=window_rect(hwnd,process.pid)
                    # Remain near current monitor/position; test this owned
                    # window's sizing/move capability, not physical dragging.
                    x,y=l+16,t+12
                    if not set_pos(hwnd,None,x,y,0,0,0x15):
                        raise RuntimeError("SetWindowPos move failed")
                    until(lambda:window_rect(hwnd,process.pid)[:2]==(x,y),5)
                    if not set_pos(hwnd,None,l,t,0,0,0x15):
                        raise RuntimeError("SetWindowPos restore position failed")
                    until(lambda:window_rect(hwnd,process.pid)[:2]==(l,t),5)
                    return True
                record("native_move_owned_window",move)
                def resize():
                    l,t,r,b=window_rect(hwnd,process.pid)
                    dpi=(results["checks"]["native_caption_and_sizing_hits"].get("value") or {}).get("dpi",96)
                    width,height=round(600*dpi/96),round(720*dpi/96)
                    if not set_pos(hwnd,None,0,0,width,height,0x16):
                        raise RuntimeError("SetWindowPos failed")
                    until(lambda: (window_rect(hwnd,process.pid)[2]-window_rect(hwnd,process.pid)[0])==width,5)
                    time.sleep(.4)
                    return capture(hwnd,process.pid,work/"native-narrow.png")
                record("native_resize_owned_window",resize)
                def tray_roundtrip():
                    if tray is None:
                        raise RuntimeError("tray unavailable")
                    until(lambda:tray.status().get("available"),8,"tray did not identify owned main window")
                    tray.command(COMMANDS["hide"],False)
                    until(lambda:tray.status()["parked"] and not visible(hwnd),5)
                    paused=pause_measurement()
                    before=pose_count()
                    tray.command(COMMANDS["restore"],False)
                    until(lambda:not tray.status()["parked"] and visible(hwnd),5)
                    resumed=until(lambda:pose_count()-before if pose_count()>before else None,8,
                                  "pose polling did not resume after tray restore")
                    return {"paused":paused,"resumed":resumed}
                record("owned_window_tray_hide_restore",tray_roundtrip,
                       lambda value:value["paused"]["delta"]<=1 and value["resumed"]>0)
                if not results["composed_capture"].get("captured"):
                    # The application's real restore command may bring its
                    # target forward. Recheck ownership, never force focus.
                    results["composed_after_tray_restore"]=composed_capture(hwnd,process.pid,work/"native-composed-restored.png")
                def close():
                    caption_click(2,20)
                    return process.wait(timeout=12)
                record("native_close_ends_host",close,lambda code: code==0)
    except Exception as exc:
        results["startup_error"] = type(exc).__name__ + ": " + str(exc)
        failures.append("startup")
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        server.close()
        host_log=work/"host-output.log"
        if host_log.is_file():
            data=host_log.read_bytes()
            key=server.token.encode("utf-8")
            if key in data:
                host_log.write_bytes(data.replace(key,b"<session-token>"))
        results["pass"] = not failures
        results["failed"] = failures
        (work/"result.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return int(bool(failures))



def run_before(package, work_dir):
    """Capture the exact old archive's UI in the original Chromium app shell.
    The HTTP backend is the same isolated synthetic service; old static files
    are loaded directly from the preserved release, not from a live app session.
    """
    import zipfile
    from host_app.ai.service import AIService
    from host_app.demo import DemoDevice
    from host_app.story import StoryManager
    from host_app.service import Service
    from host_app.server import HostServer
    from host_app.desktop import find_browser
    work=Path(work_dir).resolve()
    work.mkdir(parents=True,exist_ok=True)
    profile,config,tmp=work/"profile",work/"config",work/"tmp"
    for path in (profile,config,tmp):
        path.mkdir(exist_ok=False)
    os.environ["BABYMIND_CONFIG_DIR"]=str(config)
    os.environ["HF_HUB_OFFLINE"]=os.environ["TRANSFORMERS_OFFLINE"]="1"
    for key in ("TEMP","TMP","TMPDIR"):
        os.environ[key]=str(tmp)
    awareness=getattr(user,"SetProcessDpiAwarenessContext",None)
    if awareness:
        awareness.argtypes,awareness.restype=[c.c_void_p],w.BOOL
        awareness(c.c_void_p(-4))
    ai=AIService(demo=True,directory=config/"ai",env={})
    story=StoryManager(directory=config/"story",demo=True)
    service=Service(device=DemoDevice(),demo=True,ai=ai,story=story)
    service.poll_once();service.start()
    server=HostServer(service)
    with zipfile.ZipFile(package) as arc:
        prefix=Path(package).stem+"/app/host_app/ui/"
        for name in tuple(server._ui):
            entry=prefix+name
            if entry not in arc.namelist():
                raise RuntimeError("old archive missing UI source: "+name)
            server._ui[name]=arc.read(entry)
    server.start()
    browser=find_browser()
    if not browser:
        raise RuntimeError("no original Chromium app shell available")
    result={"pass":False}
    proc=None
    try:
        # Only the exact original app-mode window and a fresh QA profile.
        proc=subprocess.Popen([browser,"--app="+server.url,"--user-data-dir="+str(profile),
                "--window-size=1320,860","--no-first-run","--no-default-browser-check",
                "--test-type","--disable-sync","--disable-background-networking","--disable-component-update",
                "--mute-audio","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                cwd=str(work),creationflags=subprocess.CREATE_NO_WINDOW)
        hwnd=until(lambda:owned_window(proc.pid),20,"old browser owned app-mode window not found")
        time.sleep(3)
        r=window_rect(hwnd,proc.pid);client=w.POINT(0,0)
        if not client_to_screen(hwnd,c.byref(client)):
            raise RuntimeError("ClientToScreen failed")
        result["client_origin_from_window"]=[client.x-r[0],client.y-r[1]]
        result["screenshot_size"]=capture(hwnd,proc.pid,work/"before-native.png")
        cmd(hwnd,proc.pid,0xf060)
        result["exit_code"]=proc.wait(timeout=12)
        result["pass"]=result["exit_code"]==0
    except Exception as exc:
        result["error"]=type(exc).__name__+": "+str(exc).replace(server.token,"<session-token>")
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired: proc.kill();proc.wait(timeout=5)
        server.close()
        (work/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return int(not result["pass"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--host",type=Path)
    group.add_argument("--before-zip",type=Path,help="preserved old ZIP for isolated native Chromium screenshot")
    p.add_argument("--work-dir",required=True,type=Path)
    p.add_argument("--activate-owned",action="store_true",help="opt-in ordinary foreground request for the synthetic owned HWND")
    args=p.parse_args()
    if args.before_zip:
        if not args.before_zip.is_file():
            raise SystemExit("old release ZIP not found")
        return run_before(args.before_zip,args.work_dir)
    if not args.host.is_file():
        raise SystemExit("native host executable not found")
    return run(args.host,args.work_dir,args.activate_owned)


if __name__ == "__main__":
    raise SystemExit(main())
