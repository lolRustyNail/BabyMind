"""The MAP key is write-only from HTTP. Windows persistence is opt-in."""
import ctypes
import os
from pathlib import Path
import re
import sys
from threading import RLock

from .settings import atomic_write
from .types import AIError

ENV_NAME = 'BABYMIND_MAP_KEY'
MAX_KEY_BYTES = 256


def _valid(key):
    return isinstance(key, str) and re.fullmatch(r'[!-~]{1,256}', key) is not None


def _dpapi(data, decrypt=False):
    """With no machine flag, CryptProtectData binds to the current user."""
    if sys.platform != 'win32':
        raise AIError('key_store')
    from ctypes import wintypes as w

    class Blob(ctypes.Structure):
        _fields_ = [('cbData', w.DWORD), ('pbData', ctypes.c_void_p)]

    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    pointer = ctypes.POINTER(Blob)
    fn.argtypes = (pointer, ctypes.c_void_p, pointer, ctypes.c_void_p, ctypes.c_void_p,
                   w.DWORD, pointer)
    fn.restype = w.BOOL
    kernel.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data)
    inp, out = Blob(len(data), ctypes.addressof(buf)), Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN. Never request machine-wide protection.
        if not fn(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
            raise AIError('key_store')
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.memset(buf, 0, len(buf))
        if out.pbData:
            ctypes.memset(out.pbData, 0, out.cbData)
            kernel.LocalFree(out.pbData)


class KeyStore:
    def __init__(self, directory=None, env=None):
        self._env = os.environ if env is None else env
        self._session = ''
        self._lock = RLock()
        self._path = None if directory is None else Path(directory) / 'ai.dpapi'

    @property
    def can_persist(self):
        return self._path is not None and sys.platform == 'win32'

    def _source(self):
        if self._env.get(ENV_NAME):
            return 'env'
        if self._session:
            return 'session'
        if self.can_persist and self._path.is_file():
            return 'dpapi'
        return None

    def status(self):
        with self._lock:
            source = self._source()
            return dict(keySource=source, keyConfigured=source is not None,
                        canPersist=self.can_persist)

    def read(self):
        with self._lock:
            source = self._source()
            if source == 'env':
                key = self._env[ENV_NAME]
            elif source == 'session':
                key = self._session
            elif source == 'dpapi':
                try:
                    with self._path.open('rb') as src:
                        data = src.read(8193)
                    if not data or len(data) > 8192:
                        raise AIError('key_store')
                    key = _dpapi(data, decrypt=True).decode('ascii')
                except (OSError, UnicodeError):
                    raise AIError('key_store') from None
            else:
                raise AIError('no_key')
            if not _valid(key):
                raise AIError('key_store')
            return key

    def set(self, key, persist=False):
        if not _valid(key) or type(persist) is not bool:
            raise AIError('invalid')
        with self._lock:
            if self._env.get(ENV_NAME):
                raise AIError('key_managed')
            if persist:
                if not self.can_persist:
                    raise AIError('key_store')
                try:
                    atomic_write(self._path, _dpapi(key.encode('ascii')))
                except OSError:
                    raise AIError('key_store') from None
                self._session = ''
            else:
                # Switching to session-only must not resurrect an old key on restart.
                self.clear()
                self._session = key
            return self.status()

    def clear(self):
        with self._lock:
            if self._env.get(ENV_NAME):
                raise AIError('key_managed')
            try:
                if self.can_persist:
                    self._path.unlink(missing_ok=True)
            except OSError:
                raise AIError('key_store') from None
            self._session = ''
            return self.status()

    def close(self):
        with self._lock:
            self._session = ''
