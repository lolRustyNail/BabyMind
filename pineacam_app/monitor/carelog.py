"""Device-side care log (feeding, diaper, sleep, temperature, growth, medicine).

Authoritative copy lives on the camera in care.db. The PC is a client only.
All values are validated here; clients never send SQL or free-form keys.
Days use UTC+8 boundaries, matching daily.py on this device.
"""
import json
import sqlite3
from contextlib import closing
import threading
import time

OFFSET = 28800
KINDS = ('feed', 'pee', 'poop', 'sleep', 'temp', 'growth', 'med')
SIDE = ('left', 'right', 'both')
BOTTLE = ('breast', 'formula', 'mixed')
LEVEL = ('low', 'mid', 'high')
COLOR = ('yellow', 'yellowgreen', 'green', 'brown', 'black', 'red', 'white')
STOOL = ('watery', 'paste', 'formed', 'hard', 'loose')
PLACE = ('crib', 'bed', 'stroller', 'held')
METHOD = ('axillary', 'ear', 'forehead', 'rectal')
SEX = ('', 'boy', 'girl')

_lock = threading.Lock()


def day_start(ts):
    return int(ts) - (int(ts) + OFFSET) % 86400


def day_str(ts):
    return time.strftime('%Y-%m-%d', time.gmtime(int(ts) + OFFSET))


def connect(path):
    con = sqlite3.connect(path, timeout=5)
    con.row_factory = sqlite3.Row
    return con


def init(path='care.db'):
    with _lock, closing(connect(path)) as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS babies(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            birthday TEXT NOT NULL DEFAULT '',
            sex TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS records(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            baby INTEGER NOT NULL,
            ts INTEGER NOT NULL,
            kind TEXT NOT NULL,
            data TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created INTEGER NOT NULL,
            updated INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS rec_time ON records(ts);
        """)
        if not con.execute('SELECT 1 FROM babies LIMIT 1').fetchone():
            con.execute("INSERT INTO babies(name) VALUES('宝宝')")
        row = con.execute("SELECT value FROM meta WHERE key='active'").fetchone()
        if not row or not con.execute('SELECT 1 FROM babies WHERE id=?', (int(row[0]),)).fetchone():
            first = con.execute('SELECT id FROM babies ORDER BY id LIMIT 1').fetchone()[0]
            con.execute("INSERT OR REPLACE INTO meta VALUES('active',?)", (str(first),))
        con.commit()


def _num(v, lo, hi, integer=False):
    if type(v) is bool or type(v) not in (int, float):
        raise ValueError('number')
    if integer and type(v) is not int:
        raise ValueError('integer')
    if not lo <= v <= hi:
        raise ValueError('range')
    return v if integer else round(float(v), 2)


def _bool(v):
    if type(v) is not bool:
        raise ValueError('bool')
    return v


def _choice(v, options):
    if type(v) is not str or v not in options:
        raise ValueError('choice')
    return v


def _text(v, n, empty=False):
    if type(v) is not str:
        raise ValueError('text')
    v = v.strip()
    if len(v) > n or (not empty and not v) or any(ord(c) < 32 for c in v):
        raise ValueError('text')
    return v


def clean(kind, data, ts, note='', now=None):
    """Return (ts, kind, canonical data, note) or raise ValueError."""
    now = int(time.time()) if now is None else int(now)
    if kind not in KINDS:
        raise ValueError('kind')
    if type(ts) is not int or not (now - 370 * 86400 <= ts <= now + 120):
        raise ValueError('ts')
    if not isinstance(data, dict):
        raise ValueError('data')
    note = _text(note, 120, empty=True)
    out = {}
    if kind == 'feed':
        mode = _choice(data.get('mode', 'bottle' if data.get('ml') is not None else 'breast'), ('breast', 'bottle'))
        out['mode'] = mode
        out['spit'] = _bool(data.get('spit', False))
        if mode == 'breast':
            out['side'] = _choice(data.get('side'), SIDE)
            out['minutes'] = _num(data.get('minutes'), 1, 120, True)
        else:
            out['type'] = _choice(data.get('type', 'formula'), BOTTLE)
            out['ml'] = _num(data.get('ml'), 5, 400, True)
    elif kind == 'pee':
        out['amt'] = _choice(data.get('amt', 'mid'), LEVEL)
        out['leak'] = _bool(data.get('leak', False))
    elif kind == 'poop':
        out['amt'] = _choice(data.get('amt', 'mid'), LEVEL)
        out['color'] = _choice(data.get('color'), COLOR)
        out['stool'] = _choice(data.get('stool'), STOOL)
    elif kind == 'sleep':
        out['place'] = _choice(data.get('place', 'crib'), PLACE)
        ongoing = _bool(data.get('ongoing', False))
        if ongoing and data.get('minutes') not in (None, 0):
            raise ValueError('ongoing sleep has no minutes yet')
        out['ongoing'] = ongoing
        out['minutes'] = 0 if ongoing else _num(data.get('minutes'), 1, 1440, True)
    elif kind == 'temp':
        out['celsius'] = round(_num(data.get('celsius'), 34.0, 43.0), 1)
        out['method'] = _choice(data.get('method', 'axillary'), METHOD)
    elif kind == 'growth':
        for key, lo, hi in (('weight_kg', 0.5, 40.0), ('height_cm', 20.0, 150.0)):
            if data.get(key) is not None:
                out[key] = _num(data[key], lo, hi)
        if not out:
            raise ValueError('growth needs weight_kg or height_cm')
    elif kind == 'med':
        out['name'] = _text(data.get('name'), 40)
        if data.get('dose') not in (None, ''):
            out['dose'] = _text(data['dose'], 40)
        else:
            out['dose'] = ''
    return ts, kind, out, note


def _row(r):
    return dict(id=r['id'], baby=r['baby'], ts=r['ts'], kind=r['kind'],
                data=json.loads(r['data']), note=r['note'])


def active_baby(con):
    return int(con.execute("SELECT value FROM meta WHERE key='active'").fetchone()[0])


def _close_other_sleep(con, baby, ts, keep=None):
    now_rows = con.execute("SELECT id,ts,data FROM records WHERE baby=? AND kind='sleep'", (baby,)).fetchall()
    for r in now_rows:
        if r['id'] == keep:
            continue
        d = json.loads(r['data'])
        if d.get('ongoing'):
            minutes = min(1440, max(1, round((ts - r['ts']) / 60)))
            d.update(ongoing=False, minutes=minutes)
            con.execute('UPDATE records SET data=? WHERE id=?', (json.dumps(d), r['id']))


def add_record(path, rec, now=None):
    now = int(time.time()) if now is None else int(now)
    if not isinstance(rec, dict):
        raise ValueError('record')
    ts, kind, data, note = clean(rec.get('kind'), rec.get('data'), rec.get('ts'), rec.get('note', ''), now)
    with _lock, closing(connect(path)) as con:
        baby = active_baby(con)
        if kind == 'sleep' and data['ongoing']:
            _close_other_sleep(con, baby, ts)
        cur = con.execute('INSERT INTO records(baby,ts,kind,data,note,created,updated) VALUES(?,?,?,?,?,?,?)',
                          (baby, ts, kind, json.dumps(data, ensure_ascii=False), note, now, now))
        con.commit()
        return _row(con.execute('SELECT * FROM records WHERE id=?', (cur.lastrowid,)).fetchone())


def update_record(path, rid, rec, now=None):
    now = int(time.time()) if now is None else int(now)
    if type(rid) is not int or rid < 1 or not isinstance(rec, dict):
        raise ValueError('record')
    with _lock, closing(connect(path)) as con:
        old = con.execute('SELECT * FROM records WHERE id=?', (rid,)).fetchone()
        if not old:
            raise LookupError('record')
        ts, kind, data, note = clean(rec.get('kind'), rec.get('data'), rec.get('ts'), rec.get('note', ''), now)
        if kind == 'sleep' and data['ongoing']:
            _close_other_sleep(con, old['baby'], ts, keep=rid)
        con.execute('UPDATE records SET ts=?,kind=?,data=?,note=?,updated=? WHERE id=?',
                    (ts, kind, json.dumps(data, ensure_ascii=False), note, now, rid))
        con.commit()
        return _row(con.execute('SELECT * FROM records WHERE id=?', (rid,)).fetchone())


def delete_record(path, rid):
    if type(rid) is not int or rid < 1:
        raise ValueError('id')
    with _lock, closing(connect(path)) as con:
        cur = con.execute('DELETE FROM records WHERE id=?', (rid,))
        con.commit()
        if not cur.rowcount:
            raise LookupError('record')


def list_records(path, start, end, baby=None):
    if type(start) is not int or type(end) is not int or not 0 < end - start <= 366 * 86400:
        raise ValueError('range')
    with closing(connect(path)) as con:
        if baby is None:
            baby = active_baby(con)
        elif type(baby) is not int or not con.execute('SELECT 1 FROM babies WHERE id=?', (baby,)).fetchone():
            raise ValueError('baby')
        rows = con.execute('SELECT * FROM records WHERE baby=? AND ts>=? AND ts<? ORDER BY ts,id',
                           (baby, start, end)).fetchall()
        return [_row(r) for r in rows]


def summary(path, end=None, days=7, now=None):
    now = int(time.time()) if now is None else int(now)
    end = now if end is None else end
    if type(end) is not int or type(days) is not int or not 1 <= days <= 31:
        raise ValueError('range')
    first = day_start(end) - (days - 1) * 86400
    last = day_start(end) + 86400
    with closing(connect(path)) as con:
        baby = active_baby(con)
        rows = con.execute('SELECT * FROM records WHERE baby=? AND ts>=? AND ts<? ORDER BY ts,id',
                           (baby, first, last)).fetchall()
        feed = con.execute("SELECT * FROM records WHERE baby=? AND kind='feed' AND ts<=? ORDER BY ts DESC,id DESC LIMIT 1",
                           (baby, now + 120)).fetchone()
        days_out = []
        for i in range(days):
            t = first + i * 86400
            out = dict(date=day_str(t), feed_cnt=0, breast_min=0, bottle_ml=0, pee=0, poop=0,
                       sleep_min=0, temp=None, growth=None, med=0)
            for r in rows:
                if not t <= r['ts'] < t + 86400:
                    continue
                d = json.loads(r['data'])
                if r['kind'] == 'feed':
                    out['feed_cnt'] += 1
                    if d.get('mode') == 'breast':
                        out['breast_min'] += d.get('minutes', 0)
                    else:
                        out['bottle_ml'] += d.get('ml', 0)
                elif r['kind'] == 'pee':
                    out['pee'] += 1
                elif r['kind'] == 'poop':
                    out['poop'] += 1
                elif r['kind'] == 'sleep':
                    m = min(1440, max(0, round((now - r['ts']) / 60))) if d.get('ongoing') else d.get('minutes', 0)
                    out['sleep_min'] += m
                elif r['kind'] == 'temp':
                    out['temp'] = dict(ts=r['ts'], celsius=d['celsius'])
                elif r['kind'] == 'growth':
                    out['growth'] = dict(ts=r['ts'], **{k: d[k] for k in ('weight_kg', 'height_cm') if k in d})
                elif r['kind'] == 'med':
                    out['med'] += 1
            days_out.append(out)
        return dict(today=day_str(now), active=baby, days=days_out,
                    last_feed=_row(feed) if feed else None)


def profiles(path):
    with closing(connect(path)) as con:
        items = [dict(r) for r in con.execute('SELECT id,name,birthday,sex FROM babies ORDER BY id')]
        return dict(items=items, active=active_baby(con))


def save_profile(path, profile, now=None):
    now = int(time.time()) if now is None else int(now)
    if not isinstance(profile, dict):
        raise ValueError('profile')
    name = _text(profile.get('name'), 20)
    birthday = profile.get('birthday') or ''
    sex = _choice(profile.get('sex', ''), SEX)
    if birthday:
        if type(birthday) is not str or len(birthday) != 10:
            raise ValueError('birthday')
        try:
            t = time.strptime(birthday, '%Y-%m-%d')
        except ValueError:
            raise ValueError('birthday')
        if not 2000 <= t.tm_year <= 2100 or day_str(now) < birthday:
            raise ValueError('birthday')
    with _lock, closing(connect(path)) as con:
        pid = profile.get('id')
        if pid is None:
            cur = con.execute('INSERT INTO babies(name,birthday,sex) VALUES(?,?,?)', (name, birthday, sex))
            pid = cur.lastrowid
        elif type(pid) is int and pid >= 1 and con.execute('SELECT 1 FROM babies WHERE id=?', (pid,)).fetchone():
            con.execute('UPDATE babies SET name=?,birthday=?,sex=? WHERE id=?', (name, birthday, sex, pid))
        else:
            raise LookupError('profile')
        con.commit()
        r = con.execute('SELECT id,name,birthday,sex FROM babies WHERE id=?', (pid,)).fetchone()
        return dict(r)


def select_profile(path, pid):
    if type(pid) is not int or pid < 1:
        raise ValueError('id')
    with _lock, closing(connect(path)) as con:
        if not con.execute('SELECT 1 FROM babies WHERE id=?', (pid,)).fetchone():
            raise LookupError('profile')
        con.execute("INSERT OR REPLACE INTO meta VALUES('active',?)", (str(pid),))
        con.commit()


def call(method, path, query, body, db='care.db', now=None):
    """Route a /care request. query is parse_qs() output. Raises ValueError/LookupError."""
    now = int(time.time()) if now is None else int(now)
    if method == 'GET':
        if path == '/care/records':
            def one(name):
                v = (query.get(name) or [None])[0]
                if v is None:
                    return None
                if not v.isdigit() or len(v) > 12:
                    raise ValueError(name)
                return int(v)
            end = one('end')
            start = one('from')
            if start is not None or end is not None:
                end = now if end is None else end
                start = end - 86400 if start is None else start
                return dict(now=now, items=list_records(db, start, end, one('baby')))
            days = one('days') or 1
            end = day_start(now) + 86400
            return dict(now=now, items=list_records(db, end - days * 86400, end, one('baby')))
        if path == '/care/summary':
            v = (query.get('end') or [None])[0]
            d = (query.get('days') or ['7'])[0]
            if (v is not None and (not v.isdigit() or len(v) > 12)) or not d.isdigit() or len(d) > 2:
                raise ValueError('range')
            return summary(db, int(v) if v else now, int(d), now)
        if path == '/care/profiles':
            return profiles(db)
        raise ValueError('path')
    if method == 'POST' and path == '/care':
        if not isinstance(body, dict):
            raise ValueError('body')
        op = body.get('op')
        if op == 'add':
            return dict(item=add_record(db, body.get('record'), now))
        if op == 'update':
            return dict(item=update_record(db, body.get('id'), body.get('record'), now))
        if op == 'delete':
            delete_record(db, body.get('id'))
            return dict(ok=True)
        if op == 'profile':
            return dict(profile=save_profile(db, body.get('profile'), now))
        if op == 'select':
            select_profile(db, body.get('id'))
            return dict(ok=True)
        raise ValueError('op')
    raise ValueError('request')
