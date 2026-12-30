"""Launch the PC companion app: python -m host_app [--demo] [--window] [--no-open] [--port N]."""
import argparse
import os
import sys
import time
import webbrowser

from . import __version__, desktop
from .ai.service import AIService
from .demo import DemoDevice
from .server import HostServer
from .service import Service


def build_parser():
    parser = argparse.ArgumentParser(
        prog='host_app', description='BabyMind 松果看护 · 电脑端（查看与记录；数据保存在相机端）')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument('--demo', action='store_true', help='使用模拟数据演示界面，不连接相机')
    parser.add_argument('--port', type=int, default=0, help='本机端口（默认自动选择空闲端口）')
    parser.add_argument('--no-open', action='store_true', help='不自动打开浏览器')
    parser.add_argument('--window', action='store_true',
                        help='以独立窗口打开（优先打包的 Windows 原生窗口，其次 pywebview、Chrome/Edge 应用窗口，否则默认浏览器）')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not 0 <= args.port <= 65535:
        print('端口必须在 0–65535 之间。', file=sys.stderr)
        return 2
    device = DemoDevice() if args.demo else None
    directory = None
    if not args.demo:
        from pineacam_app.monitor.board_link import config_path
        directory = config_path().parent
    ai = AIService(demo=args.demo, directory=directory)
    service = Service(device=device, demo=args.demo, ai=ai)
    server = HostServer(service, args.port)
    service.start()
    if args.demo:
        print('演示模式：使用模拟数据，不会连接松果 CAM。')
    else:
        print('正在连接松果 CAM（首次配对约需数秒）…')
    print('电脑端地址：', server.url)
    print('保持本窗口开启；关闭窗口或按 Ctrl+C 即可退出。', flush=True)
    server.start()
    try:
        if args.window:
            result = desktop.open_window(server.url, title=desktop.APP_TITLE, service=service)
            if result == 'window-closed':
                return 0
            if os.environ.get('BABYMIND_GUI_LAUNCH') == '1':
                return 1
            if args.no_open:
                print('未找到可用的独立窗口环境，请在浏览器中打开上面的地址。', flush=True)
            else:
                print('未找到可用的独立窗口环境，已改用默认浏览器打开。', flush=True)
                webbrowser.open(server.url)
        elif not args.no_open:
            webbrowser.open(server.url)
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print('\n已停止电脑端。')
    finally:
        server.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
