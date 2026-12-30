"""The camera owns all family records. Reviews and previews are session-only.

The desktop may persist AI preferences and an optional encrypted credential.
"""
import math
import re
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone

from . import diary, __version__
from .preferences import ConnectionPreferences, lan_address
from .device import Device, verify_camera
from . import alerts
from . import companion
from .intercom import Intercom, volume as audio_volume
from . import events as ev
from . import export
from . import story as st_mod
from .ai.service import AIService
from .ai.types import AIError, PROMPT_VERSION
from .device import DeviceError, care_upgrade_message, connect as connect_device, supports_care, version_tuple

TZ = timezone(timedelta(hours=8))
MAX_AGE_DAYS = 369
CARE_CACHE_TTL = 1.5
CLIP_CACHE_TTL = 120.0
REVIEW_CACHE_TTL = 600.0
MAX_CLIPS = 4
MAX_REVIEWS = 20


def today_str(now=None):
    return datetime.fromtimestamp(time.time() if now is None else now, TZ).date().isoformat()


def day_bounds(date_str):
    if not isinstance(date_str, str) or len(date_str) != 10:
        raise ValueError('date')
    try:
        d = date.fromisoformat(date_str)
    except ValueError:
        raise ValueError('date') from None
    start = int(datetime(d.year, d.month, d.day, tzinfo=TZ).timestamp())
    return start, start + 86400


class Service:
    def __init__(self, device=None, demo=False, connector=None, clock=time.time, analyst=None,
                 monotonic=time.monotonic, ai=None, searcher=None, story=None):
        self.device = device
        self.desktop = None
        self.intercom = Intercom(self)
        self.demo = bool(demo) or bool(getattr(device, 'demo', False))
        self.connection = ConnectionPreferences(self.demo)
        self._connector = connector or connect_device
        self._can_reconnect = not self.demo and (device is None or connector is not None or isinstance(device, Device))
        self._clock = clock
        self._mono = monotonic
        self._searcher = searcher
        self.story = story if story is not None else st_mod.StoryManager(demo=self.demo)
        self.ai = ai if ai is not None else AIService(demo=self.demo, env={}, analyst=analyst,
                                                     clock=monotonic)
        if self.ai.demo != self.demo:
            raise ValueError('AI and device modes must agree')
        self._lock = self.ai.lock
        self._care_cond = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._live_until = 0.0
        self._frame_lock = threading.Lock()
        self._streams = threading.BoundedSemaphore(2)
        self._pose_lock = threading.Lock()
        self._connect_fail_at = -1e9
        self._connect_delay = 0
        self._misses = self._recoveries = 0
        self._lost_at = self._last_recovery = None
        self._timings = {key:deque(maxlen=120) for key in ('pose','frame')}
        self._loop_count = 0
        self._device_epoch = 0
        self._device_write_lock = threading.Lock()
        self._alerts = alerts.AlertCenter()
        self._report_after = 0
        self._setup_lock = threading.Lock()
        self._care_gen = 0
        self._care_writes = 0
        self._care_write_lock = threading.Lock()
        self._care_dirty = False
        self._care_cache = {}
        self._clip_cache = {}
        self._clip_reads = {}
        self._listing_seq = self._listing_applied = 0
        # One lock protects device changes, pending work and both caches.
        # Never hold it during device I/O or inference.
        self._review_lock = self._lock
        self._review_pending = set()
        self._review_results = {}
        self._review_expires = {}
        self._review_running = None
        self._review_job = None
        self._review_profile = self._profile_locked()
        self._search_cancel = None
        self._search_token = None
        self._search_state = {'status': 'idle'}
        self.snapshot = dict(
            mode='demo' if self.demo else 'device', demo=self.demo,
            online=False, connecting=True, error='',
            host=getattr(device, 'host', '') or '', version=None,
            care_supported=False, care_hint='',
            health=None, state=None, image=None, image_at=None, live=False,
            reports=[], care_today=None, care_error=None, updated=None,
            clips=None, clips_error=None,
        )

    # --- lifecycle -----------------------------------------------------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name='host-app-poller', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        self.ai.close()
        with self._lock:
            self._sync_ai_locked()
            self._cancel_search_locked(clear=True)
        with self._lock:
            device, epoch = self.device, self._device_epoch
        self.intercom.retire(device, epoch)
        self._close_watch(device)
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)

    @staticmethod
    def _close_watch(device):
        # Called outside the shared service lock: the transport may have an
        # in-flight bounded read that needs to complete before closing.
        close = getattr(device, 'close_watch', None)
        if close:
            try:
                close()
            except Exception:
                pass

    def _reset_device_caches(self):
        with self._lock:
            self._device_epoch += 1
            self.ai.disconnect()
            self._sync_ai_locked()
            self._clip_cache.clear()
            self._clip_reads.clear()
            self._review_pending.clear()
            self._review_running = None
            self._care_gen += 1
            self._care_cache.clear()
            self._care_dirty = True
            self._review_results.clear()
            self._review_expires.clear()
            self._cancel_search_locked(clear=True)
            self.snapshot.update(clips=None, clips_error=None, reports=[], state=None,
                                 care_today=None, care_error=None, image=None, image_at=None,
                                 health=None, live=False)
            self._care_cond.notify_all()

    def _profile_locked(self):
        s = self.ai.settings
        return self._device_epoch, self.ai.generation, s.provider, s.model, PROMPT_VERSION

    def _clear_running_locked(self):
        if self._review_running is not None:
            for cid in self._review_pending:
                self._finish_clip_locked(cid, self._review_running)
        self._review_pending.clear()
        self._review_running = self._review_job = None

    def _sync_ai_locked(self):
        profile = self._profile_locked()
        if profile != self._review_profile:
            self._review_results.clear()
            self._review_expires.clear()
            self._review_profile = profile
        if self._review_job is not None and self._review_job.cancel.is_set():
            self._clear_running_locked()

    def _check_device_locked(self, device, epoch):
        if device is not self.device or epoch != self._device_epoch:
            raise DeviceError('stale', '相机连接已变化，请刷新后重试。', 409)

    def _begin_clip_locked(self, cid):
        ticket = object()
        self._clip_reads.setdefault(cid, set()).add(ticket)
        return ticket

    def _finish_clip_locked(self, cid, ticket):
        active = self._clip_reads.get(cid)
        if not active or ticket not in active:
            return False
        active.remove(ticket)
        if not active:
            self._clip_reads.pop(cid)
        return True

    def _invalidate_clip_locked(self, cid):
        self.ai.forget_clip(cid)
        self._clip_cache.pop(cid, None)
        self._clip_reads.pop(cid, None)
        self._review_results.pop(cid, None)
        self._review_expires.pop(cid, None)
        if cid in self._review_pending:
            self._review_job.cancel.set()
            self._clear_running_locked()

    def _read_listing(self, device, epoch, *, control=False):
        with self._lock:
            self._check_device_locked(device, epoch)
            self._listing_seq += 1
            seq = self._listing_seq
        raw = device.clips()
        if control and (not isinstance(raw, dict) or type(raw.get('enabled')) is not bool
                        or type(raw.get('pending')) is not int or raw['pending'] < 0):
            raise DeviceError('device', '无法确认录像开关或保存状态，请在相机上核对。', 502)
        listing = ev.normalize_listing(raw)
        with self._lock:
            self._check_device_locked(device, epoch)
            if seq <= self._listing_applied:
                return self.snapshot['clips']
            self._listing_applied = seq
            self._sync_clip_state(listing['items'])
            self.snapshot.update(clips=listing, clips_error=None)
            return listing

    def _sync_clip_state(self, items):
        """Drop cached clip/review data that is expired or no longer listed by the camera."""
        ids = {c.get('id') for c in items if isinstance(c, dict) and isinstance(c.get('id'), str)}
        now = self._mono()
        with self._lock:
            self.ai.sync_clips(ids)
            self._sync_ai_locked()
            for cid in (self._clip_reads.keys() | self._clip_cache.keys() | self._review_results.keys()) - ids:
                self._invalidate_clip_locked(cid)
            for cid in list(self._clip_cache):
                expires, epoch, _ = self._clip_cache[cid]
                if epoch != self._device_epoch or expires <= now:
                    self._clip_cache.pop(cid, None)
            for cid in list(self._review_results):
                expires = self._review_expires.get(cid)
                if expires is None or expires <= now:
                    self._review_results.pop(cid, None)
                    self._review_expires.pop(cid, None)

    def _get_clip_locked(self, clip_id):
        hit = self._clip_cache.get(clip_id)
        if hit is None:
            return None
        expires, epoch, data = hit
        if epoch != self._device_epoch or expires <= self._mono():
            self._clip_cache.pop(clip_id, None)
            return None
        self._clip_cache[clip_id] = self._clip_cache.pop(clip_id)
        return data

    def _put_clip_locked(self, clip_id, data):
        self._clip_cache.pop(clip_id, None)
        while len(self._clip_cache) >= MAX_CLIPS:
            self._clip_cache.pop(next(iter(self._clip_cache)))
        self._clip_cache[clip_id] = (self._mono() + CLIP_CACHE_TTL, self._device_epoch, data)

    def _put_review_locked(self, clip_id, result):
        self._review_results.pop(clip_id, None)
        self._review_expires.pop(clip_id, None)
        self._review_results[clip_id] = result
        ttl = 15.0 if result.get('error') else REVIEW_CACHE_TTL
        self._review_expires[clip_id] = self._mono() + ttl
        while len(self._review_results) > MAX_REVIEWS:
            old = next(iter(self._review_results))
            self._review_results.pop(old, None)
            self._review_expires.pop(old, None)

    def _store_review(self, clip_id, result):
        with self._review_lock:
            self._sync_ai_locked()
            self._put_review_locked(clip_id, result)

    def _get_review_locked(self, clip_id):
        result = self._review_results.get(clip_id)
        if result is None:
            return None
        expires = self._review_expires.get(clip_id)
        if expires is None or expires <= self._mono():
            self._review_results.pop(clip_id, None)
            self._review_expires.pop(clip_id, None)
            return None
        self._review_results[clip_id] = self._review_results.pop(clip_id)
        return result

    def _wants_live(self):
        return self._mono() < self._live_until and not self._parked()

    def _parked(self):
        desktop = self.desktop
        return desktop is not None and desktop.parked

    def _loop(self):
        while not self._stop.is_set():
            begin = time.monotonic()
            try:
                self.poll_once()
            except Exception as exc:  # keep the poller alive; report a generic message
                with self._lock:
                    if self.snapshot['online']:
                        self._reset_device_caches()
                    self.snapshot.update(online=False, connecting=False,
                                         error='本机服务读取相机数据时出错：' + type(exc).__name__,
                                         updated=self._clock())
                self._observe_alerts()
            interval = 1.2 if self._wants_live() else 2.0
            self._wake.wait(max(0.1, interval - (time.monotonic() - begin)))
            self._wake.clear()

    # --- polling -------------------------------------------------------
    def poll_once(self):
        if self._poll_once() is not False:
            self._observe_alerts()

    def _observe_alerts(self):
        with self._lock:
            ring = self._alerts.observe(self.snapshot, self._clock(), self._mono())
        if ring and not self.demo:
            alerts.chime()

    def _poll_once(self):
        with self._lock:
            device, epoch = self.device, self._device_epoch
            if device is None:
                if self._mono() - self._connect_fail_at < self._connect_delay:
                    return False
                self.snapshot.update(connecting=True, error='正在连接松果 CAM…', updated=self._clock())
        if device is None:
            try:
                device = self._connector()
            except Exception as exc:
                with self._lock:
                    if epoch != self._device_epoch:
                        return False
                    self._connect_fail_at = self._mono()
                    self._connect_delay = min(15,max(2,self._connect_delay*2))
                    self.snapshot.update(online=False, connecting=False,
                                         error=exc.message if isinstance(exc, DeviceError) else
                                         '连接松果 CAM 失败，请确认相机与电脑在同一局域网。',
                                         updated=self._clock())
                return
            with self._lock:
                discard = epoch != self._device_epoch or self._stop.is_set()
                if not discard:
                    self.device = device
                    self._reset_device_caches()
                    epoch = self._device_epoch
                    self._loop_count = 0
                    self.snapshot.update(host=getattr(device, 'host', '') or '')
            if discard:
                self._close_watch(device)
                return False
        self._loop_count += 1
        want_live = self._wants_live()
        try:
            health = device.health()
            if not isinstance(health, dict):
                raise DeviceError('device', '相机返回了无法识别的状态数据。', 502)
            state = device.live() if want_live else device.state()
            if not isinstance(state, dict):
                raise DeviceError('device', '相机返回了无法识别的状态数据。', 502)
        except Exception as exc:
            with self._lock:
                if device is not self.device or epoch != self._device_epoch:
                    return False
                if self.snapshot['online']:
                    self._lost_at = self._mono()
                    self._reset_device_caches()
                    self._live_until = 0
                self._misses += 1
                if self._can_reconnect and self._misses >= 2:
                    # Re-read the paired identity, certificate and token. Never replay commands.
                    self.device = None
                    self._connect_fail_at = self._mono()
                    self._connect_delay = min(15,max(2,self._connect_delay*2))
                self.snapshot.update(online=False, connecting=False,
                                     error=exc.message if isinstance(exc, DeviceError) else
                                     '相机返回的状态数据无法识别。',
                                     live=False, updated=self._clock())
            self.intercom.retire(device, epoch)
            self._close_watch(device)
            return
        version = health.get('version') or ''
        care_ok = supports_care(version)
        due = self._loop_count == 1 or self._loop_count % 5 == 0 or self._misses > 0
        with self._lock:
            if device is not self.device or epoch != self._device_epoch:
                return False
            prev = self.snapshot
            care_snapshot_gen = self._care_gen
            reports, care_today, care_error, dirty = (
                prev['reports'], prev['care_today'], prev['care_error'], self._care_dirty)
            clips, clips_error = prev['clips'], prev['clips_error']
        if due:
            try:
                rows = device.reports()
                if isinstance(rows, list):
                    reports = [r for r in rows if isinstance(r, dict)][:7]
            except DeviceError:
                pass
        if (due or clips is None or clips_error) and hasattr(device, 'clips'):
            try:
                self._read_listing(device, epoch)
                clips_error = None
            except DeviceError as exc:
                clips_error = dict(code=exc.code, message=exc.message)
            except (ValueError, TypeError):
                clips_error = dict(code='device', message='相机返回的录像列表无法识别。')
            if clips_error:
                with self._lock:
                    if device is self.device and epoch == self._device_epoch:
                        self.snapshot.update(clips_error=clips_error)
        if care_ok:
            if due or dirty or care_today is None or care_error:
                with self._lock:
                    skip_care = self._care_writes > 0
                    gen_before = self._care_gen
                if not skip_care:
                    try:
                        today = today_str(self._clock())
                        end = day_bounds(today)[0] + 43200
                        summary = device.care_summary(end, 1)
                        profiles = device.care_profiles()
                        days = summary.get('days') if isinstance(summary, dict) else None
                        candidate = dict(
                            date=today,
                            summary=days[0] if isinstance(days, list) and days else {},
                            last_feed=summary.get('last_feed') if isinstance(summary, dict) else None,
                            profiles=profiles)
                    except DeviceError as exc:
                        with self._lock:
                            if self._care_gen == gen_before and self._care_writes == 0:
                                care_error = dict(code=exc.code, message=exc.message)
                                if exc.code == 'upgrade':
                                    care_today = None
                    else:
                        with self._lock:
                            if self._care_gen == gen_before and self._care_writes == 0:
                                care_snapshot_gen = gen_before
                                care_today = candidate
                                care_error = None
                                dirty = False
        else:
            care_today = None
            care_error = None
        image = self.snapshot['image']
        image_at = self.snapshot['image_at']
        clean = dict(state)
        jpg = clean.pop('jpg', None)
        if isinstance(jpg, str) and jpg:
            image = 'data:image/jpeg;base64,' + jpg
            image_at = int(self._clock())
        hint = '' if care_ok else care_upgrade_message(version)
        with self._lock:
            if device is not self.device or epoch != self._device_epoch:
                return False
            if self._lost_at is not None and self._misses >= 2:
                self._recoveries += 1
                self._last_recovery = round(self._mono()-self._lost_at,1)
            self._lost_at = None
            self._misses = self._connect_delay = 0
            if self._care_writes or self._care_gen != care_snapshot_gen:
                care_today, care_error = self.snapshot['care_today'], self.snapshot['care_error']
            elif care_ok and not dirty:
                self._care_dirty = False
            if self._parked():
                image = image_at = None
                want_live = False
            self.snapshot.update(
                online=True, connecting=False, error='',
                host=getattr(device, 'host', '') or self.snapshot['host'],
                version=version, care_supported=care_ok, care_hint=hint,
                health=health, state=clean, image=image, image_at=image_at,
                live=want_live and isinstance(jpg, str) and bool(jpg),
                reports=reports, care_today=care_today, care_error=care_error,
                updated=self._clock())

    # --- PC device controls and session alerts ---------------------------
    def device_status(self):
        """Only metadata, even while another page is showing live images."""
        with self._lock:
            snap = self.snapshot
            data = {k: snap[k] for k in ('mode', 'online', 'connecting', 'host', 'error',
                                         'updated', 'version', 'care_supported')}
            state = snap['state'] or {}
            obs = state.get('obs') or {}
            if not isinstance(obs, dict):
                obs = {}
            health = snap['health'] or {}
            clips = snap['clips'] if not snap['clips_error'] else None
            desktop = self.desktop
            data.update(desktop=desktop.status() if desktop else {'available': False},
                        epoch=self._device_epoch, roi=state.get('roi'), view=obs.get('view'),
                        audio=obs.get('audio'), audio_error=obs.get('audio_error'), audio_model=obs.get('audio_model'),
                        fps=health.get('fps'), age=health.get('age'),
                        recording=None if clips is None else dict(
                            enabled=clips['enabled'], pending=clips['pending'],
                            error=clips['error'], count=len(clips['items'])),
                        alerts=self._alerts.status(self._mono()))
            return data

    def _link_status_locked(self, now):
        stats = {}
        for key, samples in self._timings.items():
            values = sorted(ms for at,ms in samples if now-at <= 300)
            if values:
                stats[key] = dict(count=len(values), median=values[len(values)//2],
                                  p95=values[(len(values)*95-1)//100])
        return dict(recoveries=self._recoveries,last_recovery=self._last_recovery,
                    retry_in=max(0,round(self._connect_fail_at+self._connect_delay-now)),
                    timings=stats)

    def _watch_read(self, device, epoch, key, read):
        start = self._mono()
        value = read()
        end = self._mono()
        with self._lock:
            self._check_device_locked(device,epoch)
            self._timings[key].append((end,round((end-start)*1000)))
        return value

    def system_status(self):
        """Local readiness only. No camera probes, AI requests or media reads."""
        with self._lock:
            state = self.snapshot
            ai = self.ai.status(self.device)
            self._sync_ai_locked()
            now = self._mono()
            return dict(version=__version__, demo=self.demo, epoch=self._device_epoch,
                        link=self._link_status_locked(now),
                        online=state['online'], connecting=state['connecting'], error=state['error'],
                        host=state['host'], camera=state['version'], address=self.connection.status(),
                        care=state['care_supported'],
                        audio=self.demo or version_tuple(state['version']) >= (0,3,9),
                        desktop=bool(self.desktop and self.desktop.status()['available']),
                        local=ai['providers'][0]['available'], provider=ai['active'],
                        cloud=ai['cloudEnabled'], key=ai['map']['keyConfigured'],
                        voice=self.story.voxcpm_available(),
                        clips=sum(exp > now for exp, _, _ in self._clip_cache.values()),
                        reviews=sum(exp > now for exp in self._review_expires.values()))

    def setup_camera(self, data):
        if (not isinstance(data, dict) or set(data) not in ({'ip','expected','epoch','confirm'}, {'code','expected','epoch','confirm'},
                {'ip','expected','epoch','confirm','admin'})
                or data['confirm'] is not True or type(data['epoch']) is not int):
            raise ValueError('setup')
        qr = 'code' in data
        if qr and self.demo:
            raise ValueError('演示模式不能配对真实设备。')
        ip = '' if qr else lan_address(data['ip'])
        if not self._setup_lock.acquire(blocking=False):
            raise DeviceError('busy', '相机正在校验，请稍候。', 409)
        candidate = old = None
        adopted = False
        try:
            with self._lock:
                old, epoch = self.device, data['epoch']
                self._check_device_locked(old, epoch)
                address = self.connection.status()
                if address['override'] or address['warning'] or data['expected'] != address['ip']:
                    raise DeviceError('config', '当前地址已变化或由外部管理，请检查系统设置。', 409)
            # Do not hold service locks during SSH and HTTPS checks.
            extra = {}
            if qr:
                from .pairing import pair
                candidate, extra['credential'] = pair(data['code'])
                ip = candidate.host
            elif 'admin' in data:
                if (self.demo or data['admin'] is not True or not address.get('qr') or not address.get('ssh')):
                    raise ValueError('未满足管理员验证条件。')
                candidate = verify_camera(ip, admin=True)
                extra['admin'] = True
            else:
                candidate = old if self.demo else verify_camera(ip)
            with self._device_write_lock, self._care_write_lock, self._lock:
                self._check_device_locked(old, epoch)
                self.connection.save(ip, data['expected'], verified_host=None if self.demo else candidate.host, **extra)
                if not self.demo:
                    self._report_after = self._alerts.sequence
                    self._reset_link_locked()
                    self.device = candidate
                    self._live_until = 0
                    self._reset_device_caches()
                    self.snapshot.update(online=False, connecting=True, error='', host=candidate.host,
                                         version=candidate.version, care_supported=False, care_hint='')
                    self._loop_count = 0
                    adopted = True
                    self._wake.set()
            return self.system_status()
        finally:
            # A candidate rejected by epoch/config validation must not keep
            # an idle TLS socket. The former source is retired on handoff.
            if not self.demo:
                if adopted:
                    self.intercom.retire(old, epoch)
                    if old is not candidate:
                        self._close_watch(old)
                elif not adopted and candidate is not old:
                    self._close_watch(candidate)
            self._setup_lock.release()

    def _reset_link_locked(self):
        self._misses = self._connect_delay = self._recoveries = 0
        self._lost_at = self._last_recovery = None
        self._connect_fail_at = -1e9
        for samples in self._timings.values():
            samples.clear()
        self._alerts.reset_source()

    def system_action(self, data):
        op = data.get('op')
        fields = {'op', 'epoch', 'confirm'}
        if op == 'address':
            fields.update(('ip', 'expected'))
        if (op not in ('address','reconnect','clear') or set(data) != fields
                or data['confirm'] is not True or type(data['epoch']) is not int):
            raise ValueError('请先确认操作。')
        retired = None
        with self._device_write_lock, self._care_write_lock, self._lock:
            self._check_device_locked(self.device,data['epoch'])
            if op == 'clear':
                self.ai.disconnect()
                self._sync_ai_locked()
                self._cancel_search_locked(clear=True)
                self._clip_reads.clear()
                self._clip_cache.clear()
            else:
                if op == 'address':
                    self.connection.save(data['ip'], data['expected'])
                    if not self.demo:
                        self._report_after = self._alerts.sequence
                        self._reset_link_locked()
                if not self.demo:
                    retired = self.device
                    self.device = None
                    self._live_until = 0
                    self._reset_device_caches()
                    self.snapshot.update(online=False,connecting=True,error='',host='',version=None,
                                         care_supported=False,care_hint='')
                self._connect_fail_at = -1e9
                self._loop_count = 0
                self._wake.set()
        if retired is not None:
            self.intercom.retire(retired, data['epoch'])
            self._close_watch(retired)
        return self.system_status()

    def desktop_action(self, data):
        code, enabled = companion.validate_action(data)
        desktop = self.desktop
        if not desktop or not desktop.status()['available']:
            raise DeviceError('unavailable', '请在 Windows 独立窗口中使用桌面看护。', 409)
        desktop.command(code, enabled)
        if data['op'] == 'hide':
            with self._lock:
                self._live_until = 0
                self.snapshot.update(image=None, image_at=None, live=False)
        return self.device_status()

    def alert_action(self, data):
        with self._lock:
            ring = self._alerts.change(data, self._clock(), self._mono())
        if ring:
            alerts.chime()
        return self.device_status()

    @staticmethod
    def _valid_box(box):
        return (isinstance(box, list) and len(box) == 4
                and all(type(n) is int and 0 <= n <= 640 for n in box)
                and min(box[2] - box[0], box[3] - box[1]) >= 80)

    def device_action(self, data):
        op = data.get('op')
        if op == 'refresh' and len(data) == 1:
            with self._lock:
                self._connect_fail_at = -1e9
                self._loop_count = 0
            self._wake.set()
            return self.device_status()
        fields = {'op', 'epoch', 'expected', 'confirm'}
        if op == 'roi':
            fields.add('box')
            if not all(self._valid_box(data.get(k)) for k in ('box', 'expected')):
                raise ValueError('看护框每边至少 80 像素，坐标范围为 0 到 640。')
        elif op not in ('on', 'off', 'mark') or type(data.get('expected')) is not bool:
            raise ValueError('record')
        if set(data) != fields or data['confirm'] is not True or type(data['epoch']) is not int:
            raise ValueError('confirm')
        epoch = data['epoch']
        with self._device_write_lock:
            with self._lock:
                device, _ = self._online()
                self._check_device_locked(device, epoch)
            if op == 'roi':
                state = device.state()
                recalibrate = data['box'] == data['expected']
                if recalibrate and (state.get('obs') or {}).get('view') != 'shift':
                    raise DeviceError('stale', '取景状态已变化，请刷新核对。', 409)
                if state.get('roi') != data['expected'] or state.get('age', 0) > 3:
                    self._wake.set()
                    raise DeviceError('stale', '看护框已更改或识别数据延迟，请刷新后重试。', 409)
                with self._lock:
                    self._check_device_locked(device, epoch)
                device.save_region(data['box'])
                # /roi returns 204 before the recognition loop adopts its new box.
                for _ in range(8):
                    time.sleep(.12)
                    updated = device.state()
                    if recalibrate and (updated.get('obs') or {}).get('view') not in ('ok','unknown'):
                        continue
                    if updated.get('roi') == data['box']:
                        with self._lock:
                            self._check_device_locked(device, epoch)
                            if recalibrate:
                                self.snapshot['state'] = updated
                            else:
                                self.snapshot['state'] = dict(self.snapshot['state'], roi=data['box'].copy())
                        break
                else:
                    self._wake.set()
                    raise DeviceError('stale', '设置已发送，识别端暂未确认，请刷新核对。', 409)
            else:
                listing = self._read_listing(device, epoch, control=True)
                if listing['enabled'] != data['expected'] or listing['enabled'] != (op != 'on'):
                    raise DeviceError('stale', '录像状态已变化，请核对后重试。', 409)
                if op == 'off' and listing['pending']:
                    raise DeviceError('busy', '还有片段正在保存，请稍后再关闭。', 409)
                with self._lock:
                    self._check_device_locked(device, epoch)
                device.record_control(op)
                listing = self._read_listing(device, epoch, control=True)
                if listing['enabled'] != (op != 'off'):
                    raise DeviceError('stale', '相机尚未确认录像状态，请刷新核对。', 409)
            self._wake.set()
            return self.device_status()

    # --- reads for the UI ------------------------------------------------
    def pose(self):
        """Read only the selected subject from /state. Never arm JPEG capture."""
        if self._parked():
            return {'status': 'paused'}
        if not self._pose_lock.acquire(blocking=False):
            return {'status': 'busy'}
        try:
            with self._lock:
                device, _ = self._online()
                epoch = self._device_epoch
            state = self._watch_read(device, epoch, 'pose', getattr(device, 'pose_state', device.state))
            with self._lock:
                self._check_device_locked(device, epoch)
                if self._parked():
                    return {'status': 'paused'}
        finally:
            self._pose_lock.release()
        def answer(status):
            return dict(status=status, epoch=epoch)
        if not isinstance(state, dict):
            return answer('unavailable')
        obs = state.get('obs')
        if not isinstance(obs, dict):
            return answer('unavailable')
        age, tick = state.get('age'), state.get('tick')
        if (type(age) not in (int, float) or not 0 <= age < .8 or
                type(tick) not in (int, float) or not 0 <= tick < 1e15):
            return answer('stale')
        track = obs.get('track')
        if obs.get('view') in ('dark', 'flat', 'frozen', 'shift'):
            return answer(obs['view'])
        if track == 'blocked':
            return answer('blocked')
        if not state.get('inside') or track not in ('single', 'retained'):
            return answer(track if track in ('outside', 'empty', 'ambiguous', 'acquiring', 'changed')
                          else 'unclear')
        raw = state.get('points')
        if not isinstance(raw, list) or len(raw) != 17:
            return answer('unavailable')
        points = [[round(v, 1) for v in p] if isinstance(p, list) and len(p) == 2 and
                  all(type(v) in (int, float) and 0 <= v < 640 for v in p) else None for p in raw]
        if (not points[5] or not points[6] or
                sum((x-y)**2 for x,y in zip(points[5],points[6])) < 35**2 or
                not any(points[i] for i in (0,1,2,11,12))):
            return answer('unclear')
        return dict(status='ok', points=points, tick=tick, age=age, demo=self.demo, epoch=epoch,
                    retained=track == 'retained', back=obs.get('posture') == 'back')

    def video_frames(self):
        if not self._streams.acquire(blocking=False):
            raise DeviceError('busy','连续视频连接已满。',409)
        source=None
        try:
            with self._lock:
                device, _ = self._online()
                epoch=self._device_epoch
            source=None if self.demo else device.video_frames()
            offset=None
            while not self._stop.is_set() and not self._parked():
                frame=device.live() if self.demo else next(source,None)
                if frame is None:return
                with self._lock:
                    self._check_device_locked(device,epoch)
                    if self._parked() or not self.snapshot['online']:return
                if self.demo:
                    frame=dict(frame,tick=time.monotonic(),age=0)
                tick,age=frame.get('tick'),frame.get('age')
                if not all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in (age,tick)):
                    return
                # Account for a slow downstream reader using the best observed
                # difference between the two monotonic clocks on this stream.
                delta=time.monotonic()-tick
                offset=min(delta-age,offset) if offset is not None else delta-age
                frame['age']=max(age,delta-offset)
                if frame['age']>=1:return
                out=self._display_frame(frame,epoch)
                if not out['image']:return
                yield out
                if self.demo:self._stop.wait(.12)
        finally:
            self._streams.release()
            if source is not None:source.close()

    def _display_frame(self,frame,epoch):
        if not isinstance(frame, dict):
            raise DeviceError('device', '相机画面格式异常。', 502)
        jpg = frame.get('jpg')
        age = frame.get('age', 0)
        if not isinstance(jpg, str) or not jpg or type(age) not in (float, int) or not 0 <= age < 1:
            return dict(image=None, epoch=epoch)
        return dict(image='data:image/jpeg;base64,' + jpg,
                    tick=frame.get('tick'), age=age, epoch=epoch,
                    image_at=frame.get('now') or int(self._clock()),
                    poses=frame.get('poses'), roi=frame.get('roi'), demo=self.demo)

    def preview_frame(self):
        """One demand-driven /live read. Never mix a cached photo with newer joints."""
        if self._parked():
            return {'image': None}
        if not self._frame_lock.acquire(blocking=False):
            return {'image': None}
        try:
            with self._lock:
                device, _ = self._online()
                epoch = self._device_epoch
            frame = self._watch_read(device, epoch, 'frame', getattr(device, 'preview', device.live))
            with self._lock:
                self._check_device_locked(device, epoch)
                if self._parked():
                    return {'image': None}
            return self._display_frame(frame,epoch)
        finally:
            self._frame_lock.release()

    def overview(self, live=False):
        if live and not self._parked():
            with self._lock:
                self._live_until = self._mono() + 6.0
            self._wake.set()
        with self._lock:
            out = dict(self.snapshot, epoch=self._device_epoch)
        out['time'] = int(self._clock())
        out['today'] = today_str(self._clock())
        out['recent_clips'] = self._decorate_clips((out.get('clips') or {}).get('items', [])[:3])
        return out

    def care_day(self, date_str=None):
        now = self._clock()
        today = today_str(now)
        if not date_str:
            date_str = today
        start, end = day_bounds(date_str)
        today_start, _ = day_bounds(today)
        if start > today_start or start < today_start - MAX_AGE_DAYS * 86400:
            raise ValueError('date')
        with self._lock:
            device, epoch = self.device, self._device_epoch
            snap = self.snapshot
            online, connecting, error = snap['online'], snap['connecting'], snap['error']
        if device is None:
            message = error if not connecting and error else (
                '正在连接松果 CAM，请稍后再试。' if connecting else '未连接到松果 CAM，请确认相机已开机并打开宝宝看护应用。')
            raise DeviceError('offline', message, 503)
        if not online and not connecting:
            raise DeviceError('offline', error or '未连接到松果 CAM，请确认相机已开机并打开宝宝看护应用。', 503)
        with self._lock:
            self._check_device_locked(device, epoch)
            hit = self._care_cache.get(date_str)
            if (hit and hit[0] == self._care_gen and hit[1] > self._mono()
                    and self._care_writes == 0):
                return hit[2]
        if getattr(device, 'version', None) is None:
            device.health()
        device.ensure_care()
        deadline = self._mono() + 7.0
        for _ in range(3):
            with self._care_cond:
                if self._care_writes and not self._care_cond.wait_for(
                        lambda: not self._care_writes or epoch != self._device_epoch,
                        timeout=max(0, deadline - self._mono())):
                    break
                self._check_device_locked(device, epoch)
                gen_before = self._care_gen
            records = device.care_records(start, end)
            summary = device.care_summary(start + 43200, 1)
            profiles = device.care_profiles()
            days = summary.get('days') if isinstance(summary, dict) else None
            bundle = dict(
                date=date_str, today=today,
                records=[r for r in (records.get('items') or []) if isinstance(r, dict)],
                summary=days[0] if isinstance(days, list) and days else {},
                last_feed=summary.get('last_feed') if isinstance(summary, dict) else None,
                profiles=profiles, now=int(now), supported=True)
            with self._lock:
                self._check_device_locked(device, epoch)
                if self._care_gen == gen_before and self._care_writes == 0:
                    self._care_cache[date_str] = (gen_before, self._mono() + CARE_CACHE_TTL, bundle)
                    return bundle
        raise DeviceError('busy', '照护记录正在更新，请稍后刷新。', 409)

    def care_action(self, payload):
        if not isinstance(payload, dict):
            raise ValueError('body')
        if payload.get('op') not in ('add', 'update', 'delete', 'profile', 'select'):
            raise ValueError('op')
        with self._lock:
            device, epoch = self.device, self._device_epoch
        if device is None:
            raise DeviceError('offline', '未连接到松果 CAM，请稍后再试。', 503)
        if getattr(device, 'version', None) is None:
            device.health()
        device.ensure_care()
        with self._care_write_lock:
            with self._lock:
                self._check_device_locked(device, epoch)
                self._care_gen += 1
                self._care_writes += 1
                self._care_cache.clear()
                self._care_dirty = True
            try:
                result = device.care_post(payload)
            finally:
                with self._lock:
                    self._care_writes -= 1
                    self._care_gen += 1
                    self._care_cache.clear()
                    self._care_dirty = True
                    self._care_cond.notify_all()
                self._wake.set()
        out = dict(result) if isinstance(result, dict) else {}
        out['ok'] = True
        return out

    # --- event center (camera clips, recent events and session-only AI review) ---
    def _online(self):
        with self._lock:
            device, snap = self.device, self.snapshot
            online, connecting = snap['online'], snap['connecting']
            error = snap['error']
            snap = dict(snap)
        if device is None:
            raise DeviceError('offline', '未连接到松果 CAM，请确认相机已开机并打开宝宝看护应用。', 503)
        if connecting or not online:
            message = error if not connecting and error else '正在连接松果 CAM，请稍后再试。'
            raise DeviceError('offline', message, 503)
        return device, snap

    @staticmethod
    def _clip_id(clip_id):
        if not isinstance(clip_id, str) or not re.fullmatch(r'[0-9a-f]{16}', clip_id):
            raise ValueError('clip')
        return clip_id

    @staticmethod
    def _decorate_clips(items):
        out = []
        for item in items:
            why = item.get('why') or []
            level = ev.clip_level(why)
            out.append(dict(item, reasons=ev.reasons_for(why), labels=ev.clip_labels(why),
                            level=level, level_name=ev.level_name(level)))
        return out

    @staticmethod
    def _recent_list(state):
        rows = state.get('recent') if isinstance(state, dict) else []
        out = []
        if not isinstance(rows, list):
            return out
        for row in rows:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                ts, kind = row[0], row[1]
            elif isinstance(row, dict):
                ts, kind = row.get('ts'), row.get('kind')
            else:
                continue
            if isinstance(ts, (int, float)) and not isinstance(ts, bool) and isinstance(kind, str):
                out.append(dict(ts=int(ts), kind=kind, label=ev.kind_label(kind), level=ev.kind_level(kind)))
        out.sort(key=lambda r: -r['ts'])
        return out[:80]

    def _ai_flag(self, clip_id):
        with self._review_lock:
            self._sync_ai_locked()
            if clip_id in self._review_pending:
                return 'pending'
            result = self._get_review_locked(clip_id)
        if not result:
            return None
        if isinstance(result.get('error'), str):
            return 'error'
        face = result.get('face') if isinstance(result.get('face'), dict) else {}
        return face.get('status') or 'done'

    def event_center(self):
        with self._lock:
            device, snap = self._online()
            epoch = self._device_epoch
        try:
            listing = self._read_listing(device, epoch)
        except DeviceError:
            raise
        except (ValueError, TypeError):
            raise DeviceError('device', '相机返回的录像列表无法识别。', 502) from None
        state = snap.get('state') if isinstance(snap.get('state'), dict) else {}
        today_map = state.get('today') if isinstance(state.get('today'), dict) else {}
        counts = []
        for kind, value in today_map.items():
            if (isinstance(kind, str) and isinstance(value, (int, float)) and not isinstance(value, bool)
                    and value > 0):
                counts.append(dict(kind=kind, label=ev.kind_label(kind), count=int(value)))
        counts.sort(key=lambda c: (-c['count'], c['kind']))
        clips = [dict(c, ai=self._ai_flag(c['id'])) for c in self._decorate_clips(listing['items'])]
        now = int(self._clock())
        recent = self._recent_list(state)
        reports = snap.get('reports') if isinstance(snap.get('reports'), list) else []
        return dict(
            now=now, time=now, today=today_str(now),
            mode=snap.get('mode', 'device'), demo=bool(snap.get('demo')),
            online=True, connecting=False, error='',
            host=snap.get('host') or '', version=snap.get('version'),
            care_supported=bool(snap.get('care_supported')),
            care_hint=snap.get('care_hint') or '',
            clips=dict(listing, items=clips),
            clips_error=None,
            recent=recent, today_counts=counts,
            reports=[r for r in reports if isinstance(r, dict)][:7],
        )

    def event_clip(self, clip_id):
        clip_id = self._clip_id(clip_id)
        with self._lock:
            device, _ = self._online()
            epoch = self._device_epoch
            cached = self._get_clip_locked(clip_id)
            if cached is not None:
                return dict(cached, ai=self._ai_flag(clip_id))
            ticket = self._begin_clip_locked(clip_id)
        try:
            raw = device.clip(clip_id)
            try:
                meta, frames = ev.parse_clip(raw)
                if meta['id'] != clip_id:
                    raise ValueError('id')
            except ValueError:
                raise DeviceError('device', '录像片段数据不完整，无法回放。', 502) from None
            why = meta['why']
            level = ev.clip_level(why)
            cached = dict(id=meta['id'], ts=meta['ts'], why=why, reasons=ev.reasons_for(why),
                          labels=ev.clip_labels(why), level=level, level_name=ev.level_name(level),
                          first=meta['first'], last=meta['last'], count=meta['count'],
                          duration_ms=meta['last'] - meta['first'], frames=frames)
        except Exception as exc:
            with self._lock:
                if self._finish_clip_locked(clip_id, ticket) and getattr(exc, 'code', '') == 'not_found':
                    self._invalidate_clip_locked(clip_id)
            raise
        with self._lock:
            self._check_device_locked(device, epoch)
            if not self._finish_clip_locked(clip_id, ticket):
                raise DeviceError('not_found', '录像片段已移除，请刷新列表。', 404)
            self._put_clip_locked(clip_id, cached)
            return dict(cached, ai=self._ai_flag(clip_id))

    @staticmethod
    def _clean_review(result):
        def bad():
            return {'error': '本机模型返回了无法识别的结果，请稍后重试。'}
        if not isinstance(result, dict):
            return bad()
        if result.get('error'):
            return {'error': str(result['error'])[:200]}
        notes, offsets, face = result.get('notes'), result.get('offsets'), result.get('face')
        if not (isinstance(notes, list) and notes and all(isinstance(n, str) for n in notes)):
            return bad()
        if not (isinstance(offsets, list) and len(offsets) == len(notes)
                and all(type(o) is int for o in offsets)):
            return bad()
        highlight = result.get('highlight')
        if type(highlight) is not int or not 0 <= highlight < len(notes):
            highlight = None
        out = dict(notes=[n[:240] for n in notes], offsets=offsets,
                   summary=str(result.get('summary') or '')[:800], highlight=highlight)
        if isinstance(face, dict):
            states = face.get('states') if isinstance(face.get('states'), list) else []
            states = [s if s in ('U', 'V', 'B', 'E') else 'E' for s in states][:len(notes)]
            states += ['E'] * (len(notes) - len(states))
            focus = face.get('focus')
            if type(focus) is not int or not 0 <= focus < len(notes):
                focus = None
            status = face.get('status')
            if status not in ('candidate', 'isolated', 'uncertain', 'visible', 'incomplete'):
                status = 'incomplete'
            out['face'] = dict(status=status, states=states, focus=focus)
        if result.get('demo'):
            out['demo'] = True
        return out

    def review_preview(self, clip_id):
        cid = self._clip_id(clip_id)
        with self._lock:
            device, _ = self._online()
            epoch = self._device_epoch
            reservation = self.ai.begin_preview(cid)
            ticket = self._begin_clip_locked(cid)
        try:
            raw = device.clip(cid)
            return self.ai.complete_preview(reservation, raw, epoch)
        except DeviceError as exc:
            with self._lock:
                if exc.code == 'not_found' and ticket in self._clip_reads.get(cid, ()):
                    self._invalidate_clip_locked(cid)
            raise
        finally:
            with self._lock:
                self.ai.abort_preview(reservation)
                self._finish_clip_locked(cid, ticket)

    def clip_review(self, clip_id, start=False, preview_id=None, allow_fallback=False):
        clip_id = self._clip_id(clip_id)
        with self._lock:
            self._sync_ai_locked()
            done = self._get_review_locked(clip_id)
            refresh = start and (self.ai.settings.provider == 'map' or preview_id is not None
                                 or allow_fallback or (done and done.get('error')))
            if done is not None and not refresh:
                return dict(status='done', result=done)
            if clip_id in self._review_pending:
                return dict(status='pending', requestId=self._review_job.request_id)
            if self._review_running is not None:
                return dict(status='busy', message='另一段录像正在解读，请稍后再试。')
            if self._search_token is not None:
                return dict(status='busy', message='正在按画面查找录像，请等待完成或先停止。')
            if not start:
                return dict(status='none')
            device, _ = self._online()
            job = self.ai.begin_review(clip_id, self._device_epoch, preview_id, allow_fallback)
            ticket = self._begin_clip_locked(clip_id)
            self._review_results.pop(clip_id, None)
            self._review_expires.pop(clip_id, None)
            self._review_pending.add(clip_id)
            self._review_running = ticket
            self._review_job = job
        try:
            threading.Thread(target=self._run_review, args=(clip_id, device, ticket, job),
                             name='host-app-review', daemon=True).start()
        except RuntimeError:
            with self._lock:
                self.ai.finish(job)
                if ticket is self._review_running:
                    self._clear_running_locked()
            raise AIError('busy') from None
        return dict(status='pending', requestId=job.request_id)

    def _run_review(self, clip_id, device, ticket, job):
        try:
            job.check()
            # Re-read on confirmation. Never substitute another clip for the preview.
            raw = device.clip(clip_id)
            job.check()
            result = self.ai.review_clip(job, device, clip_id, raw, self._clean_review)
        except DeviceError as exc:
            result = {'error': '录像片段已移除，请刷新列表。' if exc.code == 'not_found'
                      else '读取录像失败，请检查相机连接。', 'code': exc.code}
        except AIError as exc:
            result = {'error': exc.message, 'code': exc.code}
        except Exception:
            result = {'error': '无法读取片段，请稍后重试。', 'code': 'device'}
        with self._lock:
            self.ai.finish(job)
            if ticket is not self._review_running:
                return
            self._clear_running_locked()
            if job.generation != self.ai.generation or job.cancel.is_set():
                return
            if result.get('code') == 'not_found':
                self._invalidate_clip_locked(clip_id)
            self._put_review_locked(clip_id, result)

    # --- cross-clip visual search (local MiniCPM-V, session-only) -------
    def _cancel_search_locked(self, clear=False):
        if self._search_cancel is not None:
            self._search_cancel.set()
        self._search_cancel = None
        self._search_token = None
        if clear:
            self._search_state = {'status': 'idle'}

    def search_status(self):
        with self._lock:
            return dict(self._search_state)

    def cancel_search(self):
        with self._lock:
            if self._search_token is not None or self._search_cancel is not None:
                self._cancel_search_locked(clear=False)
                self._search_state = {'status': 'cancelled', 'message': '已停止检索。'}
            return dict(self._search_state)

    def _demo_search(self, query, items, progress, stopped):
        from pineacam_app.monitor import retrieval

        start = self._mono()
        q = query.strip()
        if not 1 <= len(q) <= 80 or retrieval.INSTRUCTION.search(q):
            return dict(checked=0, skipped=0, seconds=0.0, error='请用简短的文字描述希望看到的物品或姿态。')
        if retrieval.BLOCK.search(q):
            return dict(checked=0, skipped=0, seconds=0.0, error='仅查找可见物体与姿态，不能判断健康、身份或安全。')
        checked = 0
        for idx, item in enumerate(items[:5], 1):
            if stopped():
                return dict(checked=checked, skipped=0, seconds=round(self._mono() - start, 1), error='已停止检索。')
            progress(idx)
            checked += 1
            text = ' '.join(item.get('labels') or [])
            if any(tok in text for tok in q.replace('，', ' ').replace(',', ' ').split() if tok):
                return dict(id=item['id'], frame=3, offset=0,
                            evidence=f'演示模拟匹配到触发标签：{text[:40]}',
                            checked=checked, skipped=0, seconds=round(self._mono() - start, 1))
        return dict(checked=checked, skipped=0, seconds=round(self._mono() - start, 1),
                    error='演示片段中未找到可靠匹配，请换个关键词试试。')

    def search_clips(self, query, clip_ids=None):
        if not isinstance(query, str):
            raise DeviceError('invalid', '请输入希望查找的画面描述。', 400)
        query = query.strip()
        if not 1 <= len(query) <= 80:
            raise DeviceError('invalid', '查找描述长度需在 1 至 80 字之间。', 400)
        if clip_ids is not None:
            if not isinstance(clip_ids, list) or len(clip_ids) > 20:
                raise DeviceError('invalid', '候选录像列表无效。', 400)
            wanted = [self._clip_id(cid) for cid in clip_ids]
        else:
            wanted = None
        with self._lock:
            device, snap = self._online()
            epoch = self._device_epoch
            if self._review_running is not None:
                return dict(status='busy', message='另一段录像正在解读，请稍后再试。')
            if self._search_token is not None:
                return dict(status='busy', message='正在按画面查找录像，请等待完成或先停止。')
        try:
            listing = self._read_listing(device, epoch)
        except DeviceError:
            raise
        except (ValueError, TypeError):
            raise DeviceError('device', '相机返回的录像列表无法识别。', 502) from None
        decorated = self._decorate_clips(listing['items'])
        if wanted is not None:
            by_id = {c['id']: c for c in decorated}
            items = [by_id[cid] for cid in wanted if cid in by_id]
        else:
            items = decorated
        items = items[:5]
        if not items:
            return dict(status='error', query=query, checked=0, total=0, skipped=0, seconds=0.0,
                        error='当前范围内没有可检索的录像片段。', simulated=self.demo and self._searcher is None)
        cancel = threading.Event()
        token = object()
        simulated = self.demo and self._searcher is None
        source = '演示模拟' if simulated else '本机 MiniCPM-V-4.7-1B-Q8_0'
        with self._lock:
            self._check_device_locked(device, epoch)
            if self._review_running is not None or self._search_token is not None:
                return dict(status='busy', message='已有解读或检索任务在运行，请稍后再试。')
            self._search_cancel = cancel
            self._search_token = token
            self._search_state = dict(status='pending', query=query, checked=0, total=len(items),
                                      simulated=simulated, source=source)
        try:
            threading.Thread(target=self._run_search,
                             args=(query, items, device, epoch, token, cancel, simulated, source),
                             name='host-app-search', daemon=True).start()
        except RuntimeError:
            with self._lock:
                if self._search_token is token:
                    self._cancel_search_locked(clear=True)
            raise DeviceError('device', '无法启动检索任务，请稍后重试。', 503) from None
        return self.search_status()

    def _run_search(self, query, items, device, epoch, token, cancel, simulated, source):
        from pineacam_app.monitor import retrieval

        def progress(index):
            with self._lock:
                if self._search_token is token and not cancel.is_set():
                    self._search_state = dict(self._search_state, checked=index)

        def stopped():
            if cancel.is_set():
                return True
            with self._lock:
                return self._search_token is not token or self._device_epoch != epoch or self.device is not device

        def read_clip(path):
            if not isinstance(path, str) or not path.startswith('clip/'):
                raise ValueError('path')
            cid = self._clip_id(path[5:])
            return device.clip(cid)

        try:
            if self._searcher is not None:
                raw = self._searcher(query, items, read_clip, progress, stopped)
            elif simulated:
                raw = self._demo_search(query, items, progress, stopped)
            else:
                raw = retrieval.search(query, items, read_clip, progress, stopped)
        except Exception:
            raw = {'error': '本机检索暂不可用，请检查模型文件和运行环境。', 'checked': 0, 'skipped': 0, 'seconds': 0.0}
        with self._lock:
            if self._search_token is not token or cancel.is_set() or self._device_epoch != epoch:
                return
            self._search_cancel = None
            self._search_token = None
            checked = int(raw.get('checked') or 0) if isinstance(raw, dict) else 0
            skipped = int(raw.get('skipped') or 0) if isinstance(raw, dict) else 0
            seconds = float(raw.get('seconds') or 0.0) if isinstance(raw, dict) else 0.0
            if isinstance(raw, dict) and raw.get('id') and re.fullmatch(r'[0-9a-f]{16}', str(raw['id'])):
                self._search_state = dict(
                    status='done', query=query, checked=checked, total=len(items),
                    skipped=skipped, seconds=seconds, simulated=simulated, source=source,
                    id=str(raw['id']), frame=int(raw.get('frame') or 1),
                    offset=int(raw.get('offset') or 0),
                    evidence=str(raw.get('evidence') or '')[:240],
                )
            else:
                err = str((raw or {}).get('error') or '抽取的画面中未找到可靠匹配。')[:240]
                self._search_state = dict(
                    status='error', query=query, checked=checked, total=len(items),
                    skipped=skipped, seconds=seconds, simulated=simulated, source=source,
                    error=err,
                )

    def ai_change(self, action, data=None):
        with self._lock:
            try:
                if action == 'settings':
                    self.ai.configure(data)
                elif action == 'consent':
                    self.ai.consent(data)
                elif action == 'key':
                    return self.ai.key(data)
                elif action == 'cancel':
                    return self.ai.cancel(data)
                elif action == 'usage/reset':
                    if data != {}:
                        raise AIError('invalid')
                    self.ai.usage.reset()
                    return {'usage': []}
                else:
                    raise AIError('invalid')
            finally:
                self._sync_ai_locked()
            return self.ai.status(self.device)

    # --- Q&A and growth diary (read-only, derived from camera data) ----------
    def ask(self, question, clip_id=None):
        if not isinstance(question, str):
            raise DeviceError('invalid', '请输入想问的问题。', 400)
        q = question.strip()
        compact = ''.join(q.split())
        if not compact:
            raise DeviceError('invalid', '请输入想问的问题。', 400)
        if len(compact) > 120:
            raise DeviceError('invalid', '问题太长了，请控制在 120 字以内。', 400)
        payload = {'q': q}
        if clip_id not in (None, ''):
            try:
                payload['id'] = self._clip_id(clip_id)
            except ValueError:
                raise DeviceError('invalid', '录像片段编号无效。', 400) from None
        device, snap = self._online()
        if getattr(device, 'version', None) is None:
            try:
                device.health()
            except DeviceError:
                pass
        version = getattr(device, 'version', None)
        if version is not None and not supports_care(version):
            raise DeviceError('upgrade', f'当前相机固件 {version} 暂不支持问答，请升级到 0.3.2 及以上。', 409)
        if not hasattr(device, 'ask'):
            raise DeviceError('device', '当前相机不支持问答查询，请确认固件已正确安装。', 502)
        try:
            raw = device.ask(payload)
        except DeviceError as exc:
            if exc.code == 'invalid':
                raise DeviceError('invalid', '这个问题暂时无法处理，请换一种问法。', 400) from None
            raise
        except (ValueError, TypeError):
            raise DeviceError('device', '相机返回了无法识别的回答。', 502) from None
        if not isinstance(raw, dict):
            raise DeviceError('device', '相机返回了无法识别的回答。', 502)
        answer = raw.get('answer')
        answer = answer.strip() if isinstance(answer, str) else ''
        if not answer:
            raise DeviceError('device', '相机没有返回可用的回答，请稍后再试。', 502)
        source = raw.get('source') if isinstance(raw.get('source'), str) else ''
        engine = raw.get('engine') if isinstance(raw.get('engine'), str) else ''
        link = raw.get('clip')
        if not isinstance(link, str) or not ev.CLIP_ID.match(link):
            link = None
        return dict(q=q, answer=answer[:1200], source=source[:240], engine=engine[:40] or '本地规则',
                    clip=link, ts=int(self._clock()), demo=bool(snap.get('demo')))

    @staticmethod
    def _baby(profiles):
        items = profiles.get('items') if isinstance(profiles, dict) else None
        active = profiles.get('active') if isinstance(profiles, dict) else None
        for item in items or []:
            if isinstance(item, dict) and item.get('id') == active:
                return item
        return {}

    def _session_excerpts(self, clips):
        with self._review_lock:
            self._sync_ai_locked()
            results = {}
            for cid in list(self._review_results):
                res = self._get_review_locked(cid)
                if isinstance(res, dict):
                    results[cid] = res
        out = []
        for clip in clips or []:
            res = results.get(clip.get('id'))
            if not res or res.get('error'):
                continue
            notes = res.get('notes')
            if not isinstance(notes, list):
                continue
            notes = [n for n in notes if isinstance(n, str)][:3]
            if not notes:
                continue
            face = res.get('face') if isinstance(res.get('face'), dict) else {}
            out.append(dict(id=clip['id'], face_status=face.get('status') or 'incomplete',
                            notes=notes, demo=bool(res.get('demo')), provider=res.get('provider'),
                            simulated=bool(res.get('simulated')), synthetic=bool(res.get('synthetic')),
                            degraded=bool(res.get('degraded'))))
        return out

    def care_trends(self, end=None, days='7'):
        """Return date-aligned summaries without fetching media or individual notes."""
        today = today_str(self._clock())
        end = end or today
        if days not in ('7', '14', '30'):
            raise ValueError('请选择 7、14 或 30 天。')
        span = int(days)
        last = day_bounds(end)[0]
        start = last - (span - 1)*86400
        if last > day_bounds(today)[0] or start < day_bounds(today)[0]-365*86400:
            raise ValueError('请选择最近 366 天内的日期。')
        with self._lock:
            device, _ = self._online()
            epoch, gen = self._device_epoch, self._care_gen
        device.ensure_care()
        summary = device.care_summary(last + 43200, span)
        profiles = device.care_profiles()
        with self._lock:
            self._check_device_locked(device, epoch)
            if self._care_writes or gen != self._care_gen:
                raise DeviceError('busy', '记录正在更新，请刷新后再看。', 409)
        baby = self._baby(profiles)
        if not isinstance(summary, dict) or not baby or summary.get('active') != baby.get('id'):
            raise DeviceError('stale', '宝宝档案已变化，请刷新后重试。', 409)
        rows = summary.get('days')
        dates = [today_str(start+i*86400) for i in range(span)]
        keys = ('feed_cnt','breast_min','bottle_ml','sleep_min','pee','poop','med')
        totals = dict.fromkeys(keys, 0)
        output = []
        invalid = DeviceError('device', '相机返回的每日汇总不完整，请刷新重试。', 502)
        if not isinstance(rows, list) or len(rows) != span:
            raise invalid
        for when, row in zip(dates,rows):
            if not isinstance(row,dict) or row.get('date') != when:
                raise invalid
            for key in keys:
                if type(row.get(key)) is not int or row[key] < 0:
                    raise invalid
                totals[key] += row[key]
            item = {key:row[key] for key in keys}
            item['date'] = when
            for kind, allowed in [('temp', ('ts', 'celsius')), ('growth', ('ts', 'height_cm', 'weight_kg'))]:
                detail = row.get(kind)
                if detail is not None:
                    if not isinstance(detail,dict) or type(detail.get('ts')) is not int:
                        raise invalid
                    detail = {key:detail[key] for key in allowed if key in detail}
                    if len(detail) < 2 or any(type(n) not in (float,int) or not math.isfinite(n) for n in detail.values()):
                        raise invalid
                item[kind] = detail
            output.append(item)
        return dict(demo=self.demo, name=baby.get('name'), start=dates[0], end=end, days=output, totals=totals)

    def daily_report(self, date_str=None):
        from .report import assemble
        with self._lock:
            device, epoch, gen = self.device, self._device_epoch, self._care_gen
        day = self.diary_day(date_str, partial=True)
        with self._lock:
            self._check_device_locked(device, epoch)
            if self._care_writes or self._care_gen != gen:
                raise DeviceError('busy', '照护记录正在更新，请刷新后再看。', 409)
            reminders = [r.copy() for r in self._alerts.rows if r['id'] > self._report_after]
        return assemble(day, reminders)

    def diary_day(self, date_str=None, *, partial=False):
        now = self._clock()
        today = today_str(now)
        date_str = today if date_str in (None, '') else date_str
        start, end = day_bounds(date_str)
        today_start, _ = day_bounds(today)
        if start > today_start or start < today_start - MAX_AGE_DAYS * 86400:
            raise ValueError('date')
        with self._lock:
            device, snap = self._online()
            epoch = self._device_epoch
        care = None
        care_supported = False
        care_issue = None
        if snap.get('care_supported'):
            try:
                block = self.care_day(date_str)
                care = dict(records=block.get('records') or [],
                            summary=block.get('summary') or {},
                            profiles=block.get('profiles'))
                care_supported = True
            except DeviceError as exc:
                if partial and exc.code != 'stale':
                    care_issue = exc.message
                elif exc.code != 'upgrade':
                    raise
        clips, clips_error = [], None
        try:
            listing = self._read_listing(device, epoch)
            clips = [c for c in self._decorate_clips(listing['items']) if start <= c['ts'] < end]
        except DeviceError as exc:
            clips_error = exc.message
        except (ValueError, TypeError):
            clips_error = '相机返回的录像列表无法识别。'
        reports = snap.get('reports') if isinstance(snap.get('reports'), list) else []
        report = next((r for r in reports if isinstance(r, dict) and r.get('date') == date_str), None)
        state = snap.get('state') if isinstance(snap.get('state'), dict) else {}
        recent = [r for r in self._recent_list(state) if start <= r['ts'] < end]
        with self._lock:
            self._check_device_locked(device, epoch)
            excerpts = [] if partial else self._session_excerpts(clips)
        baby = self._baby(care.get('profiles')) if care else {}
        day = diary.build_day(date_str, care=care, report=report, clips=clips,
                              recent_events=recent, excerpts=excerpts,
                              care_supported=care_supported, demo=bool(snap.get('demo')))
        day.update(today=today, generated_at=int(now), baby=str(baby.get('name') or '') if baby else '',
                   care_hint=care_issue or snap.get('care_hint') or '', clips_error=clips_error)
        return day

    def audio_status(self):
        with self._lock:
            device, snap = self._online()
            epoch = self._device_epoch
        try:
            status = device.audio_status()
            with self._lock:
                self._check_device_locked(device, epoch)
            return dict(status, epoch=epoch, demo=bool(snap.get('demo')))
        except DeviceError as exc:
            if exc.code == 'upgrade':
                return {'state': 'unsupported', 'volume': 60, 'duration': 0.0, 'remaining': 0.0,
                        'error': exc.message, 'demo': bool(snap.get('demo'))}
            raise

    def _speaker_device(self, epoch):
        with self._lock:
            device, _ = self._online()
            if not (self.demo and epoch is None):
                if type(epoch) is not int:
                    raise ValueError('请刷新相机状态。')
                self._check_device_locked(device, epoch)
            return device

    def story_play(self, volume=20, audio_id=None, epoch=None):
        wav, meta = self.story.last_wav()
        if not wav:
            raise DeviceError('invalid', '请先合成或试听音频后再发送到松果 CAM。', 400)
        device = self._speaker_device(epoch)
        if (not self.demo or audio_id is not None) and (not audio_id or audio_id != meta.get('audioId')):
            raise DeviceError('stale','试听内容已变化，请重新合成并试听。',409)
        res = device.audio_play(wav, volume=audio_volume(volume))
        return dict(res, meta=meta, demo=self.demo)

    def story_stop(self, epoch=None):
        return dict(self._speaker_device(epoch).audio_stop(), demo=self.demo)

    # --- exports (generated on demand, returned to the browser; nothing kept on PC) ---
    def _export_range(self, date_from, date_to):
        today = today_str(self._clock())
        date_from = today if date_from in (None, '') else date_from
        date_to = today if date_to in (None, '') else date_to
        bad = DeviceError('invalid', '请选择有效的日期范围（开始不晚于结束，最多 366 天，且不晚于今天）。', 400)
        if not isinstance(date_from, str) or not isinstance(date_to, str):
            raise bad
        if not (re.fullmatch(r'\d{4}-\d{2}-\d{2}', date_from) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', date_to)):
            raise bad
        try:
            d1, d2, today_d = date.fromisoformat(date_from), date.fromisoformat(date_to), date.fromisoformat(today)
        except ValueError:
            raise bad from None
        if d1 > d2 or d2 > today_d or (d2 - d1).days + 1 > 366:
            raise bad
        return date_from, date_to, day_bounds(date_from)[0], day_bounds(date_to)[1]

    @staticmethod
    def _summary_days(device, date_from, date_to):
        d1, d2 = date.fromisoformat(date_from), date.fromisoformat(date_to)
        out, cursor = [], d2
        while cursor >= d1:
            chunk = min(31, (cursor - d1).days + 1)
            end_ts = day_bounds(cursor.isoformat())[0] + 43200
            res = device.care_summary(end_ts, chunk)
            days = res.get('days') if isinstance(res, dict) else None
            if isinstance(days, list):
                for day in days:
                    if isinstance(day, dict) and date_from <= str(day.get('date', '')) <= date_to:
                        out.append(day)
            cursor = cursor - timedelta(days=chunk)
        out.sort(key=lambda d: str(d.get('date', '')))
        return out

    def export_file(self, kind, date_from='', date_to=''):
        if kind not in ('care', 'events', 'clips', 'summary', 'diary'):
            raise ValueError('kind')
        date_from, date_to, start, end = self._export_range(date_from, date_to)
        with self._lock:
            device, snap = self._online()
            epoch = self._device_epoch
        span = f"{date_from.replace('-', '')}-{date_to.replace('-', '')}"
        demo = bool(snap.get('demo'))
        try:
            if kind == 'care':
                if getattr(device, 'version', None) is None:
                    device.health()
                device.ensure_care()
                res = device.care_records(start, end)
                records = res.get('items') if isinstance(res, dict) else []
                data = export.care_csv([r for r in (records or []) if isinstance(r, dict)])
                return f'babymind-care-{span}.csv', 'text/csv; charset=utf-8', data
            if kind == 'events':
                listing = self._read_listing(device, epoch)
                clips = self._decorate_clips(listing['items'])
                state = snap.get('state') if isinstance(snap.get('state'), dict) else {}
                data = export.events_csv(self._recent_list(state), clips, start, end)
                return f'babymind-events-{span}.csv', 'text/csv; charset=utf-8', data
            if kind == 'clips':
                listing = self._read_listing(device, epoch)
                clips = [c for c in self._decorate_clips(listing['items']) if start <= c['ts'] < end]
                if not clips:
                    raise DeviceError('empty', '所选日期范围内没有仍保留在相机上的录像片段。', 404)
                data = export.clips_zip(clips, device.clip, date_from, date_to, now=self._clock(), demo=demo)
                return f'babymind-clips-{span}.zip', 'application/zip', data
            if kind == 'diary':
                span_days = (date.fromisoformat(date_to) - date.fromisoformat(date_from)).days + 1
                if span_days > 31:
                    raise DeviceError('invalid', '成长日记一次最多导出 31 天，请缩小日期范围。', 400)
                if getattr(device, 'version', None) is None:
                    device.health()
                care_supported = bool(snap.get('care_supported'))
                if care_supported:
                    try:
                        device.ensure_care()
                    except DeviceError as exc:
                        if exc.code != 'upgrade':
                            raise
                        care_supported = False
                records_by_day, summary_by_day, baby = {}, {}, ''
                if care_supported:
                    res = device.care_records(start, end)
                    for rec in (res.get('items') or []) if isinstance(res, dict) else []:
                        if isinstance(rec, dict) and isinstance(rec.get('ts'), (int, float)):
                            key = datetime.fromtimestamp(rec['ts'], TZ).date().isoformat()
                            records_by_day.setdefault(key, []).append(rec)
                    for row in self._summary_days(device, date_from, date_to):
                        if isinstance(row, dict):
                            summary_by_day[str(row.get('date', ''))] = row
                    try:
                        profiles = device.care_profiles()
                    except DeviceError:
                        profiles = None
                    if profiles is not None:
                        baby = str(self._baby(profiles).get('name') or '')
                try:
                    raw_reports = device.reports()
                    reports = [r for r in raw_reports if isinstance(r, dict)] if isinstance(raw_reports, list) else []
                except DeviceError:
                    reports = snap.get('reports') if isinstance(snap.get('reports'), list) else []
                report_by_day = {str(r.get('date')): r for r in reports if isinstance(r, dict)}
                try:
                    all_clips = self._decorate_clips(self._read_listing(device, epoch)['items'])
                except (DeviceError, ValueError, TypeError):
                    all_clips = []
                state = snap.get('state') if isinstance(snap.get('state'), dict) else {}
                recent_all = self._recent_list(state)
                with self._lock:
                    self._check_device_locked(device, epoch)
                    excerpt_source = self._session_excerpts(all_clips)
                out_days = []
                cursor, last = date.fromisoformat(date_from), date.fromisoformat(date_to)
                while cursor <= last:
                    key = cursor.isoformat()
                    d_start, d_end = day_bounds(key)
                    day_clips = [c for c in all_clips if d_start <= c['ts'] < d_end]
                    care = None
                    if care_supported:
                        care = dict(records=records_by_day.get(key, []),
                                    summary=summary_by_day.get(key, {}))
                    clip_ids = {c['id'] for c in day_clips}
                    out_days.append(diary.build_day(
                        key, care=care, report=report_by_day.get(key), clips=day_clips,
                        recent_events=[r for r in recent_all if d_start <= r['ts'] < d_end],
                        excerpts=[e for e in excerpt_source if e['id'] in clip_ids],
                        care_supported=care_supported, demo=demo))
                    cursor += timedelta(days=1)
                text = diary.markdown(out_days, date_from, date_to, baby=baby,
                                      generated_at=int(self._clock()), demo=demo)
                return (f'babymind-diary-{span}.md', 'text/markdown; charset=utf-8',
                        ('\ufeff' + text).encode('utf-8'))
            # summary
            if getattr(device, 'version', None) is None:
                device.health()
            device.ensure_care()
            days = self._summary_days(device, date_from, date_to)
            profiles = device.care_profiles()
            items = profiles.get('items') if isinstance(profiles, dict) else []
            active = profiles.get('active') if isinstance(profiles, dict) else None
            baby = next((p for p in items or [] if isinstance(p, dict) and p.get('id') == active), {}) or {}
            try:
                raw_reports = device.reports()
                reports = [r for r in raw_reports if isinstance(r, dict)] if isinstance(raw_reports, list) else []
            except DeviceError:
                reports = []
            state = snap.get('state') if isinstance(snap.get('state'), dict) else {}
            recent = self._recent_list(state)
            try:
                all_clips = self._decorate_clips(self._read_listing(device, epoch)['items'])
            except (DeviceError, ValueError, TypeError):
                all_clips = []
            clips_in = [c for c in all_clips if start <= c['ts'] < end]
            html_text = export.summary_html(dict(
                date_from=date_from, date_to=date_to, baby=baby, generated_at=int(self._clock()),
                days=days, reports=reports, clips=clips_in,
                recent_event_count=sum(1 for r in recent if start <= r['ts'] < end), demo=demo))
            data = export.html_to_pdf(html_text)
            return f'babymind-summary-{span}.pdf', 'application/pdf', data
        except export.ExportError as exc:
            raise DeviceError('export', str(exc), 500) from None
        except DeviceError:
            raise
        except (ValueError, TypeError):
            raise DeviceError('device', '相机返回了无法识别的数据，无法导出。', 502) from None
