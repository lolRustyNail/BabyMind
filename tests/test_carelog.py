import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs

from pineacam_app.monitor import carelog

BASE = 1797724800  # 2026-12-20 00:00:00 UTC = 08:00 local (+8)
DAY = carelog.day_start(BASE)


class TestCareLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / 'care.db')
        carelog.init(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, kind, data, ts=None, note=''):
        return carelog.add_record(self.db, dict(ts=DAY + 3600 if ts is None else ts, kind=kind, data=data, note=note), now=BASE + 7200)

    def test_profiles(self):
        p = carelog.profiles(self.db)
        self.assertEqual(p['items'][0]['name'], '宝宝')
        self.assertEqual(p['active'], p['items'][0]['id'])
        saved = carelog.save_profile(self.db, dict(name=' 小米 ', birthday='2026-06-01', sex='girl'), now=BASE)
        self.assertEqual(saved['name'], '小米')
        carelog.select_profile(self.db, saved['id'])
        self.assertEqual(carelog.profiles(self.db)['active'], saved['id'])
        with self.assertRaises(ValueError):
            carelog.save_profile(self.db, dict(name='', birthday='', sex=''), now=BASE)
        with self.assertRaises(ValueError):
            carelog.save_profile(self.db, dict(name='a', birthday='2026-13-40', sex=''), now=BASE)
        with self.assertRaises(ValueError):
            carelog.save_profile(self.db, dict(name='a', birthday='2999-01-01', sex=''), now=BASE)
        with self.assertRaises(LookupError):
            carelog.save_profile(self.db, dict(id=999, name='a'), now=BASE)
        with self.assertRaises(LookupError):
            carelog.select_profile(self.db, 999)

    def test_validation(self):
        bad = [
            ('other', {}), ('feed', {}), ('feed', {'mode': 'breast', 'side': 'up', 'minutes': 10}),
            ('feed', {'mode': 'breast', 'side': 'left', 'minutes': 0}),
            ('feed', {'mode': 'breast', 'side': 'left', 'minutes': True}),
            ('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 401}),
            ('feed', {'mode': 'bottle', 'type': 'water', 'ml': 100}),
            ('pee', {'amt': 'huge'}), ('poop', {'amt': 'mid', 'color': 'pink', 'stool': 'paste'}),
            ('sleep', {'minutes': 1441}), ('sleep', {'ongoing': True, 'minutes': 5}),
            ('sleep', {'minutes': 30, 'place': 'sofa'}),
            ('temp', {'celsius': 33.9}), ('temp', {'celsius': 43.1}), ('temp', {'celsius': '36.5'}),
            ('growth', {}), ('growth', {'weight_kg': 0.1}), ('growth', {'height_cm': 200}),
            ('med', {'name': ''}), ('med', {'name': 'x' * 41}),
        ]
        for kind, data in bad:
            with self.subTest(kind=kind, data=data):
                with self.assertRaises(ValueError):
                    carelog.clean(kind, data, DAY, now=BASE)
        with self.assertRaises(ValueError):
            carelog.clean('feed', {'mode': 'breast', 'side': 'left', 'minutes': 10}, BASE + 121, now=BASE)
        with self.assertRaises(ValueError):
            carelog.clean('feed', {'mode': 'breast', 'side': 'left', 'minutes': 10}, BASE - 371 * 86400, now=BASE)
        with self.assertRaises(ValueError):
            carelog.clean('feed', {'mode': 'breast', 'side': 'left', 'minutes': 10}, DAY, note='x' * 121, now=BASE)
        with self.assertRaises(ValueError):
            carelog.clean('feed', {'mode': 'breast', 'side': 'left', 'minutes': 10, 'spit': 1}, ts=DAY, now=BASE)
        # defaults and canonical keys only
        ts, kind, data, note = carelog.clean('feed', {'side': 'right', 'minutes': 8, 'extra': 1}, DAY, now=BASE)
        self.assertEqual((ts, kind, data, note), (DAY, 'feed', {'mode': 'breast', 'spit': False, 'side': 'right', 'minutes': 8}, ''))
        self.assertEqual(carelog.clean('bottle' if False else 'feed', {'ml': 90}, DAY, now=BASE)[2]['mode'], 'bottle')
        self.assertEqual(carelog.clean('temp', {'celsius': 36.84}, DAY, now=BASE)[2]['celsius'], 36.8)

    def test_crud_and_summary(self):
        feed = self.add('feed', {'mode': 'breast', 'side': 'left', 'minutes': 15}, DAY + 3600, '左边')
        self.add('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 120, 'spit': True}, DAY + 7200)
        self.add('pee', {'amt': 'low', 'leak': True}, DAY + 4000)
        self.add('poop', {'amt': 'mid', 'color': 'yellow', 'stool': 'paste'}, DAY + 5000)
        self.add('sleep', {'minutes': 90, 'place': 'crib'}, DAY + 6000)
        self.add('temp', {'celsius': 36.8, 'method': 'ear'}, DAY + 7000)
        self.add('growth', {'weight_kg': 6.25, 'height_cm': 62.5}, DAY + 7100)
        self.add('med', {'name': '维生素D', 'dose': '1滴'}, DAY + 7200)
        self.add('growth', {'weight_kg': 6.4}, DAY + 8000)

        items = carelog.list_records(self.db, DAY, DAY + 86400)
        self.assertEqual([x['kind'] for x in items], ['feed', 'pee', 'poop', 'sleep', 'temp', 'growth', 'feed', 'med', 'growth'])
        self.assertEqual(items[0]['note'], '左边')
        s = carelog.summary(self.db, DAY + 86399, 1, now=DAY + 86399)['days'][0]
        self.assertEqual((s['feed_cnt'], s['breast_min'], s['bottle_ml'], s['pee'], s['poop'], s['sleep_min'], s['med']),
                         (2, 15, 120, 1, 1, 90, 1))
        self.assertEqual(s['temp']['celsius'], 36.8)
        self.assertEqual(s['growth'], {'ts': DAY + 8000, 'weight_kg': 6.4})
        last = carelog.summary(self.db, DAY + 86399, 1, now=DAY + 86399)['last_feed']
        self.assertEqual(last['id'], items[6]['id'])
        self.assertEqual(last['data']['ml'], 120)

        updated = carelog.update_record(self.db, feed['id'], dict(ts=DAY + 1000, kind='feed',
                                       data={'mode': 'bottle', 'type': 'mixed', 'ml': 60}, note=''), now=BASE + 8000)
        self.assertEqual(updated['data'], {'mode': 'bottle', 'spit': False, 'type': 'mixed', 'ml': 60})
        carelog.delete_record(self.db, feed['id'])
        with self.assertRaises(LookupError):
            carelog.delete_record(self.db, feed['id'])
        with self.assertRaises(LookupError):
            carelog.update_record(self.db, 9999, dict(ts=DAY, kind='pee', data={'amt': 'mid'}), now=BASE)
        with self.assertRaises(ValueError):
            carelog.delete_record(self.db, '1')

    def test_days_and_ongoing_sleep(self):
        # 00:00 local boundary: 1 s before belongs to the previous local day
        self.add('pee', {'amt': 'mid'}, DAY - 1)
        self.add('feed', {'mode': 'breast', 'side': 'both', 'minutes': 20}, DAY + 60)
        sleep = self.add('sleep', {'ongoing': True, 'place': 'bed'}, DAY + 3600)
        data = carelog.summary(self.db, DAY + 3600 + 45 * 60, 2, now=DAY + 3600 + 45 * 60)
        self.assertEqual([d['date'] for d in data['days']], ['2026-12-19', '2026-12-20'])
        self.assertEqual((data['days'][0]['pee'], data['days'][0]['feed_cnt']), (1, 0))
        self.assertEqual((data['days'][1]['feed_cnt'], data['days'][1]['breast_min'], data['days'][1]['sleep_min']), (1, 20, 45))
        # long ongoing sleep is capped at one day
        cap = carelog.summary(self.db, DAY + 86399, 1, now=DAY + 3600 + 30 * 3600)['days'][0]
        self.assertEqual(cap['sleep_min'], 1440)
        # starting another ongoing sleep closes the previous one
        carelog.init(self.db)
        second = self.add('sleep', {'ongoing': True}, DAY + 3600 + 120 * 60)
        first_now = [x for x in carelog.list_records(self.db, DAY, DAY + 86400) if x['id'] == sleep['id']][0]
        self.assertEqual(first_now['data'], {'place': 'bed', 'ongoing': False, 'minutes': 120})
        self.assertTrue(second['data']['ongoing'])
        with self.assertRaises(ValueError):
            carelog.summary(self.db, DAY, 32, now=BASE)
        with self.assertRaises(ValueError):
            carelog.summary(self.db, 'x', 1, now=BASE)

    def test_multi_baby_isolation(self):
        self.add('feed', {'mode': 'breast', 'side': 'left', 'minutes': 10}, DAY + 100)
        second = carelog.save_profile(self.db, dict(name='二宝', birthday='', sex=''), now=BASE)
        carelog.select_profile(self.db, second['id'])
        self.add('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 80}, DAY + 200)
        s = carelog.summary(self.db, DAY + 86399, 1, now=DAY + 86399)
        self.assertEqual((s['days'][0]['feed_cnt'], s['days'][0]['bottle_ml'], s['days'][0]['breast_min']), (1, 80, 0))
        first = carelog.list_records(self.db, DAY, DAY + 86400, baby=1)
        self.assertEqual([x['data']['mode'] for x in first], ['breast'])
        with self.assertRaises(ValueError):
            carelog.list_records(self.db, DAY, DAY + 86400, baby=999)
        with self.assertRaises(ValueError):
            carelog.list_records(self.db, DAY, DAY)

    def test_call_routes(self):
        now = DAY + 7200
        added = carelog.call('POST', '/care', None, dict(op='add', record=dict(ts=DAY + 3600, kind='feed',
                          data={'mode': 'breast', 'side': 'left', 'minutes': 14}, note='')), self.db, now=now)
        rid = added['item']['id']
        q = parse_qs('from=%d&end=%d' % (DAY, DAY + 86400))
        self.assertEqual(len(carelog.call('GET', '/care/records', q, None, self.db, now=now)['items']), 1)
        # An explicit end bound must exclude later records in the same query window.
        q_before = parse_qs('from=%d&end=%d' % (DAY - 86400, DAY))
        self.assertEqual(carelog.call('GET', '/care/records', q_before, None, self.db, now=now)['items'], [])
        self.assertEqual(carelog.call('GET', '/care/records', parse_qs('days=1'), None, self.db, now=now)['items'][0]['id'], rid)
        s = carelog.call('GET', '/care/summary', parse_qs('days=1'), None, self.db, now=now)
        self.assertEqual(s['days'][-1]['breast_min'], 14)
        self.assertEqual(carelog.call('GET', '/care/profiles', {}, None, self.db, now=now)['active'], 1)
        self.assertEqual(carelog.call('POST', '/care', None, dict(op='delete', id=rid), self.db, now=now)['ok'], True)
        self.assertEqual(carelog.call('GET', '/care/records', q, None, self.db, now=now)['items'], [])
        for method, path, query, body in [
            ('GET', '/care/records', parse_qs('end=abc'), None),
            ('GET', '/care/records', parse_qs('end=%d&from=%d' % (DAY, DAY + 400 * 86400)), None),
            ('GET', '/care/records', parse_qs('days=400'), None),
            ('GET', '/care/summary', parse_qs('days=x'), None),
            ('GET', '/care/other', {}, None),
            ('POST', '/care', None, dict(op='hack')),
            ('POST', '/care', None, dict(op='add', record={'ts': DAY, 'kind': 'feed', 'data': {}})),
            ('POST', '/other', None, {}),
            ('GET', '/care', None, None),
        ]:
            with self.subTest(method=method, path=path):
                with self.assertRaises(ValueError):
                    carelog.call(method, path, query, body, self.db, now=now)


if __name__ == '__main__':
    unittest.main()
