"""A short-lived physical grant. Persist only hashes of paired PC tokens."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import ssl
import threading
import time


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Pairing:
    def __init__(self, path='paired-pcs.json'):
        self.path=Path(path)
        self.lock=threading.Lock()
        self.nonce=''
        self.until=0
        try:
            keys=json.loads(self.path.read_text())
            self.keys=tuple(k for k in keys if isinstance(k,str) and k.isascii() and len(k)==64)
        except (OSError,ValueError,TypeError):
            self.keys=()

    def start(self,ip,cert='cert.pem'):
        der=ssl.PEM_cert_to_DER_cert(Path(cert).read_text())
        names=ssl._ssl._test_decode_cert(str(cert))['subjectAltName']
        name=next(n for k,n in names if k=='IP Address')
        with self.lock:
            self.nonce=secrets.token_urlsafe(24)
            self.until=time.monotonic()+90
            return '|'.join(('BM1',ip,name,hashlib.sha256(der).hexdigest(),self.nonce))

    def close(self):
        with self.lock:
            self.nonce=''
            self.until=0

    def matches(self,header):
        if not header.startswith('Bearer ') or len(header)!=50:
            return False
        value=digest(header[7:])
        return any(secrets.compare_digest(key,value) for key in self.keys)

    def _save(self,keys):
        temp=self.path.with_suffix('.tmp')
        with open(temp,'w',opener=lambda p,f:os.open(p,f,0o600)) as out:
            json.dump(keys,out)
        temp.replace(self.path)
        self.keys=tuple(keys)

    def revoke(self):
        with self.lock:
            self.nonce=''
            self.until=0
            self._save([])

    def redeem(self,nonce):
        with self.lock:
            if not self.nonce or time.monotonic()>=self.until or not secrets.compare_digest(self.nonce.encode(),nonce):
                return None
            token=secrets.token_urlsafe(32)
            self._save((*self.keys[-7:],digest(token)))
            self.nonce=''
            self.until=0
            return token
