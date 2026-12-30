"""Explicit demonstration results only, never a failure fallback."""
from .types import AIError


class MockProvider:
    def run(self, job, device, clip_id, raw):
        job.check()
        if (job.provider != 'mock' or not getattr(device, 'demo', False)
                or not callable(getattr(device, 'review_clip', None))):
            raise AIError('unsupported')
        result = device.review_clip(clip_id, raw)
        job.check()
        return dict(result, simulated=True, demo=True)
