"""One day of read-only, local handover data. No raw records, notes, AI or media."""
from .diary import date8, fmt_minutes, fmt_seconds, time8
from .alerts import GROUP


def assemble(day, reminders):
    date = day['date']
    care = day['care']
    summary = care['summary']
    activity = day['activity']
    care_ok = day['care_supported']
    clip_ok = not day['clips_error']
    alerts = [r for r in reminders if r['kind'] != 'test' and date8(r['ts']) == date]
    groups = {}
    for item in sorted(alerts, key=lambda r: -r['ts']):
        row = groups.setdefault(item['kind'], dict(title=item['title'], count=0,
                                time=time8(item['ts']), unread=0))
        row['count'] += 1
        row['unread'] += int(not item['read'])

    def last(*kinds):
        return next((r['time'] for r in reversed(care['records']) if r['kind'] in kinds), '')

    care_rows = []
    if care_ok:
        for label, key, unit in [('喂奶', 'feed_cnt', '次'), ('瓶喂', 'bottle_ml', 'ml'),
                                 ('亲喂', 'breast_min', ''), ('睡眠', 'sleep_min', ''),
                                 ('小便', 'pee', '次'), ('大便', 'poop', '次'), ('用药', 'med', '次')]:
            n = summary[key]
            if n:
                care_rows.append([label, f'{n} {unit}' if unit else fmt_minutes(n)])
        for label, kinds in [('最近一次喂奶', ('feed',)), ('最近一次排便', ('poop',)),
                             ('最近一次睡眠记录', ('sleep',))]:
            stamp = last(*kinds)
            if stamp:
                care_rows.append([label, stamp])
    movement = []
    events = []
    if activity and (activity['seconds'] or activity['stats']):
        events = [[row['label'], f"{row['count']} 次"] for row in activity['stats']
                  if GROUP.get(row['kind']) in ('movement', 'view', 'sound')]
        movement = [['有效跟踪', fmt_seconds(activity['seconds']) if activity['seconds'] else '暂无时长'],
                    ['活动段', str(activity['body'])], ['扭头', str(activity['head']) + ' 次'],
                    ['挥手', str(activity['hand']) + ' 次'], ['踢腿', str(activity['leg']) + ' 次']]
        if activity['peak']:
            movement.append(['活动集中时段', activity['peak']['label']])
    clips = [dict(id=c['id'], time=c['time'], title='、'.join(c['labels']) or '事件录像',
                  duration=fmt_seconds(c['duration_s'])) for c in reversed(day['clips'])]
    return dict(date=date, today=day['today'], weekday=day['weekday'], demo=day['demo'],
                generated=time8(day['generated_at']), baby=day['baby'],
                care=care_rows, care_count=len(care['records']) if care_ok else None,
                care_hint='' if care_ok else day['care_hint'] or '照护记录暂不可用',
                movement=movement, events=events, clips=clips, clips_error=day['clips_error'],
                alerts=list(groups.values()), alert_count=len(alerts),
                unread=sum(g['unread'] for g in groups.values()),
                disclaimer=day['disclaimer'])
