"""Local review adapter. A synthetic source can still use the real local model."""
import time

from .types import AIError, LOCAL_TIMEOUT


class _StopSignal:
    def __init__(self, job):
        self.deadline = time.monotonic() + LOCAL_TIMEOUT
        self.job = job

    def is_set(self):
        return self.job.cancel.is_set() or time.monotonic() >= self.deadline

    def check(self):
        self.job.check()
        if time.monotonic() >= self.deadline:
            raise AIError('timeout')


class LocalProvider:
    def __init__(self, analyst=None):
        self.analyst = analyst

    def available(self, device=None):
        if self.analyst is not None:
            return True
        if device and not getattr(device, 'demo', False) and callable(getattr(device, 'review_clip', None)):
            return True
        try:
            from pineacam_app.monitor import vision
            return all((vision.ROOT / rel).is_file() for rel in (
                'runtime/llama-server.exe', 'MiniCPM-V-4_7-1B-Q8_0.gguf', 'mmproj-model-f16.gguf'))
        except (ImportError, OSError):
            return False

    def run(self, job, device, clip_id, raw):
        job.check()
        if not self.available(device):
            raise AIError('provider_unavailable')
        stop = _StopSignal(job)
        try:
            stop.check()
            if self.analyst is not None:
                result = self.analyst(clip_id, raw)
            elif not getattr(device, 'demo', False) and callable(getattr(device, 'review_clip', None)):
                result = device.review_clip(clip_id, raw)
            else:
                from pineacam_app.monitor import vision

                def read(path, *args, **kwargs):
                    if path != 'clip/' + clip_id:
                        raise AIError('invalid_clip')
                    return raw

                result = vision.analyze({'id': clip_id}, read, cover=False, cancel=stop)
        except AIError:
            raise
        except Exception:
            stop.check()
            raise AIError('provider_unavailable') from None
        stop.check()
        if not isinstance(result, dict):
            raise AIError('invalid_response')
        if result.get('error'):
            text = str(result['error'])
            if '另一个片段' in text:
                raise AIError('busy')
            if '片段太短' in text:
                raise AIError('invalid_clip')
            raise AIError('provider_unavailable')
        return result
