"""Aggregate counters only. No request IDs, account IDs, inputs or outputs."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import threading
import time

from .types import AIError


@dataclass
class Counts:
    requests: int = 0
    success: int = 0
    failed: int = 0
    cancelled: int = 0
    timeouts: int = 0
    totalMs: int = 0
    lastMs: int = 0
    attempts: int = 0
    frames: int = 0
    textChars: int = 0
    bodyBytes: int = 0
    tokens: int = 0

    def dispatched(self, body, preview=None):
        self.attempts += 1
        self.bodyBytes += len(body or b'')
        if preview is not None:
            self.textChars += len(preview.prompt)
            self.frames += len(preview.frames)
        elif body:
            self.textChars += len('ping')


class Usage:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._generation = 0
        self._counts = {}

    def reset(self):
        with self._lock:
            self._generation += 1
            self._counts.clear()

    @contextmanager
    def track(self, provider, task):
        with self._lock:
            generation = self._generation
        start = self.clock()
        entry = Counts(requests=1)
        try:
            yield entry
        except Exception as exc:
            code = exc.code if isinstance(exc, AIError) else ''
            entry.failed = int(code != 'cancelled')
            entry.cancelled = int(code == 'cancelled')
            entry.timeouts = int(code == 'timeout')
            raise
        else:
            entry.success = 1
        finally:
            entry.lastMs = entry.totalMs = max(0, round((self.clock() - start) * 1000))
            with self._lock:
                if generation == self._generation:
                    total = self._counts.setdefault((provider, task), Counts())
                    for key, value in asdict(entry).items():
                        setattr(total, key, value if key == 'lastMs' else getattr(total, key) + value)

    def public(self):
        with self._lock:
            return [dict(provider=p, task=t, averageMs=round(c.totalMs / c.requests), **asdict(c))
                    for (p, t), c in sorted(self._counts.items())]
