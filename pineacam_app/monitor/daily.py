import sqlite3,time,datetime

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS coverage(day TEXT PRIMARY KEY,seconds REAL);
    CREATE TABLE IF NOT EXISTS reports(day TEXT PRIMARY KEY,stamp INTEGER,choice INTEGER);
    """)
    db.commit()

def day(ts):
    return datetime.datetime.fromtimestamp(ts+28800,datetime.timezone.utc).date().isoformat()

def save(db,now,seconds):
    cutoff=day(now-6*86400)
    db.execute('INSERT INTO coverage VALUES(?,?) ON CONFLICT(day) DO UPDATE SET seconds=seconds+excluded.seconds',(day(now),seconds))
    db.execute('DELETE FROM coverage WHERE day<?',(cutoff,))
    db.execute('DELETE FROM reports WHERE day<?',(cutoff,))
    db.commit()

def summaries():
    now=int(time.time())
    start=now-(now+28800)%86400
    result=[]
    with sqlite3.connect('events.db') as con:
        for i in range(7):
            t=start-i*86400
            date=day(t)
            coverage=con.execute('SELECT seconds FROM coverage WHERE day=?',(date,)).fetchone()
            stats=dict(con.execute('SELECT kind,count(*) FROM events WHERE ts>=? AND ts<? GROUP BY kind',(t,t+86400)))
            if not coverage and not stats and i:continue
            peak=con.execute("SELECT (ts-?)/3600,count(*) FROM events WHERE kind='body' AND ts>=? AND ts<? GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 1",(t,t,t+86400)).fetchone()
            report=con.execute('SELECT stamp,choice FROM reports WHERE day=?',(date,)).fetchone()
            result.append(dict(date=date,stats=stats,peak=peak,seconds=int(coverage[0]) if coverage else None,report=report))
    return result

def publish(data):
    date=data['date']
    choice=data['choice']
    if date not in [r['date'] for r in summaries()] or type(choice)!=int or choice not in range(3):raise ValueError
    with sqlite3.connect('events.db') as con:
        con.execute('INSERT OR REPLACE INTO reports VALUES(?,?,?)',(date,int(time.time()),choice))

