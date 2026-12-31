"""主分型、时点与成交时段归因。所有时间 UTC，每个开盘价取自发报以后的完整记录。"""
from __future__ import annotations
from collections import defaultdict
import argparse
from pathlib import Path
import numpy as np
from 分型样本 import (
    W,M,LAG,OLD,NEW,TRANSFER,COMMON,DEC,COINS,VENUES,POINTS,TYPES,STATES,BOTH,BRANCHES,
    QUICK,TURN,EXT,FORMAL,Fact,ratio,summary,avg,include,load,spans,stamp,ms,table,week,dump,digest
)

GROUPS=(BOTH,)+POINTS+TYPES+('买点','卖点')+COINS
KEY_WINDOWS=(OLD,NEW,TRANSFER,COMMON,DEC)
BOOT=10000


def row(v:Fact):
    r=v.cue
    return dict(币=r.coin,时刻UTC=stamp(r.at),毫秒=r.at,点型=r.point,跟随=r.follow,版本=r.version,
                版首见UTC=stamp(r.seen),编号=r.sig,极值开盘=stamp(r.extreme),极值价=r.price,提示收盘=r.close,
                首报=r.branch,行情=r.state,方向值=round(r.z,8) if r.z is not None else None,
                该版本已有反向分型=int(r.prior),处置=v.status,处置时间=stamp(v.result_at) if v.result_at else None,
                原极值命中=int(v.hit) if r.branch!=FORMAL else None,提前根数=v.lead,
                次开=v.entry,第六收=v.exit,顺向基点=round(v.bp,7) if v.bp is not None else None)


def divide(data,full):
    bins=defaultdict(list)
    for v in data:
        c=v.cue
        for branch in ((FORMAL,) if c.branch==FORMAL else (QUICK,c.branch)):
            for group in c.group:
                for state in ((BOTH,c.state) if full else (BOTH,)):
                    bins[branch,group,state].append(v)
    return bins


def summarize_table(label,windows,early,formal,notes,history,review,detail=False):
    """按各自时刻计算价格。跨状态的覆盖另用正式点当时状态分组。"""
    for name,intervals in windows.items():
        matched={}
        full=include(early,intervals)
        real=include(formal,intervals)
        known={f.cue.key_at:f for f in real}
        for a in full:
            if a.hit and a.link in known and any(lo<=a.cue.at<a.result_at<hi for lo,hi in intervals):
                assert a.link not in matched
                matched[a.link]=a
        entries=include(early,intervals,True)+include(formal,intervals,True)
        show_regimes=detail and name in KEY_WINDOWS
        groups=divide(entries,show_regimes)
        origins=divide(real,show_regimes)
        alerts=divide(matched.values(),show_regimes)
        for g in GROUPS:
            for s in STATES if show_regimes else [BOTH]:
                strict=origins[FORMAL,g,s]
                first=[matched[f.cue.key_at] for f in strict if f.cue.key_at in matched]
                for branch in BRANCHES:
                    data=groups[branch,g,s]
                    hits=[r for r in first if branch in (QUICK,r.cue.branch)]
                    ns=len(strict)
                    n=len(hits)
                    cov=dict(正式点=ns,已提前=n,覆盖率=ratio(n,ns),全体平均早分钟=round(sum(r.lead*5 for r in hits)/ns,6) if ns else None)
                    if branch==FORMAL:
                        cov=dict(正式点=ns,已提前=None,覆盖率=None,全体平均早分钟=None)
                    extra={}
                    if detail:
                        # 价格和确认按早报行情，覆盖按正式点行情。跨行情的配对两边都可追查。
                        extra=dict(该行情早报命中正式数=len(alerts[branch,g,s]) if branch!=FORMAL else None,
                                   由其他行情早报提前数=sum(s!=BOTH and r.cue.state!=s for r in hits) if branch!=FORMAL else None)
                    notes.append(dict(**label,分期=name,分组=g,行情=s,阶段=branch,**summary(data,branch==FORMAL),**cov,**extra))
        if not detail or name not in KEY_WINDOWS:
            continue
        for a in entries:
            history.append(dict(**label,分期=name,**row(a)))
        for r in real:
            a=matched.get(r.cue.key_at)
            review.append(dict(**label,分期=name,币=r.cue.coin,编号=r.cue.sig,跟随=r.cue.follow,点型=r.cue.point,
                               正式时刻=stamp(r.cue.at),正式行情=r.cue.state,极值柱开盘=stamp(r.cue.extreme),
                               正式延迟根数=r.cue.delay,早报时刻=stamp(a.cue.at) if a else None,
                               早报行情=a.cue.state if a else None,早报分支=a.cue.branch if a else None,
                               提前分钟=5*a.lead if a else 0))


def stratify(period,title,fn,before,after):
    grouped=[defaultdict(list),defaultdict(list)]
    for group,items in zip(grouped,(before,after)):
        for r in items:
            group[fn(r.cue)].append(int(r.bp>0))
    old,new=grouped
    def overall(d):
        return sum(map(sum,d.values()))/sum(map(len,d.values()))
    difference=overall(new)-overall(old)
    overlap=sorted(old.keys() & new.keys())
    m=sum(len(old[k]) for k in overlap)
    n=sum(len(new[k]) for k in overlap)
    if not m or not n:
        return None
    mix=within=0.
    for k in overlap:
        u=avg_exact(old[k])
        v=avg_exact(new[k])
        x=len(old[k])/m
        y=len(new[k])/n
        mix+=(y-x)*(u+v)/2
        within+=(v-u)*(x+y)/2
    return dict(比较期=period,分层=title,旧期=len(before),近期=len(after),共同层=len(overlap),
                旧期共同=m,近期共同=n,旧期顺向率=round(overall(old)*100,6),
                近期顺向率=round(overall(new)*100,6),总差pp=round(difference*100,6),
                构成pp=round(mix*100,6),组内pp=round(within*100,6),
                非共同层pp=round((difference-mix-within)*100,6))


def avg_exact(values):
    return sum(values)/len(values)


def origin(venue,early,stats,weekly):
    filters={'行情':lambda c:c.state,'买卖点':lambda c:c.point,
             '行情和点型':lambda c:(c.state,c.point),
             '行情币种和点型':lambda c:(c.state,c.coin,c.point)}
    data={key:include(early,ls,True) for key,ls in spans().items() if key in KEY_WINDOWS}
    for branch in (TURN,EXT,QUICK):
        batches={k:[r for r in v if branch in (r.cue.branch,QUICK)] for k,v in data.items()}
        for earlier in (OLD,TRANSFER,COMMON):
            for key,fn in filters.items():
                out=stratify(earlier,key,fn,batches[earlier],batches[NEW])
                if out:
                    stats.append(dict(平台=venue,阶段=branch,**out))
    for label,d in data.items():
        weeks=week(spans()[label][-1][1]-LAG)-week(spans()[label][0][0])+1
        if weeks<8:
            continue
        draw=np.random.default_rng(20261227).integers(0,weeks,(BOOT,weeks))
        for g in GROUPS:
            records=[r for r in d if g in r.cue.group]
            # 双币同一 UTC 周共享权重，空周保留。一次抽取的分母可能为空。
            counts=np.zeros((weeks,4))
            for r in records:
                j=week(r.cue.at)-week(spans()[label][0][0])
                k=0 if r.cue.branch==TURN else 2
                counts[j,k:k+2]+=(1,int(r.bp>0))
            z=np.empty((BOOT,4))
            for i in range(0,BOOT,500):
                z[i:i+500]=counts[draw[i:i+500]].sum(axis=1)
            raw=counts.sum(0)
            if min(raw[0],raw[2])==0:
                continue
            valid=(z[:,0]>0)&(z[:,2]>0)
            a=z[valid]
            q=a[:,1]/a[:,0]
            e=a[:,3]/a[:,2]
            p=np.percentile(np.column_stack((q,e,q-e))*100,[2.5,97.5],axis=0)
            weekly.append(dict(平台=venue,分期=label,分组=g,周数=weeks,分型样本=int(raw[0]),延伸样本=int(raw[2]),
                               分型率=ratio(raw[1],raw[0]),延伸率=ratio(raw[3],raw[2]),
                               分型下=round(p[0,0],5),分型上=round(p[1,0],5),延伸下=round(p[0,1],5),延伸上=round(p[1,1],5),
                               差值下=round(p[0,2],5),差值上=round(p[1,2],5),有效重抽=int(len(a))))

def overlap(one,two,tolerance:int,anchored:bool):
    """事后最近一对一。按时间和极值，绝不按最终价格变动选配。"""
    slots=defaultdict(list)
    def anchor(e):
        k=(e.cue.coin,e.cue.point)
        return k+(e.cue.follow,e.cue.price) if anchored else k
    for i,q in enumerate(two):
        slots[anchor(q)].append(i)
    candidates=[]
    for j,e in enumerate(one):
        for i in slots[anchor(e)]:
            t=abs(two[i].cue.at-e.cue.at)
            if t<=tolerance:
                distance=abs(two[i].cue.extreme-e.cue.extreme)
                if not anchored or distance<W:
                    candidates.append((t,distance,j,i))
    used=set()
    links={}
    for _,_,j,i in sorted(candidates):
        if j not in links and i not in used:
            links[j]=i
            used.add(i)
    return links


def paired(venue,tag,group,phase,one,two):
    links=overlap(one,two,4*M,True)
    clustered=overlap(one,two,30*M,False)
    u,v=list(links),list(links.values())
    a,b=len(one),len(two)
    original=sum(r.bp>0 for r in one)
    shifted=sum(r.bp>0 for r in two)
    x=sum(one[i].bp>0 for i in u)
    y=sum(two[i].bp>0 for i in v)
    return dict(平台=venue,分期=tag,分组=group,偏移分钟=phase,原样本=a,新样本=b,原顺向=original,新顺向=shifted,
                两侧相隔30分内=len(clustered),同极值近时=len(u),共同原顺向=x,共同新顺向=y,
                共同原率=ratio(x,len(u)),共同新率=ratio(y,len(u)),
                仅原数=a-len(u),仅新数=b-len(u),仅原顺向=original-x,仅新顺向=shifted-y,
                仅原率=ratio(original-x,a-len(u)),仅新率=ratio(shifted-y,b-len(u)),
                原减新改时贡献pp=round(100*(x-y)/a,6) if a else None,
                原减新选点及权重pp=round(100*((original+y-x)/a-shifted/b),6) if a and b else None)


def shifted(venue,base,comparisons,ci):
    for title in (OLD,TRANSFER,COMMON,NEW,DEC):
        if venue=='OKX' and title in (OLD,TRANSFER):
            continue
        periods=spans()[title]
        batches=[[r for r in include(q,periods,True) if r.cue.branch==TURN] for q in base]
        left=week(periods[0][0])
        n=week(periods[-1][1]-LAG)-left+1
        for g in (BOTH,'三卖','三买'):
            bunch=[[r for r in ev if g in r.cue.group] for ev in batches]
            for step in range(1,5):
                comparisons.append(paired(venue,title,g,step,bunch[0],bunch[step]))
            weekly=np.zeros((n,5,2))
            for i,records in enumerate(bunch):
                for r in records:
                    weekly[week(r.cue.at)-left,i]+=(1,r.bp>0)
            totals=weekly.sum(0)
            if not totals[:,0].all():
                continue
            rates=100*totals[:,1]/totals[:,0]
            low,high=None,None
            repeats=0
            if n>=8:
                rng=np.random.default_rng(20261227)
                delta=[]
                for _ in range(BOOT//200):
                    idx=rng.integers(0,n,(200,n))
                    aggregate=weekly[idx].sum(1)
                    valid=aggregate[(aggregate[:,:,0]>0).all(axis=1)]
                    out=valid[:,:,1]/valid[:,:,0]
                    delta.extend(100*(out[:,0]-out[:,1:].mean(1)))
                repeats=len(delta)
                if repeats:
                    low,high=map(lambda x:round(float(x),6),np.percentile(delta,[2.5,97.5]))
            ci.append(dict(平台=venue,分期=title,分组=g,周数=n,原顺向率=round(float(rates[0]),6),
                        偏移等权率=round(float(rates[1:].mean()),6),原减偏移pp=round(float(rates[0]-rates[1:].mean()),6),
                        下限pp=low,上限pp=high,有效重抽=repeats))


def analyze(prior,job,target):
    target.mkdir(parents=True,exist_ok=False)
    main,detail,coverage,origin_parts,weekly=[],[],[],[],[]
    variant,compare,ci=[],[],[]
    check=[]
    for venue in VENUES:
        early,strict=load(job,prior,venue)
        print(venue,'主回放',len(early),len(strict),flush=True)
        summarize_table(dict(平台=venue),spans(),early,strict,main,detail,coverage,True)
        origin(venue,early,origin_parts,weekly)
        phases=[]
        for i in range(5):
            a,b=load(job,prior,venue,i)
            print(venue,'分钟偏移',i,len(a),len(b),flush=True)
            periods={n:v for n,v in spans().items() if venue!='OKX' or v[0][0]>=ms('2025-12-01')}
            summarize_table(dict(平台=venue,偏移分钟=i),periods,a,b,variant,None,None)
            phases.append(a)
            if i==0:
                for tag,events,old in [('快验',a,early),('正式',b,strict)]:
                    # 在两边都已充分预热的共同日期比较真实时钟和原价。
                    for label in (COMMON,NEW):
                        sub=spans()[label]
                        def keep(evs):
                            return {(e.cue.key,e.cue.branch,e.cue.seen,e.cue.close,e.cue.state,
                                     e.entry,e.exit,e.status,e.result_at) for e in include(evs,sub)}
                        orig=keep(old)
                        short=keep(events)
                        assert orig==short,(venue,label,tag,len(orig^short))
                        check.append(dict(平台=venue,分期=label,阶段=tag,原数=len(orig),分钟重建=len(short),差异=0))
        shifted(venue,phases,compare,ci)
    files={'主表':main,'分期逐条':detail,'正式提前对照':coverage,'构成检验':origin_parts,'分支区间':weekly,
           '分桶重算':variant,'同极值配对':compare,'分桶区间':ci,'分钟零偏移核对':check}
    for title,records in files.items():
        table(target/(title+'.csv'),records)
        print(title,len(records))
    files=[Path(__file__).with_name(n) for n in ('分型样本.py','分型归因.py','分型底稿.py','RegimeReplay.cs','MinuteBuckets.cs')]
    inputs=[job/'stream/连续输入.json',job/'phase/分钟输入.json']
    dump(target/'指纹.json',dict(版本='chan-1.0 / chan-regime-1.0',分期=spans(),定价='次开到第六根收盘，平价未顺，未模拟成交费用',
        程序={p.name:digest(p) for p in files},输入={p.name:digest(p) for p in inputs},
        表格={p.name:digest(p) for p in sorted(target.glob('*.csv'))}))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('prior',type=Path)
    cli.add_argument('job',type=Path)
    cli.add_argument('out',type=Path)
    args=cli.parse_args()
    if not __debug__:
        raise RuntimeError('请启用断言')
    analyze(args.prior,args.job,args.out)
