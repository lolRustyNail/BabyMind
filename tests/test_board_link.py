"""Device-neutral camera discovery and local pairing config tests (no network/SSH)."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pineacam_app.monitor import board_link as b


def clean_env(**extra):
    env = dict(os.environ)
    for key in ('BABYMIND_CAM_IP', 'BABYMIND_CAM_IDENTITY', 'BABYMIND_CAM_MDNS', 'BABYMIND_CONFIG_DIR'):
        env.pop(key, None)
    env.update(extra)
    return env


class TestBoardLinkConfig(unittest.TestCase):
    def test_config_file_identity_and_mdns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'camera.json'
            path.write_text(json.dumps({'identity': '10.1.2.3', 'mdns_name': 'cam-test.local'}),
                            encoding='utf-8')
            with patch.dict(os.environ, clean_env(BABYMIND_CONFIG_DIR=tmp), clear=True):
                self.assertEqual(b.config_path(), path)
                self.assertEqual(b.identity('172.16.1.5'), '10.1.2.3')
                self.assertEqual(b.identity(), '10.1.2.3')
                self.assertEqual(b.mdns_name(), 'cam-test.local')

    def test_env_overrides_config_and_invalid_values_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'camera.json').write_text(
                json.dumps({'identity': '10.1.2.3', 'mdns_name': 'cam-test.local'}), encoding='utf-8')
            env = clean_env(BABYMIND_CONFIG_DIR=tmp, BABYMIND_CAM_IDENTITY='192.168.9.8',
                            BABYMIND_CAM_MDNS='other.local')
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(b.identity('172.16.1.5'), '192.168.9.8')
                self.assertEqual(b.mdns_name(), 'other.local')
            bad = clean_env(BABYMIND_CONFIG_DIR=tmp, BABYMIND_CAM_IDENTITY='8.8.8.8')
            with patch.dict(os.environ, bad, clear=True):
                self.assertEqual(b.identity('172.16.1.5'), '10.1.2.3')

    def test_empty_or_invalid_config_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'camera.json').write_text('{bad json', encoding='utf-8')
            with patch.dict(os.environ, clean_env(BABYMIND_CONFIG_DIR=tmp), clear=True):
                self.assertEqual(b.load_config(), {})
                self.assertEqual(b.identity('172.16.1.5'), '172.16.1.5')
                self.assertEqual(b.identity('8.8.8.8'), '')
                self.assertEqual(b.mdns_name(), '')

    def test_config_path_platforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, clean_env(LOCALAPPDATA=tmp), clear=True), \
                    patch.object(b.sys, 'platform', 'win32'):
                self.assertEqual(b.config_path(), Path(tmp) / 'BabyMind' / 'camera.json')
            with patch.dict(os.environ, clean_env(HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / 'xdg')), clear=True), \
                    patch.object(b.sys, 'platform', 'linux'):
                self.assertEqual(b.config_path(), Path(tmp) / 'xdg' / 'BabyMind' / 'camera.json')
            with patch.dict(os.environ, clean_env(BABYMIND_CONFIG_DIR=str(Path(tmp) / 'custom')), clear=True):
                self.assertEqual(b.config_path(), Path(tmp) / 'custom' / 'camera.json')

    def test_discover_env_ip_and_validation(self):
        with patch.dict(os.environ, clean_env(BABYMIND_CAM_IP='10.9.8.7'), clear=True):
            self.assertEqual(b.discover(), '10.9.8.7')
        with patch.dict(os.environ, clean_env(BABYMIND_CAM_IP='8.8.8.8'), clear=True):
            with self.assertRaises(ValueError):
                b.discover()

    def test_discover_falls_back_to_identity_and_explains_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, clean_env(BABYMIND_CONFIG_DIR=tmp,
                                                  BABYMIND_CAM_IDENTITY='10.2.3.4'), clear=True):
                self.assertEqual(b.discover(), '10.2.3.4')
            with patch.dict(os.environ, clean_env(BABYMIND_CONFIG_DIR=tmp), clear=True):
                with self.assertRaises(SystemExit) as ctx:
                    b.discover()
                self.assertIn('BABYMIND_CAM_IP', str(ctx.exception))

    def test_discover_uses_configured_name_dns_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'camera.json').write_text(
                json.dumps({'mdns_name': 'cam-test.local'}), encoding='utf-8')
            env = clean_env(BABYMIND_CONFIG_DIR=tmp)
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(b.socket, 'socket', side_effect=OSError('no multicast')), \
                    patch.object(b.socket, 'gethostbyname', return_value='192.168.7.7'):
                self.assertEqual(b.discover(), '192.168.7.7')

    def test_remote_uses_pinned_identity_or_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'camera.json').write_text(
                json.dumps({'identity': '10.1.2.3'}), encoding='utf-8')
            env = clean_env(BABYMIND_CONFIG_DIR=tmp)
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(b.subprocess, 'check_output', return_value=b'ok\n') as out:
                self.assertEqual(b.remote('172.16.0.5', 'cmd'), 'ok')
                argv = out.call_args.args[0]
                self.assertIn('HostKeyAlias=10.1.2.3', argv)
                self.assertIn('root@172.16.0.5', argv)
            empty = clean_env(BABYMIND_CONFIG_DIR=tmp)
            (Path(tmp) / 'camera.json').unlink()
            with patch.dict(os.environ, empty, clear=True), \
                    patch.object(b.subprocess, 'check_output', return_value=b'ok\n') as out:
                b.remote('172.16.0.9', 'cmd')
                self.assertIn('HostKeyAlias=172.16.0.9', out.call_args.args[0])

    def test_actual_pairing_fails_closed_on_broken_saved_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'camera.json'
            env = clean_env(BABYMIND_CONFIG_DIR=tmp)
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(b.subprocess, 'check_output') as out:
                for raw in ('{broken', '[1]', '{"identity":"8.8.8.8"}', '{"identity":123}'):
                    path.write_text(raw, encoding='utf8')
                    with self.assertRaises(ValueError):
                        b.remote('172.16.0.5', 'cmd')
                    with self.assertRaises(ValueError):
                        b.client(None,'synthetic','172.16.0.5')
                out.assert_not_called()
                path.write_text('{"identity":"  "}', encoding='utf8')
                self.assertEqual(b.identity('172.16.0.5',strict=True),'172.16.0.5')
                with patch.dict(os.environ, BABYMIND_CAM_IDENTITY='8.8.8.8'):
                    with self.assertRaises(ValueError):
                        b.identity('172.16.0.5',strict=True)
                path.write_text('{"identity":"10.1.2.3"}',encoding='utf8')
                with patch.dict(os.environ, BABYMIND_CAM_IDENTITY='8.8.8.8'):
                    self.assertEqual(b.identity('172.16.0.5',strict=True),'10.1.2.3')

    def test_safe_hostname(self):
        self.assertEqual(b._safe_hostname('cam.local'), b'\x03cam\x05local\x00')
        self.assertEqual(b._safe_hostname(''), b'')
        self.assertEqual(b._safe_hostname('a' * 64), b'')
        self.assertEqual(b._safe_hostname('坏.local'), b'')


if __name__ == '__main__':
    unittest.main()
