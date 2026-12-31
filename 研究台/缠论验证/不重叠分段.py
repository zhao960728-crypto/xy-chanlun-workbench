"""B13。冻结全部方案，等长不重叠分段核对顺向是否更稳定。不重新训练或挑选阈值。"""
from __future__ import annotations
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
import argparse,math,numpy as np
from 抢先核算 import (VENUES,COINS,PLANS,MAIN,INTERVALS,DAY,BOTH,TYPES,POINTS,LAG,STUDY,stamp,checked,
                    digest,dump,table,read_csv,rounded,pct,load,segmented,margins,write_gzip,END)
LONG,OOS,RECENT=MAIN
START,CUT=INTERVALS[LONG]
HOLD=INTERVALS[OOS][0]
TERMS=(58,116,232)

def blocks():
    for n in TERMS:
        # 不把近期拆入长期，用 9 月 1 日作固定的长期结束日。
        b=CUT;i=1
        while b-n*DAY>=START:
            a=b-n*DAY
            yield n,i,a,b,'整段'
            i+=1;b=a
        for key,lo in [(LONG,START),(OOS,HOLD)]:
            hi=CUT-(CUT-lo)//(n*DAY)*n*DAY
            if hi>lo:yield n,0,lo,hi,key+'余段'
    yield 116,0,CUT,END,RECENT
    yield 0,0,START,CUT,LONG
    yield 0,0,HOLD,CUT,OOS

def change(v,q):return rounded(v-q) if v is not None and q is not None else None

def calc(item,books,formal,delayed,ref):
    n,i,a,b,category=item
    f,c,ripe,early=segmented(books,formal,a,b)
    groups=n==116 or category in MAIN
    regular=margins({'分期':category},f,c,ripe,early,groups)
    counts={}
    for r in regular:
        name,g=r['方案'],r['分组']
        if category in MAIN:
            old=ref[category,g,name]
            for col,val in r.items():assert str(val if val!=None else '')==old[col],(r,col,old[col])
        k=g,name
        payments=[x for x in ripe[name].values() if x.matches(g)]
        assert len(payments)==r['满期']
        new=sum(delayed[x.key,x.src] for x in payments)
        baseline=counts.setdefault(g,pct(new,r['满期']))
        row={j:v for j,v in r.items() if not j.startswith('共同早')}
        row.update(迟五分等长=new,迟五分等长率=pct(new,r['满期']),迟五分等长率差=change(pct(new,r['满期']),baseline))
        yield dict(段长=n,倒序=i,起日=stamp(a)[:10],止日前=stamp(b)[:10],天数=(b-a)//DAY,完整前推=int(a>=HOLD and b<=CUT and category=='整段'),**row)

def dist(seq):
    y=np.asarray(seq,dtype=float)
    return {'均值':rounded(np.mean(y)), '标准差':rounded(np.std(y,ddof=1)) if len(y)>1 else None,
            '最低':rounded(np.min(y)), '低十分位':rounded(np.quantile(y,.1)),'最高':rounded(np.max(y))}

def assess(rows):
    group=defaultdict(list)
    for r in rows:
        if r['分期']!='整段':continue
        for label in (LONG,OOS):
            if label==OOS and not r['完整前推']:continue
            key=(r['段长'],label,r['分组'],r['方案'])
            group[key].append(r)
    for (period,label,g,rule),seq in group.items():
        compare=group[period,label,g,'Q']
        usable=[(x,y) for x,y in zip(seq,compare,strict=True) if x['顺向率差']!=None and x['确认率差']!=None and x['覆盖率差']!=None]
        if not usable:continue
        a,b=zip(*usable)
        diff=[x['顺向率差'] for x in a]
        def n(fn):return sum(int(fn(x)) for x in a)
        def good(x):return x['顺向率差']>0
        def triple(x):return good(x) and x['迟两分等长率差']>0 and x['迟五分等长率差']>0
        def signal(x):return x['确认率差']>=0 and x['覆盖率差']>=0
        def hold(x):return signal(x) and x['全体平均早分钟差']>=0 and x['十顺净增']>=0 and not x['丢失原覆盖']
        ds=dist([r['顺向率'] for r in a]);old=dist([r['顺向率'] for r in b])
        extras={}
        for k in ds:
            extras[k]=ds[k]
            extras[k+'差']=change(ds[k],old[k])
        yield dict(段长=period,时段=label,分组=g,方案=rule,整段=len(seq),可比=len(a),
            段内最少满期=min(x['满期'] for x in a),提高=n(good),持平=n(lambda x:x['顺向率差']==0),下降=n(lambda x:x['顺向率差']<0),
            增超零点一=n(lambda x:x['顺向率差']>.1),迟二提高=n(lambda x:x['迟两分等长率差']>0),
            迟五提高=n(lambda x:x['迟五分等长率差']>0),三时距均提高=n(triple),
            确认下降=n(lambda x:x['确认率差']<0),覆盖下降=n(lambda x:x['覆盖率差']<0),
            丢原覆盖=n(lambda x:x['丢失原覆盖']>0),提前减少=n(lambda x:x['全体平均早分钟差']<0),十顺减少=n(lambda x:x['十顺净增']<0),
            提高且准度覆盖不降=n(lambda x:good(x) and signal(x)),提高且守住其余=n(lambda x:good(x) and hold(x)),
            三时距提高且守住其余=n(lambda x:triple(x) and hold(x)),段内最大退步=min(diff),段内最大提高=max(diff),
            改善中位=rounded(np.median(diff)),**extras)

def go(job,study,out):
    out.mkdir(exist_ok=False,parents=True)
    detail=[];summary=[];test=0
    index=list(read_csv(job/'aheadperf/时距.csv'))
    checked_late={(x['平台'],int(x['偏移']),x['分期'],x['方案']):x for x in read_csv(study/'clock-independent/延迟比较.csv')}
    for v in VENUES:
        for s in range(5):
            ref={(r['分期'],r['分组'],r['方案']):r for r in index if r['平台']==v and int(r['偏移'])==s}
            data,formal,actions=load(job,study,v,s)
            price={}
            for x in checked(job/'ahead12',f'{v}-{s}-动作.csv.gz'):
                k=(x['币'],x['编号'],x['跟随']),x['来源']
                assert actions[k].t==int(x['时间'])
                if len(x['方向组合'])==3:price[k]=int(x['方向组合'][2])
            assert len(price)==len(actions)
            rows=[]
            for window in blocks():
                for r in calc(window,data,formal,price,ref):
                    if r['分期'] in MAIN and r['分组']==BOTH:
                        late=checked_late[v,s,r['分期'],r['方案']]
                        assert r['迟五分等长']==int(late['迟五分顺']) and r['满期']==int(late['满期'])
                        test+=1
                    rows.append(dict(平台=v,偏移=s,**r))
            small=[dict(平台=v,偏移=s,**r) for r in assess(rows)]
            print(v,s,len(rows),len(small),flush=True)
            detail.extend(rows);summary.extend(small)
    assert test==240
    assert sum(r['段长']==116 and r['时段']==LONG and r['分组']==BOTH for r in summary)==80
    write_gzip(out/'跨段逐组.csv.gz',detail)
    for name,seq in [('主钟逐段',[r for r in detail if r['分组']==BOTH and r['偏移']==0 and r['段长']==116]),
                     ('主钟稳定性',[r for r in summary if r['偏移']==0 and r['分组']==BOTH]),('所有组合',summary)]:
        table(out/(name+'.csv'),seq)
    dump(out/'核验.json',dict(版本='B13',逐段=len(detail),总体=len(summary),输入对照=test,代码=digest(Path(__file__)),
        文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('BLOCK_PASS',len(detail),len(summary),test)

if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--study',type=Path,default=STUDY)
    go(**vars(p.parse_args()))
