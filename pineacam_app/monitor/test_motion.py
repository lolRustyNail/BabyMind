from motion import Motion
def sample(n,action):
    p=[[320,320] for _ in range(17)]
    p[1],p[2]=[350,280],[290,280]
    p[5],p[6]=[420,350],[220,350]
    p[11],p[13],p[15]=[360,380],[360,450],[360,530]
    if n>=35:p[action][0]+=100
    return sum(p,[])
for j,kind in [(0,'head'),(9,'hand'),(15,'leg')]:
    m=Motion()
    hits=[]
    for n in range(100):
        hits.extend(m.update(n/40,sample(n,j))[1])
    print(kind,hits)
    assert hits==[kind,'body']
    assert not m.update(2.5,[])[1]
    for n in range(100):
        assert not m.update(2.55+n/40,sample(0,j))[1]
print('OK')

