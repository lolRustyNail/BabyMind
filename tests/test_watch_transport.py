"""Run the camera's actual HTTP handler with synthetic state, without starting hardware."""
import ast
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from host_app.device import Device
from pineacam_app.monitor import board_link, feed


class TestTransport(unittest.TestCase):
    def setUp(self):
        tree=ast.parse(Path(feed.__file__).with_name('monitor.py').read_text('utf-8'))
        tree.body=[n for n in tree.body if getattr(n,'name',None) in ('authorized','Handler','Server')]
        self.scope=dict(BaseHTTPRequestHandler=BaseHTTPRequestHandler, ThreadingHTTPServer=ThreadingHTTPServer,
                        secrets=secrets, time=time, ssl=ssl, token='test', feed=feed, json=json,
                        video_until=0, preview=None, clip_path=lambda p:False,
                        state=dict(tick=time.monotonic(), inside=True, points=[[1,2]], recent=['private'],
                                   obs=dict(track='single', flags=['test']), jpg='not-for-pose'))
        exec(compile(tree,'camera-handler','exec'),self.scope)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),self.scope['Handler'])
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.reader=board_link._WatchReader(lambda host:http.client.HTTPConnection(host,self.server.server_port,timeout=2))
        self.addCleanup(self.reader.close)

    def read(self,path='pose',token='test'):
        return json.loads(self.reader.read('127.0.0.1',path,token))

    def test_pose_scoped_keepalive_and_recheck(self):
        result=self.read()
        self.assertEqual(set(result),{'tick','inside','points','obs','age'})
        self.assertEqual(result['obs'],{'track':'single'})
        self.assertEqual(self.scope['video_until'],0)
        sock=self.reader.link.sock
        self.assertIsNotNone(sock)
        self.read()
        self.assertIs(self.reader.link.sock,sock)
        with self.assertRaises(HTTPError) as exc:
            self.read(token='invalid')
        self.assertEqual(exc.exception.code,403)
        self.assertIsNone(self.reader.link)
        self.assertEqual(self.scope['video_until'],0)

    def test_frame_metadata_from_one_snapshot(self):
        self.scope['preview']=dict(tick=time.monotonic(),jpg='frame',roi=[1,2,3,4],
                                   poses=[[1,2]],recent=['private'],points=[],now=33)
        snap=self.read('preview')
        self.assertEqual(set(snap),{'tick','now','jpg','roi','poses','age'})
        self.assertEqual(snap['jpg'],'frame')
        self.assertGreater(self.scope['video_until'],0)
        self.scope['preview']['tick']-=2
        self.scope['state'].pop('jpg')
        self.assertNotIn('jpg',self.read('preview'))

    def test_only_closed_reused_socket_retries_once(self):
        self.read()
        first=self.reader.link
        first.request=Mock(side_effect=ConnectionResetError())
        self.read()
        self.assertIsNot(self.reader.link,first)
        self.reader.link.request=Mock(side_effect=TimeoutError())
        with self.assertRaises(OSError):
            self.read()
        self.assertIsNone(self.reader.link)
        with self.assertRaises(ValueError):
            self.read('record')

    def test_watch_malformed_or_oversized_body_is_not_read_or_reused(self):
        class Malformed(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                for name, value in self.server.test_headers:
                    self.send_header(name, value)
                self.end_headers()
                if self.server.test_body:
                    self.wfile.write(self.server.test_body)

        server=ThreadingHTTPServer(('127.0.0.1',0),Malformed)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        reader=board_link._WatchReader(lambda host:http.client.HTTPConnection(
            host,server.server_port,timeout=1))
        self.addCleanup(reader.close)
        server.test_body=b''
        cases=[
            ('pose', []),
            ('pose', [('Content-Length','-1')]),
            ('pose', [('Content-Length','0')]),
            ('pose', [('Content-Length','+2')]),
            ('pose', [('Content-Length','2'),('Content-Length','2')]),
            ('pose', [('Transfer-Encoding','chunked'),('Content-Length','2')]),
            ('pose', [('Content-Length',str(64*1024+1))]),
            ('preview', [('Content-Length',str(2*1024*1024+1))]),
        ]
        for path, headers in cases:
            with self.subTest(path=path, headers=headers):
                server.test_headers=headers
                # Wrong framing must fail before trying any body read,
                # independent of scheduler delays or the socket timeout.
                with (patch.object(http.client.HTTPResponse,'read',side_effect=AssertionError('unbounded read')),
                      patch.object(http.client.HTTPResponse,'read1',side_effect=AssertionError('body read'))):
                    with self.assertRaises(OSError):
                        reader.read('127.0.0.1',path,'test')
                self.assertIsNone(reader.link)
        # A valid new response is accepted and its socket remains reusable.
        server.test_headers=[('Content-Length','2')]
        server.test_body=b'{}'
        self.assertEqual(reader.read('127.0.0.1','pose','test'),b'{}')
        sock=reader.link.sock
        self.assertEqual(reader.read('127.0.0.1','pose','test'),b'{}')
        self.assertIs(reader.link.sock,sock)

    def test_truncated_body_closes_reader(self):
        class Truncated(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length','8')
                self.send_header('Connection','close')
                self.end_headers()
                self.wfile.write(b'{}')
                self.close_connection=True

        server=ThreadingHTTPServer(('127.0.0.1',0),Truncated)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        reader=board_link._WatchReader(lambda host:http.client.HTTPConnection(
            host,server.server_port,timeout=1))
        self.addCleanup(reader.close)
        with self.assertRaises(OSError):
            reader.read('127.0.0.1','pose','test')
        self.assertIsNone(reader.link)

    def tls_server(self):
        # Use an ephemeral localhost-only certificate; no cert store changes,
        # packaged keys, network downloads or real device credentials.
        openssl=shutil.which('openssl')
        if not openssl:
            git=shutil.which('git')
            if git:
                for parent in Path(git).parents:
                    for sub in ('usr/bin/openssl.exe','mingw64/bin/openssl.exe'):
                        candidate=parent/sub
                        if candidate.is_file():
                            openssl=str(candidate)
                            break
                    if openssl:
                        break
        if not openssl:
            self.skipTest('local OpenSSL is not installed')
        temp=tempfile.TemporaryDirectory(prefix='babymind-loopback-tls-')
        self.addCleanup(temp.cleanup)
        folder=Path(temp.name)
        (folder/'openssl.cnf').write_text(chr(10).join((
            '[req]', 'distinguished_name=dn', 'prompt=no', 'x509_extensions=ext',
            '[dn]', 'CN=localhost', '[ext]', 'subjectAltName=IP:127.0.0.1,IP:10.1.2.3',
            'basicConstraints=critical,CA:TRUE', '')), encoding='ascii')
        subprocess.run([openssl,'req','-x509','-newkey','rsa:2048','-nodes',
                        '-sha256','-days','1','-config','openssl.cnf',
                        '-keyout','key.pem','-out','cert.pem'],
                       cwd=folder,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                       timeout=20,check=True)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(folder/'cert.pem'),str(folder/'key.pem'))
        self.scope['ctx']=ctx
        server=self.scope['Server'](('127.0.0.1',0),self.scope['Handler'])
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return folder,server

    @unittest.skipUnless(os.name=='nt','Windows user credential storage')
    def test_one_time_pairing_and_revoke_over_tls(self):
        import socket
        from pineacam_app.monitor.pairing import Pairing
        from host_app import pairing
        from host_app.preferences import ConnectionPreferences
        from host_app.device import DeviceError,connect
        folder,server=self.tls_server()
        grants=self.scope['pairing']=Pairing(folder/'grants.json')
        self.scope['state']['version']='0.3.12'
        ip='10.1.2.3'
        code=grants.start(ip,folder/'cert.pem').replace('|127.0.0.1|','|'+ip+'|')
        local=socket.create_connection
        def tunnel(addr,*args,**kwargs):
            self.assertEqual(addr,(ip,8843))
            return local(('127.0.0.1',server.server_port),*args,**kwargs)
        with patch('socket.create_connection',side_effect=tunnel), patch('ssl.create_connection',side_effect=tunnel), patch.dict(os.environ,
                BABYMIND_CONFIG_DIR=str(folder),BABYMIND_CAM_IP='',BABYMIND_CAM_IDENTITY=''), \
                patch.object(board_link,'paired',side_effect=AssertionError('no SSH')):
            with self.assertRaises(DeviceError):
                pairing.pair(code.replace(code.split('|')[3],'0'*64))
            device,encrypted=pairing.pair(code)
            self.assertEqual(device.version,'0.3.12')
            self.assertNotIn(code.split('|')[-1],encrypted)
            with self.assertRaises(DeviceError):
                pairing.pair(code)
            prefs=ConnectionPreferences(False)
            prefs.save(ip,'',credential=encrypted)
            self.assertTrue(prefs.status()['qr'])
            self.assertNotIn(encrypted,str(prefs.status()))
            self.assertNotIn('CERTIFICATE',board_link.config_path().read_text())
            self.assertEqual(connect().version,'0.3.12')
            grants.revoke()
            with self.assertRaises(DeviceError):device.health()

    def test_tls_keepalive_rechecks_rotated_bearer(self):
        folder,server=self.tls_server()
        pinned=ssl.create_default_context(cafile=str(folder/'cert.pem'))
        reader=board_link._WatchReader(lambda host:http.client.HTTPSConnection(
            host,server.server_port,context=pinned,timeout=1.5))
        self.addCleanup(reader.close)

        first=json.loads(reader.read('127.0.0.1','pose','test'))
        self.assertNotIn('jpg',first)
        original=reader.link.sock
        self.assertIsInstance(original,ssl.SSLSocket)
        reader.read('127.0.0.1','pose','test')
        self.assertIs(reader.link.sock,original)
        # A different bearer is now required, even on the same TLS connection.
        self.scope['token']='rotated-synthetic'
        with self.assertRaises(HTTPError) as exc:
            reader.read('127.0.0.1','preview','test')
        self.assertEqual(exc.exception.code,403)
        self.assertEqual(self.scope['video_until'],0)
        self.assertIsNone(reader.link)
        reader.read('127.0.0.1','preview','rotated-synthetic')
        self.assertIsNot(reader.link.sock,original)
        self.assertGreater(self.scope['video_until'],0)
        # An untrusted cert must fail without opening a usable session.
        untrusted=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        rejected=board_link._WatchReader(lambda host:http.client.HTTPSConnection(
            host,server.server_port,context=untrusted,timeout=1.5))
        self.addCleanup(rejected.close)
        with self.assertRaises(OSError):
            rejected.read('127.0.0.1','pose','rotated-synthetic')
        self.assertIsNone(rejected.link)

    def test_saved_pairing_identity_survives_utf8_bom(self):
        # Windows editors may save camera.json with a BOM. Preserve the
        # pinned identity from an isolated synthetic config, not the live one.
        with tempfile.TemporaryDirectory() as tmp:
            env={board_link.ENV_CONFIG_DIR:tmp}
            expected={'ip':'10.0.0.8','identity':'10.0.0.9','mdns_name':'synthetic.local'}
            path=board_link.config_path(env)
            path.write_text(json.dumps(expected),encoding='utf-8-sig')
            self.assertEqual(board_link.load_config(env),expected)
            with patch.dict(os.environ,env,clear=True):
                self.assertEqual(board_link.identity('10.0.0.8'),'10.0.0.9')
                self.assertEqual(board_link.mdns_name(),'synthetic.local')
                self.assertEqual(board_link.discover(),'10.0.0.8')

    def test_version_specific_paths(self):
        request=Mock(return_value=b'{}')
        device=Device(request)
        for version in ['0.3.10','0.3.11']:
            device.version=version
            device.pose_state()
            device.preview()
        self.assertEqual([c.args[0] for c in request.call_args_list],['state','live','pose','preview'])
