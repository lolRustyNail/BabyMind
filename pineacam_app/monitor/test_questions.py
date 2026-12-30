from questions import answer,stats
import tempfile,os,sqlite3
from pathlib import Path
now=1704110400
old=Path.cwd()
with tempfile.TemporaryDirectory() as d:
    try:
        os.chdir(d)
        db=sqlite3.connect('events.db')
        db.execute('CREATE TABLE events(ts INT,kind TEXT)')
        db.executemany('INSERT INTO events VALUES(?,?)',[(now-5000,'leg'),(now-99,'body'),(now-20,'body'),(now-11,'hand'),(now-5,'leg')])
        db.commit()
        db.close()
        clips=[dict(id='abc',ts=now-10,why=['manual','multi'],first=-4900,last=9900)]
        def ask(q):return answer(dict(q=q),clips,now=now)['answer']
        assert '手 1 次' in ask('最近 30 分钟挥手几次？')
        assert '腿 2 次' in ask('今天踢腿几次？')
        assert '标记此刻' in ask('刚才为什么触发录像？')
        assert '2 段' in ask('最近10分钟什么时候最活跃？')
        assert '没有事件' in ask('昨天扭头几次')
        assert '踢腿' in ask('最近一次发生了什么？')
        assert '暂支持' in ask('最近 72 小时活动情况')
        assert '无法判断' in ask('今天睡了多久')
        print('questions OK')
    finally:os.chdir(old)

