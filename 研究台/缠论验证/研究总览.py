"""把不同首报分支、参照币与五种提示的已核历史表合在一张离线索引里。"""
from __future__ import annotations
import argparse,json,csv,gzip
from pathlib import Path
from datetime import datetime,timezone
from 分型样本 import POINTS,TURN,EXT,BOTH,ms,LAG,spans,read_csv,ratio,digest
from 共同路径 import H
from 五种提示 import FIVE,Q,VENUES,CELLS

HERE=Path(__file__).resolve().parent
FIELDS='满期 顺向 命中 提前覆盖 正式点 全体平均早分钟 平均等待分 晚两分同截止顺向 晚两分等长顺向 均值bp 新增 丢失 命中提前中位分 正式滞后中位根 正式滞后九成分位根 可比推迟 可比原顺向 可比同截止顺向'.split()


def day(ms):
    return datetime.fromtimestamp(ms/1000,tz=timezone.utc).strftime('%Y-%m-%d')


def numbers(r,fields):
    return [None if r[field]=='' else int(r[field]) if r[field].isdigit() else float(r[field]) for field in fields]


def build(job,target):
    pts=(BOTH,*POINTS)
    terms={k:' 与 '.join(day(a)+' 至 '+day(b) for a,b in v) for k,v in spans().items()}
    clocks={};shifts={};paths={};ci={};clock_ci={};sources={}
    def rows(name):
        f=job/name
        sources[name]=digest(f)
        return read_csv(f)
    def values(name,folder):
        x=json.loads((job/folder/'指纹.json').read_bytes())
        assert x['输出'][name+'.csv']==digest(job/folder/(name+'.csv'))
        return rows(folder+'/'+name+'.csv')
    out=job/'compare5'
    expected=json.loads((out/'对照检查.json').read_bytes())['输出']
    assert digest(out/'分格明细.csv')==expected['分格明细.csv']
    for r in rows('compare5/分格明细.csv'):
        k='/'.join(r[f] for f in ('平台','分期','点型','行情'))
        a=clocks.setdefault(k,{})
        assert r['方案'] not in a
        a[r['方案']]=numbers(r,FIELDS)
        for win,n,rate in (('顺向','满期','顺向率'),('命中','满期','确认率'),('提前覆盖','正式点','覆盖率'),
                           ('晚两分同截止顺向','满期','晚两分同截止率'),('晚两分等长顺向','满期','晚两分等长率')):
            assert ratio(int(r[win]),int(r[n]))==numbers(r,[rate])[0]
    assert len(clocks)==len(terms)*len(VENUES)*len(CELLS)
    assert all(tuple(x)==FIVE for x in clocks.values())
    for v in VENUES:
        tag=v[0]
        prefix='x1/复核/' if tag=='O' else 'detail-c/'
        for r in rows(prefix+('五种起点.csv' if tag=='O' else '分桶重算.csv')):
            if not r['平台'].startswith(v) or r['行情']!=BOTH or r['分期'] not in terms:continue
            if r['阶段'] not in (TURN,EXT) or r['分组'] not in pts:continue
            k='/'.join((v,r['分期'],r['阶段'],r['分组']))
            group=shifts.setdefault(k,[None]*5)
            n=int(r['偏移分钟'])
            assert 0<=n<5 and group[n] is None
            group[n]=numbers(r,['满期','顺向','命中','已提前','正式点'])
        for r in rows(prefix+'分桶区间.csv'):
            if r['平台'].startswith(v) and r['分组'] in pts and r['分期'] in terms and r['下限pp']:
                ci['/'.join((v,r['分期'],TURN,r['分组']))]=numbers(r,['下限pp','上限pp'])
        for r in values('各时点','p1'+tag):
            if r['方案']!=Q:continue
            g=r['分组'].split('·')
            if g[0] not in (TURN,EXT) or len(g)>2:continue
            p=g[1] if len(g)>1 else BOTH
            if p not in pts:continue
            k='/'.join((v,r['分期'],g[0],p))
            n=int(r['满期'])
            j=H.index(int(r['分钟']))
            group=paths.setdefault(k,[None]*len(H))
            assert group[j] is None and n==shifts[k][0][0]
            if H[j]==30:
                assert int(r['顺向'])==shifts[k][0][1]
                assert int(r['确认数'])==shifts[k][0][2]
            peers=[]
            for col in ('另一币同向率','差值为正率'):
                hits=round(float(r[col])*n/100)
                assert abs(hits*100/n-float(r[col]))<1e-6
                peers.append(hits)
            group[j]=[int(r['顺向']),*peers]
        for p,f in (('g2'+tag+'-final','早报'),('u1'+tag,'')):
            for r in values('配对',p):
                if r['方案'] not in FIVE or r['方案']==Q:continue
                if not f and (r['方案']!='收盘越界' or r['对照']!=Q):continue
                if not r[f+'下限pp']:continue
                key='/'.join((v,r['分期'],r['方案']))
                assert key not in clock_ci
                clock_ci[key]=numbers(r,[f+'下限pp',f+'上限pp'])
    assert len(shifts)==len(terms)*len(pts)*len(VENUES)*2
    for k,s in shifts.items():
        assert all(r is not None for r in s)
        if s[0][0]:
            assert all(row is not None for row in paths[k])
        else:assert k not in paths
        v,t,b,p=k.split('/')
        if b==TURN:
            ext=shifts['/'.join((v,t,EXT,p))]
            q=clocks['/'.join((v,t,p,BOTH))][Q]
            assert all(q[j]==ext[0][j]+s[0][j] for j in range(4)) and q[4]==s[0][4]==ext[0][4]
    shifted={};w2={};joint={}
    for v in VENUES:
        src='w1'+v[0]
        config=json.loads((job/src/'时钟检查.json').read_bytes())
        for phase in range(1,5):
            name=str(phase)+'-分格.csv'
            assert config['输出'][name]==digest(job/src/name)
            for r in rows(src+'/'+name):
                key='/'.join(r[f] for f in ('平台','分期','点型','行情'))
                assert key in clocks and int(r['偏移分钟'])==phase
                bucket=shifted.setdefault(key,{}).setdefault(r['方案'],[])
                assert len(bucket)+1==phase
                bucket.append(numbers(r,FIELDS))
        for row in rows('w2'+v[0]+'-full/主表.csv'):
            if row['方案']=='W2':
                w2[v+'/'+row['分期']]=numbers(row,FIELDS)
        # 从两币原开收价复算三卖中同时下跌的确切条数。它仅用于事后说明。
        counts=[0,0,0,0]
        with gzip.open(job/('p1'+v[0])/'路径账.csv.gz','rt',encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                if r['方案']!=Q or r['原分支']!=TURN or r['点型']!='三卖':continue
                t=ms(r['时刻'])
                if not any(a<=t<=b-LAG for a,b in spans()['近期']):continue
                win=float(r['第30分收'])<float(r['次开'])
                other=float(r['参照第30分收'])<float(r['参照次开'])
                counts[0]+=1;counts[1]+=win;counts[2]+=other;counts[3]+=win and other
        k=v+'/近期/分型快验/三卖'
        assert counts[:2]==shifts[k][0][:2] and counts[2]==paths[k][H.index(30)][1]
        joint[v]=counts
        path='p1'+v[0]+'/路径账.csv.gz'
        sources[path]=digest(job/path)
    assert set(shifted)==set(clocks)
    assert all(set(s)==set(FIVE) and all(len(z)==4 for z in s.values()) for s in shifted.values())
    assert len(w2)==len(terms)*len(VENUES)
    fields=['正式点','已提前','至少早5分','至少早10分','至少早15分','至少早20分','至少早30分',
            '满期等待中位','满期等待九成分位','满期等至少30分','已覆盖提前中位']
    leads={};mins=(5,10,15,20,30)
    conf=json.loads((job/'leads/时长核对.json').read_bytes())
    assert conf['档位']==list(mins) and conf['输出']['提前时长.csv']==digest(job/'leads/提前时长.csv')
    for r in rows('leads/提前时长.csv'):
        k='/'.join(r[f] for f in ('平台','分期','点型','行情'))
        p=r['方案']
        z=numbers(r,fields)
        assert z[:7]==sorted(z[:7],reverse=True)
        reg=leads.setdefault(k,{})
        assert k in clocks and p not in reg
        if p in FIVE:
            b=clocks[k][p]
            assert b[4]==z[0] and b[3]==z[1] and b[0]==int(r['满期'])
        else:
            assert p in (TURN,EXT)
            if r['行情']==BOTH:
                original=shifts['/'.join((r['平台'],r['分期'],p,r['点型']))][0]
                assert original[3:5]==[z[1],z[0]]
        reg[p]=z
    assert set(leads)==set(clocks)
    for a in leads.values():
        assert len(a)==7
        assert all(a[Q][i]==a[TURN][i]+a[EXT][i] for i in range(1,7))
    trials={};cap='上限15分'
    for name in ('w3','w4O','w4B'):
        cfg='复核.json' if name=='w3' else '检查.json'
        f=name+'/主表.csv'
        assert json.loads((job/name/cfg).read_bytes())['输出']['主表.csv']==digest(job/f)
        for r in rows(f):
            if r.get('偏移分钟','0')!='0' or r['方案'] not in ('W3',cap,'收盘越界'):continue
            v,t,p=r['平台'],r['分期'],r['方案']
            key=v+'/'+t+'/'+p
            a=numbers(r,FIELDS)
            if p=='收盘越界' and t!='2023起':
                assert a==clocks['/'.join((v,t,BOTH,BOTH))]['收盘越界']
            if key in trials:assert trials[key]==a
            trials[key]=a
    assert len(trials)==2*(3*len(terms)+2)
    # L2 保留完全相同的一批正式点。锁定原起点，早报及补位价格仍按各自时钟计。
    joint_by_plan={};combined={}
    limits=json.loads((job/'l2/核验.json').read_bytes())
    assert limits['版本']=='L2' and limits['共同正式留边分钟']==LAG//60000
    assert limits['提前门槛分钟']==[1,*mins]
    assert all(digest(job/n)==h for n,h in limits['输入'].items())
    common=['共同正式',*[f'早{m}分{suffix}' for m in mins for suffix in ('','且顺向','且迟两分顺向')]]
    full='早报 早报顺向 仅正式 仅正式顺向 正式补位 补位顺向 全提示 全提示顺向'.split()
    for name,idx,cols in [('提前且顺向',joint_by_plan,common),('正式补位',combined,full)]:
        fname=name+'分格.csv'
        assert limits['输出'][fname]==digest(job/'l2'/fname)
        for r in rows('l2/'+fname):
            if int(r['偏移分钟'])!=0:continue
            k='/'.join(r[f] for f in ('平台','分期','点型','行情'))
            p=r['方案']
            entries=idx.setdefault(k,{})
            assert p not in entries
            a=entries[p]=numbers(r,cols)
            if name=='提前且顺向':
                assert a[0]+int(r['边缘未计'])==clocks[k][p][4]
                assert a[0]==entries[Q][0] and a[1::3]==sorted(a[1::3],reverse=True)
                for i in range(5):
                    h,w,y=a[1+3*i:4+3*i]
                    assert 0<=min(w,y)<=max(w,y)<=h<=min(a[0],leads[k][p][2+i])
            else:
                assert a[:2]==clocks[k][p][:2] and a[2:4]==entries[Q][2:4]
                assert a[0]+a[4]==a[6] and a[1]+a[5]==a[7]
        assert set(idx)==set(clocks) and all(set(e)==set(FIVE) for e in idx.values())
    payload=dict(ontime=joint_by_plan,combined=combined,common=common,full=full,trials=trials,leadFields=fields,leadMinutes=mins,leads=leads,shifted=shifted,study=w2,joint=joint,clocks=clocks,shifts=shifts,paths=paths,ci=ci,limits=clock_ci,
                 points=pts,dates=terms,minutes=H,plans=FIVE,fields=FIELDS,sources=sources)
    raw=json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    html=(HERE/'研究总览.html').read_text('utf8')
    assert html.count('{{payload}}')==1
    target.parent.mkdir(exist_ok=True,parents=True)
    with target.open('x',encoding='utf-8',newline='\n') as fp:
        fp.write(html.replace('{{payload}}',raw))
    print(target.name,target.stat().st_size,digest(target),len(paths),len(shifts),len(clocks)*len(FIVE))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    command=argparse.ArgumentParser(description=__doc__)
    for k in ('job','target'):command.add_argument(k,type=Path)
    build(**vars(command.parse_args()))
