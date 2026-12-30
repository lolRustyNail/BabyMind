"""One running request per provider, with a bounded MAP token bucket."""
from contextlib import contextmanager
import threading
import time

from .types import AIError


class Limits:
    capacity = 2
    seconds_per_token = 10

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._active = set()
        self._tokens = self.capacity
        self._last = clock()

    @contextmanager
    def slot(self, provider):
        with self._lock:
            if provider in self._active:
                raise AIError('busy')
            self._active.add(provider)
        try:
            yield
        finally:
            with self._lock:
                self._active.discard(provider)

    def consume(self):
        with self._lock:
            now = self.clock()
            elapsed = max(0, now - self._last)
            self._tokens = min(self.capacity, self._tokens + elapsed / self.seconds_per_token)
            self._last = now
            if self._tokens < 1:
                raise AIError('rate_limited')
            self._tokens -= 1
