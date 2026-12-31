"""原信号不变，每次在首报时确定附加价格观察的时刻。M1 的学习只用此前已满 48 根的记录。"""
from __future__ import annotations
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass
import argparse
import numpy as np

from 分型样本 import (
    M,W,LAG,END,OLD,NEW,COMMON,TRANSFER,DEC,QUICK,EXT,TURN,FORMAL,COINS,VENUES,TYPES,
    BOTH,POINTS,STATES,Fact,digest,dump,table,ms,stamp,load,include,quick_rows,spans,ratio,avg,week
)
from 分型底稿 import minutes

DAY=1440*M
WEEK=7*DAY
PRIMARY=(NEW,COMMON,TRANSFER,OLD,DEC)
M1='按周估计'
RAW='首报当刻'
TAGS=(RAW,M1,'等1分','等2分','等3分','等4分')
BIG=(BOTH,)+TYPES+POINTS+('买点','卖点')+COINS


def raw_minutes(cache,venue,coin):
    files=minutes(cache,venue,coin)
    parts=[np.loadtxt(f,delimiter=',',skiprows=1,ndmin=2,usecols=(0,1,2,3,4)) for f in files]
    price=np.concatenate(parts)
    assert len(price)%5==0 and np.isfinite(price).all() and np.all(np.diff(price[:,0])==M)
    assert price[-1,0]+M==END and np.all(price[:,3]>0) and np.all(price[:,2]>=price[:,3])
    return price


def features(r,c,window):
    """窗口最后一行是刚收完的一分钟。传入 16 根即可拿到十五次完整价差。"""
    assert len(window)==16 and window[-1,0]+M==c.at
    side=c.side
    unit=float(r['atr'])
    assert unit>0
    last=window[-1,4]
    move=[side*(last-window[-k-1,4])/unit for k in (1,2,5,15)]
    slope=move[0]-(move[2]-move[0])/4
    def location(k):
        hi=max(window[-k:,2])
        lo=min(window[-k:,3])
        return 0 if hi==lo else side*(last*2-hi-lo)/(hi-lo)
    dif=side*(float(r['plusDI'])-float(r['minusDI']))/30
    values=move+[slope,location(1),location(5),side*(last-window[-5,1])/unit,
                 side*(window[-6,4]-window[-10,1])/unit,side*c.z,float(r['move'])-2.5,
                 float(r['clearance'])/unit,dif,(float(r['adx'])-25)/25]
    v=np.clip(np.nan_to_num(values,nan=0.0),-3,3)
    direction='震荡' if c.state=='震荡' else '顺势' if side*c.z>=1 else '逆势'
    flags=[int(c.coin=='BTC'),float(side),*(int(c.family==f) for f in TYPES),
           *(int(direction==z) for z in ('顺势','震荡','逆势'))]
    # 方向/类型/行情分别与 1、2、5 分钟变动交互。惩罚系数和滞后成本事先确定。
    return np.r_[1,v,flags,np.outer(flags,v[:3]).reshape(-1)]


def measure(r,market,first):
    """事后计算所有 ±4 分钟的计价路径。负偏移从未参与打分模型。"""
    c=r.cue
    i=(c.at-first)//M
    assert market[i-1,4]==c.close
    # 只留能核验至少 34 分钟之后价格的输入。
    assert i>=4
    if i+34>len(market):
        empty=np.full(9,np.nan)
        return empty,empty,empty,np.zeros(5,dtype=bool),empty,empty
    start=market[i-4:i+5,1]
    finish=market[i+25:i+34,4]
    both=c.side*(finish-start)/start*10000
    fixed=c.side*(finish[4]-start)/start*10000
    change=c.side*(finish-start[4])/start[4]*10000
    assert all(abs(x[4]-r.bp)<1e-8 for x in (both,fixed,change))
    assert start[4]==r.entry and finish[4]==r.exit
    crossed=np.r_[False,np.minimum.accumulate(c.side*market[i:i+4,3 if c.side>0 else 2])<=c.side*c.price]
    return both,fixed,change,crossed,start.copy(),finish.copy()


@dataclass
class Ticket:
    r:Fact
    vector:np.ndarray
    same:np.ndarray
    fixed:np.ndarray
    end:np.ndarray
    touched:np.ndarray
    opens:np.ndarray
    closes:np.ndarray
    delay:int=0
    history:int=0
    last:int|None=None
    score:float|None=None


def estimate(inputs,training):
    """输入只含当根时点、类别及特征。第二条流是已到期的历史差值。"""
    byweek=defaultdict(list)
    for i,(at,tag,x) in enumerate(inputs):
        if tag==EXT:
            byweek[week(at)].append(i)
    elapsed=[v[0] for v in training]
    assert elapsed==sorted(elapsed)
    state={}
    for n,ix in sorted(byweek.items()):
        start=n*WEEK-3*DAY
        # elapsed 记录标签成熟时刻。左端按首报时间卡住，不能把 52 周前最后四小时的首报算入。
        a,b=np.searchsorted(elapsed,[start-52*WEEK+LAG,start],side='left')
        prior=training[a:b]
        assert all(start-52*WEEK<=t-LAG and t<start for t,_,_ in prior)
        last=prior[-1][0] if prior else None
        if len(prior)<100:
            for i in ix:
                state[i]=(0,len(prior),last,None)
            continue
        x=np.asarray([v[1] for v in prior])
        y=np.asarray([v[2] for v in prior])
        beta=np.linalg.solve(x.T@x+.10*len(prior)*np.eye(x.shape[1]),x.T@y)
        forecasts=np.asarray([inputs[i][2] for i in ix])@beta
        for i,z in zip(ix,forecasts):
            assert last<start<=inputs[i][0]
            net=np.minimum(z[:4],z[4:])-.005*np.arange(1,5)
            d=int(net.argmax())
            state[i]=(1+d if net[d]>0 else 0,len(prior),last,float(net[d]))
    return [state.get(i,(0,0,None,None)) for i in range(len(inputs))]


def train(samples,venue,cuts):
    inputs=[(v.r.cue.at,v.r.cue.branch if v.r.cue.z is not None else "预热",v.vector) for v in samples]
    def target(z):
        return (z[5:]>0).astype(float)-int(z[4]>0)
    # 标准发报满 48 根才可携带标签进入后续训练周。
    training=[(v.r.cue.at+LAG,v.vector,np.r_[target(v.same),target(v.fixed)]) for v in samples if v.r.cue.branch==EXT and v.r.cue.z is not None and v.r.cue.at+LAG<=END]
    pred=estimate(inputs,training)
    for v,(d,size,last,score) in zip(samples,pred):
        v.delay=d
        v.history=size
        v.last=last
        v.score=score
        assert v.r.cue.branch==EXT or d==0
        assert last is None or last<v.r.cue.at
        if v.r.hit:
            assert v.r.result_at>=v.r.cue.at+W>v.r.cue.at+d*M
    for date in ('2023-01-01','2024-01-01','2025-01-01','2025-08-18','2025-12-01','2026-06-01','2026-09-01','2026-12-01','2026-12-21'):
        for cutoff in (ms(date)-W,ms(date)):
            if cutoff<=inputs[0][0]:
                continue
            x=[v for v in inputs if v[0]<=cutoff]
            y=[v for v in training if v[0]<=cutoff]
            got=estimate(x,y)
            original=pred[:len(x)]
            assert len(got)==len(original)
            # BLAS 按不同批量相乘可能有浮点尾差，决策与训练时钟必须完全相同。
            for a,b in zip(got,original):
                assert a[:3]==b[:3] and (a[3]==b[3] or abs(a[3]-b[3])<1e-11)
            cuts.append(dict(平台=venue,截止=stamp(cutoff),到达发报=len(x),到达标签=len(y),选择差异=0))


def batch(cache,venue,job,early):
    tickets=[]
    for coin in COINS:
        market=raw_minutes(cache,venue,coin)
        first=int(market[0,0])
        usable={r.cue.seq:r for r in early if r.cue.coin==coin}
        for row,branch,_ in quick_rows(job/'phase'/venue/'0'/(coin+'.csv')):
            r=usable.pop(int(row['seq']),None)
            if r is None:
                continue
            c=r.cue
            i=(c.at-first)//M
            assert i==(c.idx+1)*5 and c.branch==branch
            vec=features(row,c,market[i-16:i]) if c.z is not None else np.empty(0)
            results=measure(r,market,first)
            tickets.append(Ticket(r,vec,*results))
        assert not usable
        del market
    return sorted(tickets,key=lambda v:(v.r.cue.at,v.r.cue.coin,v.r.cue.seq))

def added(t,label):
    return t.delay if label==M1 else 0 if label==RAW else int(label[1])


def basecase(events,periods):
    return [v for v in events if any(lo<=v.r.cue.at<=hi-LAG for lo,hi in periods)]


def series(data,label):
    return np.array([(added(t,label),t.same[4+added(t,label)],t.fixed[4+added(t,label)],t.r.bp,
                      t.r.hit,t.touched[added(t,label)]) for t in data],dtype=float).reshape(-1,6)


def profile(s):
    if len(s)==0:
        return None
    wait,path,anchored,basis,success,touch=s.T
    n=len(wait)
    raw=int(sum(basis>0))
    count=int(sum(path>0))
    anchor=int(sum(anchored>0))
    return dict(样本=n,命中=int(sum(success)),确认率=ratio(sum(success),n),实际延迟=int(sum(wait>0)),
                等待均分=avg(wait),最高等分=int(max(wait)),等待触及极值=int(sum(touch)),
                原顺向=raw,原顺向率=ratio(raw,n),等长顺向=count,等长顺向率=ratio(count,n),
                等长差pp=ratio(count-raw,n),同截止顺向=anchor,同截止顺向率=ratio(anchor,n),
                同截止差pp=ratio(anchor-raw,n),原均值bp=avg(basis),等长均值bp=avg(path),
                同截止均值bp=avg(anchored),等长转顺=int(sum((basis<=0)&(path>0))),等长转逆=int(sum((basis>0)&(path<=0))))


def interval(events,s,periods):
    first=week(periods[0][0])
    n=week(periods[-1][1]-LAG)-first+1
    if n<8:
        return dict(周数=n,等长下限=None,等长上限=None,同截止下限=None,同截止上限=None)
    summary=np.zeros((n,3))
    for t,obs in zip(events,s):
        summary[week(t.r.cue.at)-first]+=[1,int(obs[1]>0)-int(obs[3]>0),int(obs[2]>0)-int(obs[3]>0)]
    draw=np.random.default_rng(20261227).integers(0,n,(10000,n))
    results=[]
    for p in range(0,10000,500):
        totals=summary[draw[p:p+500]].sum(axis=1)
        good=totals[totals[:,0]>0]
        results.extend(good[:,1:]/good[:,:1]*100)
    lo,hi=np.percentile(results,[2.5,97.5],axis=0)
    return dict(周数=n,等长下限=round(lo[0],6),等长上限=round(hi[0],6),同截止下限=round(lo[1],6),同截止上限=round(hi[1],6))


def repricing(price_rows,meta,events):
    for label,func in [('时点与终点',lambda t:t.same),('只换时点',lambda t:t.fixed),('只换终点',lambda t:t.end)]:
        moves=np.stack([func(t) for t in events])
        for j,values in enumerate(moves.T):
            n=len(values)
            wins=int(sum(values>0))
            price_rows.append(dict(**meta,改动=label,偏移分钟=j-4,样本=n,顺向=wins,顺向率=ratio(wins,n),均值bp=avg(values),
                                   较原转顺=int(sum((values>0)&(moves[:,4]<=0))),
                                   较原转逆=int(sum((values<=0)&(moves[:,4]>0)))))


def combine(tag,tickets,early,strict,sp):
    eligible=include(early,sp)
    formal=include(strict,sp)
    bykey={q.cue.key_at:q for q in formal}
    kept={r.link:r for r in eligible if r.hit and r.link in bykey and any(lo<=r.cue.at<r.result_at<hi for lo,hi in sp)}
    fill=[r for r in include(strict,sp,True) if r.cue.key_at not in kept]
    triggers=basecase(tickets,sp)
    assert len(triggers)==len(include(early,sp,True))
    maps={t.r.cue.key:t.delay for t in tickets}
    initial=sum(r.lead*5 for r in kept.values())
    # 有效覆盖提示只在原账本发报和正式当根有标记。右端不足 34 分钟的提示也要有同一决策。
    assert all(r.cue.key in maps for r in kept.values())
    out=[]
    for method in (RAW,M1):
        values=series(triggers,method)
        cols=len(triggers)+len(fill)
        delay=sum(maps[r.cue.key] for r in kept.values()) if method==M1 else 0
        earned=[v.bp for v in fill]
        p=list(values[:,1])+earned
        f=list(values[:,2])+earned
        assert len(p)==cols and all(r.lead*5>maps[r.cue.key] for r in kept.values())
        out.append(dict(**tag,方案=method,全部正式=len(formal),已提前=len(kept),覆盖率=ratio(len(kept),len(formal)),
                        平均提前分钟=round((initial-delay)/len(formal),6),满期早报=len(triggers),
                        早报确认率=ratio(sum(t.r.hit for t in triggers),len(triggers)),
                        满期补位=len(fill),整组满期=cols,顺向=sum(x>0 for x in p),顺向率=ratio(sum(x>0 for x in p),cols),
                        同截止顺向率=ratio(sum(x>0 for x in f),cols),等长均值bp=avg(p),同截止均值bp=avg(f)))
    return out


def analyze(prior,cache,job,target):
    totals,groups,known,shift,cuts,timeline,full=[],[],[],[],[],[],[]
    for venue in VENUES:
        early,strict=load(job,prior,venue,0)
        seq=batch(cache,venue,job,early)
        train(seq,venue,cuts)
        print('M1',venue,len(early),len(seq),flush=True)
        for t in seq:
            c=t.r.cue
            if c.at+LAG>END:
                continue
            d=t.delay
            timeline.append(dict(平台=venue,币=c.coin,编号=c.sig,跟随=c.follow,版本=c.version,时刻=stamp(c.at),
                                 类型=c.point,分支=c.branch,行情=c.state,原收盘毫秒=c.at,观察时刻=stamp(c.at+d*M),
                                 等待分钟=d,净分=t.score,训练数=t.history,最晚成熟=stamp(t.last) if t.last else None,
                                 原次开=t.opens[4],原终价=t.closes[4],候选次开=t.opens[4+d],候选终价=t.closes[4+d],
                                 触及极值=int(t.touched[d]),原方向bp=t.r.bp,等长bp=t.same[4+d],
                                 同截止bp=t.fixed[4+d],状态=t.r.status,原提前根=t.r.lead))
        for name,periods in spans().items():
            if venue=='OKX' and periods[0][0]<ms('2025-12-01'):
                continue
            tag=dict(平台=venue,分期=name)
            full.extend(combine(tag,seq,early,strict,periods))
            priced=basecase(seq,periods)
            for branch in (QUICK,TURN,EXT):
                events=[t for t in priced if branch in (QUICK,t.r.cue.branch)]
                for method in TAGS:
                    obs=series(events,method)
                    desc=profile(obs)
                    if desc:
                        totals.append(dict(**tag,阶段=branch,方案=method,**desc))
                        if method==M1:
                            known.append(dict(**tag,阶段=branch,**interval(events,obs,periods)))
                if name in PRIMARY:
                    for k in (BOTH,'三卖','三买'):
                        x=[t for t in events if k in t.r.cue.group]
                        if x:
                            repricing(shift,dict(**tag,阶段=branch,分组=k),x)
                    buckets=defaultdict(list)
                    for t in events:
                        for state in (BOTH,t.r.cue.state):
                            for kind in t.r.cue.group:
                                buckets[state,kind].append(t)
                    for (st,g),batch_ in buckets.items():
                        groups.append(dict(**tag,阶段=branch,行情=st,分组=g,**profile(series(batch_,M1))))
    target.mkdir(exist_ok=False,parents=True)
    for key,rows in [('方案总表',totals),('M1分组',groups),('按周差值',known),('固定原点挪动',shift),
                     ('训练时钟截断',cuts),('逐条',timeline),('正式补位',full)]:
        table(target/(key+'.csv'),rows)
        print(key,len(rows))
    dump(target/'指纹.json',dict(版本='M1',程序=digest(Path(__file__)),样本=digest(Path(__file__).with_name('分型样本.py')),
        来源=digest(job/'phase/分钟输入.json'),价格='等长30分钟、同截止，无费用和成交假设',重抽种子=20261227,
        结果={f.name:digest(f) for f in sorted(target.glob('*.csv'))}))


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for p in ('prior','cache','job','out'):
        ap.add_argument(p,type=Path)
    args=ap.parse_args()
    if not __debug__:
        raise RuntimeError('请启用断言')
    analyze(args.prior,args.cache,args.job,args.out)
