"""Session-only reminders. Called under the host service lock, without camera I/O."""
from .events import kind_label, kind_level

CATEGORIES = {
    'movement': ('roll', 'near', 'lift', 'burst', 'edge'),
    'view': ('view', 'shift', 'away', 'hidden', 'nose', 'back'),
    'sound': ('sound',),
    'system': ('link', 'restored', 'stale', 'slow', 'audio_error', 'record_error'),
}
GROUP = {kind: group for group, kinds in CATEGORIES.items() for kind in kinds}
SUSTAINED = {'view', 'shift', 'stale', 'slow', 'audio_error', 'record_error'}


def _number(value):
    return type(value) in (int, float) and 0 <= value < float('inf')
LABELS = {
    'link': '相机连接中断', 'restored': '相机已重新连接', 'stale': '相机识别数据延迟',
    'slow': '识别帧率持续低于 1 fps', 'audio_error': '哭声提示不可用', 'record_error': '事件录像异常',
    'test': '测试提醒 · 通知通道检查',
}


class AlertCenter:
    def __init__(self):
        self.rows = []
        self.settings = dict.fromkeys(CATEGORIES, True)
        self.settings['chime'] = False
        self.sequence = 0
        self.quiet_until = 0
        self.reset_source()

    def reset_source(self):
        # Retain preferences and the session log without displaying the old
        # camera's pending notifications as conditions on a new connection.
        for row in self.rows:
            row['previous_source'] = True
        self.clearing = {}
        self._state_tick = self._health_tick = None
        self._last_clips = None
        self.active = set()
        self.last = {}
        self.previous = None
        self.previous_events = set()
        self.slow = 0
        self.connected = False
        self.failures = 0

    def _push(self, kind, now, mono):
        group = GROUP.get(kind)
        if group and not self.settings[group]:
            return False
        if group and kind not in ('link', 'restored') and mono - self.last.get(kind, -1e9) < 60:
            # A sustained condition that genuinely recovered may recur during
            # the cooldown. A resolved previous row cannot warn about it.
            last = next((r for r in self.rows if r['kind'] == kind and
                         not r.get('previous_source')), None)
            if kind not in SUSTAINED or not last or not last.get('resolved'):
                return False
        self.last[kind] = mono
        level = (2 if kind in ('link', 'stale') else 0 if kind == 'restored'
                 else max(1, kind_level(kind)))
        self.sequence += 1
        silent = mono < self.quiet_until
        self.rows.insert(0, dict(id=self.sequence, kind=kind, title=LABELS.get(kind) or kind_label(kind),
                                 level=level, group=group or 'test', ts=int(now), read=False, silent=silent))
        del self.rows[50:]
        return level > 0 and not silent and self.settings['chime']

    def observe(self, snap, now, mono):
        if not snap.get('online'):
            self.previous = None
            self.slow = 0
            self._state_tick = self._health_tick = None
            self._last_clips = None
            for kind in self.clearing:
                self.clearing[kind] = 0
            if self.connected and not snap.get('connecting'):
                self.failures += 1
                if self.failures == 2:
                    self.active.clear()
                    return self._push('link', now, mono)
            return False
        if self.failures >= 2:
            for row in self.rows:
                if row['kind'] == 'link' and not row.get('previous_source'):
                    row['resolved'] = True
            self._push('restored', now, mono)
        self.connected = True
        self.failures = 0
        state = snap.get('state') or {}
        health = snap.get('health') or {}
        obs = state.get('obs') or {}
        if not isinstance(obs, dict):
            obs = {}
        stale = any(isinstance(v, (int, float)) and v > 3 for v in (state.get('age'), health.get('age')))
        current = set()
        fps = health.get('fps')
        # A frozen or replayed health sample isn't three low-rate readings.
        # Older firmware may omit tick, in which case count successful polls.
        health_tick = health.get('tick')
        if stale or not _number(fps) or fps >= 1:
            self.slow = 0
        elif 'tick' not in health or (_number(health_tick) and
                                      (self._health_tick is None or health_tick > self._health_tick)):
            self.slow = min(3, self.slow + 1)
        elif not _number(health_tick) or health_tick != self._health_tick:
            self.slow = 0
        if stale:
            current.add('stale')
        else:
            if self.slow >= 3:
                current.add('slow')
            flags = obs.get('flags')
            if isinstance(flags, list):
                current.update(k for k in flags if isinstance(k, str) and GROUP.get(k) in ('movement', 'view', 'sound'))
            if obs.get('audio_error') or obs.get('audio') == 'unavailable':
                current.add('audio_error')
        if snap.get('clips_error') or (snap.get('clips') or {}).get('error'):
            current.add('record_error')

        # Catch brief events between samples. Never replay history on startup or reconnect.
        incoming = current - self.active
        tick = state.get('now')
        recent = state.get('recent')
        events = set()
        if not stale and type(tick) is int and isinstance(recent, list):
            for row in recent[:80]:
                if not isinstance(row, (list, tuple)) or len(row) != 2:
                    continue
                ts, kind = row
                if (type(ts) is not int or not tick - 10 <= ts <= tick or not isinstance(kind, str)
                        or GROUP.get(kind) not in ('movement', 'view', 'sound')):
                    continue
                events.add((ts, kind))
                if (self.previous is not None and ts >= self.previous and (ts, kind) not in self.previous_events
                        and kind not in self.active):
                    incoming.add(kind)
        # Only clear sustained conditions after two independent, consecutive
        # healthy observations. Missing, repeated or stale frame data cannot
        # establish recovery; isolated events still follow the original path.
        state_tick = state.get('tick')
        fresh = (all(_number(v) and v <= 3 for v in (state.get('age'), health.get('age')))
                 and _number(state_tick) and _number(health_tick)
                 and (self._state_tick is None or state_tick > self._state_tick)
                 and (self._health_tick is None or health_tick > self._health_tick))
        for attr, value in (('_state_tick', state_tick), ('_health_tick', health_tick)):
            if _number(value):
                # A restarted camera may use a lower monotonic tick. The
                # backwards observation is not healthy; subsequent distinct
                # observations can establish recovery on the new timeline.
                setattr(self, attr, value)
        listing = snap.get('clips')
        new_listing = listing is not self._last_clips
        self._last_clips = listing
        for kind in current & SUSTAINED:
            self.clearing[kind] = 0
        for kind in list(self.clearing):
            if kind in current:
                continue
            healthy = fresh
            if kind == 'slow':
                healthy = healthy and _number(fps) and fps >= 1
            elif kind in ('view', 'shift'):
                healthy = healthy and isinstance(obs.get('flags'), list) and obs.get('view') == 'ok'
            elif kind == 'audio_error':
                healthy = healthy and obs.get('audio') in ('on', 'off', 'ready') and not obs.get('audio_error')
            elif kind == 'record_error':
                healthy = (healthy and isinstance(listing, dict) and
                           isinstance(listing.get('items'), list) and type(listing.get('enabled')) is bool
                           and _number(listing.get('pending')) and listing.get('error') == '')
                if healthy and not new_listing:
                    # Overview polls reuse the last successful clip listing.
                    # Wait for the next real listing, rather than counting it twice.
                    continue
            self.clearing[kind] = self.clearing[kind] + 1 if healthy else 0
            if self.clearing[kind] >= 2:
                del self.clearing[kind]
                for row in self.rows:
                    if row['kind'] == kind and not row.get('previous_source'):
                        row['resolved'] = True
        self.previous_events = events
        self.previous = tick if not stale and type(tick) is int else None
        self.active = current
        ring = False
        for kind in sorted(incoming, key=lambda k: (kind_level(k), k)):
            ring |= self._push(kind, now, mono)
        return ring

    def change(self, data, now, mono):
        op = data.get('op')
        if op == 'test' and len(data) == 1:
            return self._push('test', now, mono)
        if op == 'ack' and set(data) == {'op', 'id'} and type(data['id']) is int:
            for row in self.rows:
                if row['id'] == data['id'] or data['id'] == 0:
                    row['read'] = True
        elif op in ('quiet', 'resume') and len(data) == 1:
            self.quiet_until = mono + 900 if op == 'quiet' else 0
        elif (op == 'set' and set(data) == {'op', 'key', 'value'} and isinstance(data['key'], str)
              and data['key'] in self.settings
              and type(data['value']) is bool):
            self.settings[data['key']] = data['value']
        else:
            raise ValueError('alert')
        return False

    def status(self, mono):
        return dict(items=[r.copy() for r in self.rows], settings=self.settings.copy(),
                    quiet=max(0, int(self.quiet_until - mono + .999)), sequence=self.sequence)


def chime():
    try:
        import winsound
        winsound.PlaySound('SystemExclamation', winsound.SND_ALIAS | winsound.SND_ASYNC)
    except (ImportError, RuntimeError, OSError):
        pass
