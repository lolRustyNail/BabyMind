"""Run after building the CAM package. Uses temporary directories, never SSH."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import setup_cam as setup
from host_app.pairing import parse
from pineacam_app.babymind.deploy import FILES, package
from pineacam_app.monitor.pairing import Pairing
from pineacam_app.monitor.tracking import pose_640

IP = '192.168.1.23'


class Deployment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.apps = self.base/'apps'
        self.apps.mkdir()
        self.registry = self.apps/'app.info'
        self.registry.write_bytes(b'[existing]\n')
        self.root = self.base/'state'
        self.raw = package()
        self.models = {n: (Path('assets/pose')/n).read_bytes() for n in setup.HASHES}
        self.openssl = shutil.which('openssl') or 'C:/Program Files/Git/usr/bin/openssl.exe'

    def install(self):
        setup.install(self.apps, self.root, IP, self.raw, FILES, self.models,
                      lambda model, stage: self.assertTrue(model == setup.STOCK or model.is_file()),
                      self.openssl)

    def test_fresh_pairing_and_reinstall(self):
        self.install()
        data = self.root/'monitor'
        token = (data/'token').read_bytes()
        self.assertEqual(len(token), 64)
        self.assertEqual((self.root/'640/b.axmodel').read_bytes(), self.models['b.axmodel'])
        self.assertIn(b'[babymind]', self.registry.read_bytes())
        self.assertEqual((self.root/'app.info.before').read_bytes(), b'[existing]\n')
        code = Pairing(data/'paired-pcs.json').start(IP, data/'cert.pem')
        self.assertEqual(parse(code)[:2], (IP, IP))
        subprocess.run([self.openssl, 'verify', '-CAfile', 'cert.pem', '-verify_ip', IP,
                        'cert.pem'], check=True, cwd=data)
        with self.assertRaises(RuntimeError):
            self.install()
        self.assertEqual((data/'token').read_bytes(), token)

    def test_stock(self):
        self.models = {}
        self.install()
        self.assertTrue((self.root/'monitor/use-stock').is_file())
        self.assertFalse((self.root/'640').exists())

    def test_corrupt_model(self):
        self.models['b.axmodel'] = b'corrupt'
        with self.assertRaisesRegex(RuntimeError, 'checksum'):
            self.install()
        self.assertFalse(self.root.exists())
        self.assertEqual(list(self.apps.iterdir()), [self.registry])

    def test_registry_write_failure(self):
        with patch.object(Path, 'replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.install()
        self.assertFalse(self.root.exists())
        self.assertEqual(self.registry.read_bytes(), b'[existing]\n')
        self.assertEqual(list(self.apps.iterdir()), [self.registry])

    def test_dimensions(self):
        point = [320, 240] + [-1, -1]*16
        self.assertEqual(pose_640(point, 640, 640), point)
        self.assertEqual(pose_640(point, 640, 480), [320, 320]+point[2:])
        self.assertEqual(pose_640([], 640, 480), [])

    def test_no_external_addresses(self):
        for ip in ['127.0.0.1', '8.8.8.8', 'example.invalid']:
            with self.assertRaises((ValueError, RuntimeError)):
                setup.lan(ip)

    def test_health_tls(self):
        import http.server
        import socket
        import ssl
        import threading
        self.install()
        data = self.root/'monitor'
        expected = 'Bearer '+(data/'token').read_text()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                ok = self.path == '/health' and self.headers.get('Authorization') == expected
                self.send_response(200 if ok else 403)
                self.end_headers()
                self.wfile.write(b'{"version":"0.3.12","fps":25}')

            def log_message(self, *args):
                pass

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(data/'cert.pem', data/'key.pem')
        with http.server.HTTPServer(('127.0.0.1', 0), Handler) as srv:
            srv.socket = context.wrap_socket(srv.socket, server_side=True)
            srv.timeout = 5
            worker = threading.Thread(target=srv.handle_request, daemon=True)
            worker.start()
            connect = socket.create_connection
            with patch.object(setup, 'ROOT', self.root), patch.object(
                    socket, 'create_connection', lambda address, timeout: connect(srv.server_address, timeout)):
                setup.verify('192.168.1.24')
            worker.join(6)
            self.assertFalse(worker.is_alive())

    def test_remote_payload(self):
        import sys
        with patch.object(sys, 'argv', ['setup_cam.py', 'install', IP]), patch.object(
                subprocess, 'run') as run:
            setup.main()
        script = run.call_args.kwargs['input']
        import ast
        invocation = ast.parse(script).body[-1].value
        self.assertEqual(invocation.func.id, 'board')
        self.assertEqual(ast.literal_eval(invocation.args[4])['b.axmodel'],
                         setup.base64.b64encode(self.models['b.axmodel']).decode())
