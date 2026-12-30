"""No access to actual camera, microphone, stored client credentials or publisher keys."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from host_app import updates
from host_app.device import Device,DeviceError
from host_app.pairing import parse
from host_app.service import Service
from pineacam_app.monitor.pairing import Pairing
from pineacam_app.monitor.cry import Cry


class NewFunctions(unittest.TestCase):
    def test_model_gate_and_reset(self):
        model=Cry()
        quiet=bytes(1280)
        self.assertFalse(any(model.feed(quiet) for _ in range(66)))
        model=Cry()
        with patch.object(model,'infer',side_effect=[.8,.8,.8,0]):
            self.assertFalse(any(model.feed(quiet) for _ in range(44)))
            self.assertEqual(model.feed(quiet),1.8)
            for _ in range(10):model.feed(quiet)
            self.assertFalse(model.duration)

    def test_lan_only_expired_code_and_revoke(self):
        for ip in ('127.0.0.1','1.1.1.1','localhost',''):
            with self.assertRaises(ValueError):parse('BM1|'+ip+'|10.0.0.2|'+'0'*64+'|'+'a'*32)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'hashes'
            p=Pairing(path)
            p.nonce='a'*32
            self.assertIsNone(p.redeem(b'a'*32))
            p.until=float('inf')
            token=p.redeem(b'a'*32)
            self.assertNotIn(token,path.read_text())
            self.assertTrue(Pairing(path).matches('Bearer '+token))
            p.revoke()
            self.assertFalse(Pairing(path).matches('Bearer '+token))

    def test_stream_is_bounded_and_closes_on_switch(self):
        data=dict(jpg='AAAA',age=.04,tick=10,poses=[[1,2]],roi=[1,2,3,4])
        res=io.BytesIO((json.dumps(data).encode()+b'\n')*3)
        res.headers=Mock()
        res.headers.get_content_type.return_value='application/x-ndjson'
        device=Device(Mock(return_value=res))
        device.version='0.3.12'
        svc=Service(device=device)
        svc.snapshot.update(online=True,connecting=False)
        frames=svc.video_frames()
        first=next(frames)
        self.assertEqual(first['poses'],data['poses'])
        svc._device_epoch+=1
        with self.assertRaises(DeviceError):next(frames)
        self.assertTrue(res.closed)
        device.version='0.3.11'
        with self.assertRaises(DeviceError):next(device.video_frames())

    def test_update_url_integrity_and_current_version(self):
        for source in ('http://example.com/a.json','https://a@b/file.json','https://bad/../bad.json',
                       'file:///c:/file.json','https://example.com/a.json?password=secret'):
            with self.assertRaises(ValueError):updates.validate(source)
        url=updates.validate('https://updates.example.org/a/latest.json')
        meta=dict(version='0.1.0',file='BabyMind-Setup-0.1.0.exe',size=3,sha256=hashlib.sha256(b'abc').hexdigest())
        with patch.object(updates,'fetch',return_value=b'abd') as get:
            with self.assertRaises(ValueError):updates.artifact(url,'pc',meta)
            get.assert_called_once_with('https://updates.example.org/a/'+meta['file'],3)
        with tempfile.TemporaryDirectory() as folder:
            svc=Mock(demo=False)
            svc.system_status.return_value=dict(epoch=0)
            mgr=updates.Updates(svc)
            mgr.path=Path(folder)/'url.txt'
            with patch.object(updates,'fetch',return_value=b'{}'):
                with self.assertRaises(ValueError):mgr.action(dict(op='check',url=url))
                self.assertFalse(mgr.path.exists())
                with patch.object(updates,'verify',return_value={'pc':meta}):
                    self.assertFalse(mgr.action(dict(op='check',url=url))['items']['pc']['newer'])
                self.assertEqual(mgr.status()['url'],url)
                with self.assertRaises(ValueError):
                    mgr.action(dict(op='install',kind='pc',version=meta['version'],url=url,
                                    sha256=meta['sha256'],confirm=True))
                mgr.action(dict(op='clear'))
                self.assertEqual(mgr.status()['url'],'')
