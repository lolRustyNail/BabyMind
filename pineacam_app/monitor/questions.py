"""Read-only queries. Only numeric time bounds reach SQLite."""
from contextlib import closing
import time, re, sqlite3, json
from collections import Counter

LABELS={'head':'扭头','hand':'挥手','leg':'踢腿','body':'活动段','turnL':'左转','turnR':'右转',
        'handL':'左手活动','handR':'右手活动','legL':'左腿活动','legR':'右腿活动',
        'nearL':'左手近脸','nearR':'右手近脸','multi':'多人入镜','roll':'疑似翻身','lift':'疑似抱起',
        'nose':'鼻部点位不清','hidden':'鼻眼点位丢失','near':'持续手近脸','view':'画面不清',
        'shift':'取景变化','back':'疑似背对镜头','edge':'靠近看护区域边缘','away':'目标不可见',
        'quiet':'持续低活动','resume':'恢复活动','still':'长时间低活动','sound':'声音提示',
        'gap':'低活动观察中断'}
WHY={'turns':'8 秒内出现至少 3 次扭头候选','burst':'活动强度连续至少 0.6 秒达到 55',
     'hidden':'跟踪中鼻眼点位持续无法确认','multi':'检测到多人入镜',
     'lift':'多人入镜后原目标消失或明显放大并移动，疑似抱起','roll':'正面转为侧面或背面候选','manual':'有人点击了“标记此刻”',
     'nose':'鼻部点位连续至少 2.5 秒未检出，仍可见眼部点位','near':'持续检测到手腕靠近鼻部点位',
     'view':'画面过暗、缺乏纹理或疑似静帧','shift':'画面边缘与初始取景差异较大',
     'back':'肩髋方向反转，鼻眼点位未检出','away':'原跟踪目标持续不可见',
     'edge':'肩部中心持续接近看护区域边缘','sound':'疑似哭声或持续高音，可能来自其他声源'}
def fmt(t):
    return time.strftime('%m-%d %H:%M:%S',time.gmtime(t+28800))

def stats(start,end):
    assert type(start)==type(end)==int and 0<end-start<=86400
    with closing(sqlite3.connect('file:events.db?mode=ro',uri=True)) as con:
        rows=con.execute('SELECT ts,kind FROM events WHERE ts>=? AND ts<? ORDER BY ts',(start,end)).fetchall()
    counts=Counter(k for ts,k in rows)
    buckets=Counter((ts-start)//1200 for ts,k in rows if k=='body')
    peak=buckets.most_common(1)
    return dict(counts=counts,peak=peak[0] if peak else None,last=rows[-1] if rows else None,
                latest={k:ts for ts,k in rows})

def window(q,now):
    day=now-(now+28800)%86400
    if re.search('明天|上周|本周|星期|周末|月|最近几天|过去几天|[0-9]+天|[0-9]+[点时:]|[一二三四五六七八九十]+点',q):
        raise ValueError
    m=re.search(r'(?:最近|过去|近)(\d+)(分钟|小时)',q)
    if m:
        seconds=int(m[1])*(60 if m[2]=='分钟' else 3600)
        if not 0<seconds<=86400:raise ValueError
        return now+1-seconds,now+1
    if '一小时' in q or '一个小时' in q:return now-3599,now+1
    if '半小时' in q:return now-1799,now+1
    if re.search('分钟|小时|一周|上个|星期|周[一二三四五六日]|[0-9]+分',q):raise ValueError
    if '昨天' in q or '昨晚' in q:day-=86400
    if '前天' in q or '前晚' in q:day-=172800
    for text,a,b in [('早上',6,12),('上午',6,12),('中午',12,14),('下午',12,18),('晚上',18,24),('昨晚',18,24),('前晚',18,24),('凌晨',0,6)]:
        if text in q:return day+a*3600,min(now+1,day+b*3600)
    if '刚才' in q:return now-299,now+1
    return day,min(now+1,day+86400)

def answer(data,items,query=stats,rank=None,now=None):
    q=data.get('q','')
    if not isinstance(q,str) or not 0<len(q.strip())<=120:raise ValueError
    q=''.join(q.split())
    # 「提醒」 is a notification. Its final character does not refer to waking up.
    state_words=q.replace('提醒','通知')
    now=int(time.time()) if now is None else now
    engine='本地规则'
    def result(text,source='',clip=None):
        return dict(answer=text,source=source,engine=engine,clip=clip)
    if re.search('呼吸|窒息|发育|生病|正常吗|危险|安全|缺氧|健康|病因|诊断',q):
        return result('现有记录不能判断健康或安全状况，请直接查看宝宝。')
    if not data.get('id') and re.search('昨晚.*前晚|前晚.*昨晚|今天.*昨天|昨天.*今天',q):
        if not re.search('活动|动了|翻身|挥手|踢腿',q) or re.search('睡|醒|哭|吃|奶',state_words):
            return result('可以比较两个时段的活动段、翻身候选、挥手或踢腿记录。')
        night='昨晚' in q
        label='昨晚' if night else '今天'
        a,b=window(label,now)
        key=next((k for w,k in [('翻身','roll'),('挥手','hand'),('踢腿','leg')] if w in q),'body')
        values=[query(a-shift,b-shift)['counts'] for shift in (0,86400)]
        source=fmt(a)+' 至 '+fmt(b-1)+' 与前一天同期 · 北京时间'
        if not all(values):return result('至少一个时段没有事件记录，无法比较。',source)
        return result(f"{LABELS[key]}记录数为{label} {values[0].get(key,0)}，前一天同期 {values[1].get(key,0)}。离线和跟踪时长会影响结果。",source)
    try:a,b=window(q,now)
    except ValueError:return result('暂支持今天、昨天、前天、上午、下午和最近 N 分钟或小时（最多 24 小时）。')
    if b<=a:return result('这个时段还未开始。')
    selected=data.get('id')
    if not selected and re.search('喝奶|喂奶|吃|尿|饿',q):return result('现有事件表没有这类信息，无法判断。')
    if not selected and re.search('醒|睡|哭|安静|低活动',state_words):
        key='sound' if '哭' in q else 'resume' if '醒' in state_words else 'quiet'
        report=query(a,b)
        stamp=report.get('latest',{}).get(key)
        answer='无法判断哭声来源。' if key=='sound' else '仅凭活动无法判断睡眠和清醒。'
        if stamp:
            answer+=f"{LABELS[key]}有 {report['counts'][key]} 次，最近在 {fmt(stamp)}。"
        else:answer+='这段时间没有对应记录，功能可能未开启或未跟踪。'
        return result(answer,'候选事件 · '+fmt(a)+' 至 '+fmt(b-1))
    if not selected and re.search('遮挡|口鼻|鼻子',q):
        counts=query(a,b)['counts']
        return result(f"鼻眼点位丢失 {counts.get('hidden',0)} 次，鼻部点位不清 {counts.get('nose',0)} 次。点位不能判断口鼻是否被挡，请核对原片与现场。",
                      '可见性记录 · '+fmt(a)+' 至 '+fmt(b-1))
    if not selected and re.search('为什么提醒|为什么通知|提醒原因|通知原因|为何提醒|为何通知',q):
        r=query(a,b)
        ts,k=max(((ts,k) for k,ts in r.get('latest',{}).items() if k in WHY),default=(None,None))
        if not ts:return result('这个时段没有找到能解释提醒的候选事件。')
        clip=next((m['id'] for m in items if k in m['why'] and abs(m['ts']-ts)<=1),None)
        return result(f"{fmt(ts)} 的候选原因是{WHY[k]}。具体通知级别由终端设置决定。",'最近的触发候选',clip)
    if selected or re.search('录像|录制|视频|片段|触发|回放',q):mode=0
    elif re.search('最活跃|高峰|最频繁|最明显|最多|最爱动|最热闹|动得最|最忙|哪个时段',q):mode=1
    elif re.search('发生了什么|最近一次|上一次|最后一次|最新动作',q):mode=3
    elif re.search('扭头|摇头|转头|转脸|挥手|手|腿|脚|抱起|翻身|活动|入镜|动了|动作|总结|统计|情况|左转|右转',q):mode=2
    else:mode=4
    if rank:
        try:
            guess=rank(q)
            if guess==mode:engine='MiniCPM · 本地核对'
            elif mode==4 and guess in (0,1,2,3) and re.search('宝宝|小家伙|动|刚才|录|观察',q) and not re.search('奶|哭|睡|尿|吃|饿',q):
                mode=guess
                engine='MiniCPM · 意图推测'
        except Exception:pass
    if mode==4:return result('我能查录像触发原因、活动高峰、动作次数和最近事件。请指定一个问题。')
    if mode==0:
        bounded=any(k in q for k in ('今天','昨天','前天','分钟','小时','上午','下午','晚上','昨晚','早上','凌晨','中午','刚才'))
        clips=[m for m in items if (m['id']==selected if selected else (not bounded or a<=m['ts']<b))]
        if not clips:return result('没有找到匹配的已保存片段。录制中、已清理或未开启录像时可能查不到。','录像索引'+(' · '+fmt(a)+' 至 '+fmt(b-1) if bounded else ''))
        if not selected and re.search('几段|多少段|几次|多少次',q):
            return result('当前匹配到 '+str(len(clips))+' 段已保存录像。','录像索引 · '+(fmt(a)+' 至 '+fmt(b-1) if bounded else '全部保留片段'))
        m=max(clips,key=lambda x:x['ts'])
        t=m['ts']
        why='、'.join(WHY.get(k,'其他触发') for k in m['why'])
        a=t+m['first']//1000
        b=t+m['last']//1000+1
        c=query(a,b)['counts']
        context='，'.join(LABELS[k]+str(c[k])+'次' for k in ('head','hand','leg') if c.get(k))
        text=('这段' if selected else '最近保存的')+'录像于 '+fmt(t)+' 触发，原因是'+why+'。'
        if context:text+='片段附近还记录到'+context+'。'
        return result(text+'这里只解释触发条件，未分析录像画面。','录像标签及事件表 · '+fmt(a)+' 至 '+fmt(b-1),m['id'])
    r=query(a,b)
    source='板端候选事件 · '+fmt(a)+' 至 '+fmt(b-1)+'（北京时间）'
    if not r['counts']:return result('这个时段没有事件记录。无法区分安静、未跟踪或离线。',source)
    if mode==1 and re.search('扭头|挥手|踢腿|转头|左右手',q):return result('当前高峰只按活动段计算，不能据此比较单项动作。',source)
    if mode==1:
        if not r['peak']:return result('未记录到活动段，无法确定高峰。',source)
        bucket,n=r['peak']
        t=a+bucket*1200
        return result('活动段最多的时段从 '+fmt(t)+' 到 '+fmt(min(b,t+1200)-1)+'，共 '+str(n)+' 段。按 20 分钟分组，并列取最早一段。',source)
    if mode==3 and re.search('手|脚|腿|头|翻身|抱起',q):return result('暂时只支持最近一条综合事件，或按时段统计指定动作。',source)
    if mode==3:
        t,k=r['last']
        return result('最近一条记录是 '+fmt(t)+' 的'+LABELS.get(k,'其他活动')+'。',source)
    keys=[]
    for word,k in [('左手','handL'),('右手','handR'),('左腿','legL'),('右腿','legR'),('左脚','legL'),('右脚','legR'),('左转','turnL'),('右转','turnR'),('翻身','roll'),('抱起','lift'),('入镜','multi')]:
        if word in q:keys.append(k)
    if re.search('近脸|摸脸|碰脸|揉脸',q):keys=['nearL','nearR']
    if re.search('扭头|转头|摇头|转脸|摇.*头|扭.*头',q):keys.append('head')
    if '手' in q and not any(k.startswith(('hand','near')) for k in keys):keys.append('hand')
    if re.search('腿|脚',q) and not any(k.startswith('leg') for k in keys):keys.append('leg')
    keys=keys or ['body','head','hand','leg']
    return result('记录到'+'、'.join(LABELS[k]+' '+str(r['counts'].get(k,0))+(' 段' if k=='body' else ' 次') for k in dict.fromkeys(keys))+'。仅统计已检测事件，漏检或离线会影响结果。',source)




