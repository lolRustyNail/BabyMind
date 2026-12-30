"""Coordinate provider choice, single-use approvals, cancellation and accounting."""
import hashlib
import secrets
import threading
import time

from .gate import prepare, require_cloud
from .key_store import KeyStore
from .limits import Limits
from .local import LocalProvider
from .map import MapProvider
from .mock import MockProvider
from .settings import Settings, SettingsStore, fields
from .types import (AIError, Job, FRAME_BYTES, FRAME_LIMIT, LOCAL_MODEL, LOCAL_TIMEOUT,
                    MAP_ORIGIN, MAP_TIMEOUT, MAX_SIDE, PREVIEW_TTL, PROMPT_VERSION,
                    REVIEW_SCOPES, TEXT_LIMIT, VISION_MODELS)
from .usage import Usage

FALLBACK = frozenset(('network', 'timeout', 'rate_limited', 'provider_error', 'auth',
                      'model_not_found', 'invalid_response', 'too_large'))


class AIService:
    def __init__(self, *, demo=False, directory=None, env=None, analyst=None,
                 transport=None, clock=time.monotonic):
        self.lock = threading.RLock()
        self.demo = demo
        self.clock = clock
        # A demo must never load a family's real provider, consent or key.
        if demo:
            directory, env = None, {}
        self.store = SettingsStore(directory)
        self.keys = KeyStore(directory, env)
        self.settings = self.store.load()
        self.usage = Usage(clock)
        self.limits = Limits(clock)
        self.local = LocalProvider(analyst)
        self.mock = MockProvider()
        self.map = MapProvider(self.limits, transport, clock)
        self.generation = 0
        self._jobs = {}
        self._preview = None
        self._preview_build = None
        self._connection = None
        self._closed = False

    def _model(self, provider):
        return {'map': self.settings.model, 'local': LOCAL_MODEL, 'mock': 'demo-v1'}[provider]

    def _ensure_open(self):
        if self._closed:
            raise AIError('cancelled')

    def _forget(self):
        self._preview = None
        self._preview_build = None

    def _invalidate(self):
        self.generation += 1
        self._forget()
        self._connection = None
        for job in self._jobs.values():
            job.cancel.set()
        self._jobs.clear()

    def disconnect(self):
        with self.lock:
            self._invalidate()

    def close(self):
        with self.lock:
            self._closed = True
            self._invalidate()
            self.keys.close()

    def _save(self, settings):
        self._ensure_open()
        if settings == self.settings:
            return
        try:
            self.store.save(settings)
        except AIError:
            # Do not keep a revoked permission active if storage is read-only.
            self._invalidate()
            self.settings = Settings()
            raise
        self._invalidate()
        self.settings = settings

    def configure(self, data):
        with self.lock:
            self._save(self.settings.change(data, demo=self.demo))

    def consent(self, data):
        with self.lock:
            self._save(self.settings.consent(data))

    def key(self, data=None):
        with self.lock:
            self._ensure_open()
            if data is None:
                result = self.keys.clear()
            else:
                fields(data, ('key', 'persist'), ('key',))
                result = self.keys.set(data['key'], data.get('persist', False))
            self._invalidate()
            return result

    def status(self, device=None):
        with self.lock:
            self._expire()
            public = self.settings.public()
            key = self.keys.status()
            providers = [dict(id='local', label='本机模型', available=self.local.available(device),
                              requiresUpload=False, simulated=False, model=LOCAL_MODEL),
                         dict(id='map', label='MAP 云端', available=None, requiresUpload=True,
                              simulated=False, model=self.settings.model)]
            if self.demo:
                providers.append(dict(id='mock', label='演示模拟', available=True, simulated=True,
                                      requiresUpload=False, model='demo-v1'))
            public['map'].update(origin=MAP_ORIGIN, candidates=list(VISION_MODELS), **key)
            return dict(public, demo=self.demo, providers=providers, connection=self._connection,
                        policyWarning=self.store.warning, usage=self.usage.public(),
                        limits=dict(frames=FRAME_LIMIT, bytesPerFrame=FRAME_BYTES, maxSide=MAX_SIDE,
                                    textChars=TEXT_LIMIT, previewSeconds=PREVIEW_TTL,
                                    mapSeconds=MAP_TIMEOUT, localSeconds=LOCAL_TIMEOUT,
                                    capacity=self.limits.capacity, refillSeconds=self.limits.seconds_per_token),
                        running=[dict(requestId=j.request_id, task=j.task, provider=j.provider)
                                 for j in self._jobs.values() if not j.cancel.is_set()])

    def _expire(self):
        if self._preview and self.clock() >= self._preview.expires:
            self._preview = None

    def forget_clip(self, cid):
        with self.lock:
            if self._preview and self._preview.clip_id == cid:
                self._preview = None
            if self._preview_build and self._preview_build[0] == cid:
                self._preview_build = None

    def sync_clips(self, ids):
        with self.lock:
            self._expire()
            if self._preview and self._preview.clip_id not in ids:
                self._preview = None
            if self._preview_build and self._preview_build[0] not in ids:
                self._preview_build = None

    def begin_preview(self, cid):
        with self.lock:
            self._ensure_open()
            if self.settings.provider != 'map':
                raise AIError('unsupported')
            require_cloud(self.settings, self.keys, REVIEW_SCOPES)
            if self._preview_build:
                raise AIError('busy')
            self._preview = None
            # A second desktop instance may replace the encrypted key file.
            tag = hashlib.sha256(self.keys.read().encode('ascii')).digest()
            self._preview_build = (cid, self.generation, self.settings.model, tag)
            return self._preview_build

    def abort_preview(self, reservation):
        with self.lock:
            if self._preview_build is reservation:
                self._preview_build = None

    def complete_preview(self, reservation, raw, epoch):
        cid, generation, model, tag = reservation
        preview = prepare(cid, raw, epoch, generation, model, self.clock, tag)
        with self.lock:
            if reservation is not self._preview_build or generation != self.generation:
                raise AIError('preview_expired')
            require_cloud(self.settings, self.keys, REVIEW_SCOPES)
            self._preview_build = None
            self._preview = preview
            return preview.public()

    def _new_job(self, provider, task):
        self._ensure_open()
        if provider not in (('local', 'map', 'mock') if self.demo else ('local', 'map')):
            raise AIError('unsupported')
        job = Job(provider, self._model(provider), self.generation, task)
        self._jobs[job.request_id] = job
        return job

    def begin_review(self, cid, epoch, preview_id=None, allow_fallback=False):
        with self.lock:
            provider = self.settings.provider
            if type(allow_fallback) is not bool:
                raise AIError('invalid')
            preview = None
            if provider == 'map':
                require_cloud(self.settings, self.keys, REVIEW_SCOPES)
                if not preview_id:
                    raise AIError('preview_required')
                preview = self._preview
                if (not isinstance(preview_id, str) or not preview_id.isascii()
                        or not preview or not secrets.compare_digest(preview_id, preview.preview_id)):
                    raise AIError('preview_expired')
                self._preview = None
                if (preview.clip_id != cid or preview.epoch != epoch
                        or preview.generation != self.generation or preview.model != self.settings.model
                        or self.clock() >= preview.expires):
                    raise AIError('preview_expired')
            elif preview_id is not None or allow_fallback:
                raise AIError('preview_expired')
            job = self._new_job(provider, 'clip_review')
            job.preview, job.allow_fallback = preview, allow_fallback
            return job

    def cancel(self, data):
        with self.lock:
            fields(data, ('requestId', 'previewId'))
            if len(data) != 1 or not all(isinstance(v, str) and v for v in data.values()):
                raise AIError('invalid')
            if 'previewId' in data:
                found = self._preview is not None and self._preview.preview_id == data['previewId']
                if found:
                    self._preview = None
            else:
                job = self._jobs.get(data['requestId'])
                found = job is not None
                if job:
                    job.cancel.set()
            return dict(cancelled=found)

    def finish(self, job):
        with self.lock:
            self._jobs.pop(job.request_id, None)
            job.preview = None

    def _gate(self, job, sending):
        with self.lock:
            job.check()
            if (job.generation != self.generation or self._jobs.get(job.request_id) is not job
                    or job.provider != 'map' or job.model != self.settings.model):
                raise AIError('cancelled')
            scopes = REVIEW_SCOPES if job.task == 'clip_review' else frozenset(('text',))
            require_cloud(self.settings, self.keys, scopes)
            if job.task == 'clip_review' and (not job.preview or self.clock() >= job.preview.expires):
                raise AIError('preview_expired')
            key = self.keys.read()
            if job.preview and not secrets.compare_digest(
                    job.preview.credential_tag, hashlib.sha256(key.encode('ascii')).digest()):
                raise AIError('preview_expired')
            return key if sending else None

    def probe(self, task, data, device=None):
        fields(data, ('provider',))
        if task not in ('test', 'models'):
            raise AIError('unsupported')
        with self.lock:
            provider = data.get('provider', self.settings.provider)
            if provider == 'map':
                require_cloud(self.settings, self.keys, frozenset(('text',)))
            job = self._new_job(provider, task)
        started = self.clock()
        try:
            with self.limits.slot(provider), self.usage.track(provider, task) as counts:
                if provider == 'map':
                    result = self.map.run(job, self._gate, counts)
                else:
                    available = provider == 'mock' or self.local.available(device)
                    if task == 'models':
                        result = dict(models=[dict(id=job.model, modalities=['image', 'text'],
                                                   supportsReview=True)] if available else [],
                                      selectedAvailable=available)
                    elif not available:
                        raise AIError('provider_unavailable')
                    else:
                        message = '演示模拟已就绪。' if provider == 'mock' else '已找到本机运行文件，尚未加载模型。'
                        result = dict(ok=True, message=message)
                with self.lock:
                    job.check()
                    result.update(provider=provider, model=job.model, simulated=provider == 'mock',
                                  latencyMs=round((self.clock() - started) * 1000))
                    if task == 'test':
                        self._connection = dict(result)
                    return result
        except AIError as exc:
            with self.lock:
                if job.generation == self.generation and task == 'test' and not job.cancel.is_set():
                    self._connection = dict(provider=provider, model=job.model, ok=False,
                                            error=exc.code, message=exc.message)
            raise
        finally:
            self.finish(job)

    def _execute(self, provider, job, device, cid, raw, clean):
        with self.limits.slot(provider), self.usage.track(provider, 'clip_review') as counts:
            job.check()
            if provider == 'map':
                job.preview.verify(raw, self.clock())
                output = self.map.run(job, self._gate, counts)
            elif provider == 'local':
                output = self.local.run(job, device, cid, raw)
            elif provider == 'mock' and self.demo:
                output = self.mock.run(job, device, cid, raw)
            else:
                raise AIError('unsupported')
            job.check()
            result = clean(output)
            if result.get('error'):
                raise AIError('invalid_response')
            return result, counts

    def review_clip(self, job, device, cid, raw, clean):
        started = self.clock()
        provider = job.provider
        reason = None
        try:
            try:
                result, counts = self._execute(provider, job, device, cid, raw, clean)
            except AIError as exc:
                if provider != 'map' or not job.allow_fallback or exc.code not in FALLBACK:
                    raise
                job.check()
                reason = exc.code
                provider = 'local'
                result, counts = self._execute(provider, job, device, cid, raw, clean)
            job.check()
            result['evidence'] = [dict(index=i, offsetMs=t) for i, t in enumerate(result['offsets'], 1)]
            result['usage'] = dict(tokens=counts.tokens, attempts=counts.attempts,
                                   frames=counts.frames, bodyBytes=counts.bodyBytes)
        except AIError as exc:
            result = dict(error=exc.message, code=exc.code)
        except Exception:
            result = dict(error=AIError('provider_error').message, code='provider_error')
        result.update(provider=provider, model=self._model(provider), model_version=None,
                      simulated=provider == 'mock', synthetic=self.demo, degraded=bool(reason),
                      degraded_reason=reason, prompt_version=PROMPT_VERSION,
                      latency_ms=max(0, round((self.clock() - started) * 1000)))
        return result
