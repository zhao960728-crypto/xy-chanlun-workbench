"""G1，普通行情上训练下一收盘再观测的价格差。每周拟合，延伸等待不越过首个反向分型。"""
from __future__ import annotations
import argparse
from collections import defaultdict,deque
from pathlib import Path
import numpy as np
from 分型样本 import (W,LAG,VENUES,COINS,TURN,EXT,FORMAL,frame,
    cue,settle,read_csv,spans,stamp,week,table,dump,digest,check_ledger,summary)
from 分型协同 import make_key,CUT,summarize,paired_ci
from 分型接续 import (D1,Q,F,Route,side_reg,cmp_end,keyset,write_gzip,CHECK)
from 连续检验 import DAY,WEEK
from 分型底稿 import M

G='G1'
TOP='只设上限'
COST={'低成本':0.,G:.01,'高成本':.02}
MODES=(Q,D1,F,TOP,*COST.keys())
LIMIT={'一类':(1,2,3),'二类':(1,1,2),'类二':(1,2,3),'三类':(1,2,3)}
BARS=WEEK//W
WARM=288


def ratios(a,b):
    return np.divide(a,b,out=np.zeros_like(a),where=b>0)


def window(data,size):
    return np.lib.stride_tricks.sliding_window_view(data,size)


def design(data):
    """左边只传 288 根历史，右端不包含下一周的价格。全部特征向后看。"""
    assert len(data)>WARM
    t,o,h,l,c,v=data.T
    bars=len(c)-WARM
    now=(t[WARM:]+W).astype(np.int64)
    last=c[WARM:]
    d=np.diff(c)
    ret=window(d,72)[-bars:]
    rms=np.maximum(np.sqrt(np.mean(ret**2,axis=1)),last*1e-6)
    lag=window(d[:-1],72)[-bars:]
    z=ratios(c[WARM-1:-1]-c[WARM-73:-73],np.sqrt((lag*lag).sum(axis=1)))
    val=[np.ones(bars),z,np.abs(z)]
    changes={}
    for n in (1,2,3,6,12,24,72,288):
        x=(last-c[WARM-n:-n])/rms/np.sqrt(n)
        changes[n]=x
        val.extend([x,np.abs(x),np.sign(x),np.clip(x,-2,2)*np.abs(np.clip(x,-2,2))])
    for n in (1,3,6,12,72):
        top=window(h,n)[-bars:].max(axis=1)
        base=window(l,n)[-bars:].min(axis=1)
        begin=o[WARM-n+1:len(c)-n+1]
        height=top-base
        span=height/rms/np.sqrt(n)
        loc=ratios(last*2-top-base,height)
        upper=(top-np.maximum(begin,last))/rms/np.sqrt(n)
        lower=(np.minimum(begin,last)-base)/rms/np.sqrt(n)
        own=window(v,n)[-bars:].mean(axis=1)
        past=window(v[:-n],72)[-bars:].mean(axis=1)
        volume=np.log1p(ratios(own,past))
        val.extend((span,loc,upper,lower,volume,volume*changes[n],changes[n]*span,loc*span,loc*volume))
    a=changes[1]
    val.extend(((last-o[WARM:])/rms,(o[WARM:]-c[WARM-1:-1])/rms,
                a-(c[WARM-1:-1]-c[WARM-6:-6])/rms/5,
                a*z,a*np.abs(z),changes[6]*z,np.sign(a)*changes[6],np.abs(changes[6])*a,
                np.log(rms/last*1e4),np.log(rms/last*1e4)*a))
    for p in (DAY,60*M):
        offset=(now%p)*(2*np.pi/p)
        val.extend([np.sin(offset),np.cos(offset)])
    val.append((((now+3*DAY)%WEEK)//DAY>=5).astype(float))
    out=np.clip(np.stack(val,axis=1),-4,4)
    assert np.isfinite(out).all()
    return out


def target(known,indices):
    """只有训练样本的右边界在周界前才接入结果。"""
    assert min(indices)>=WARM and max(indices)+48<len(known)
    now=known[indices+1,1]
    t1=known[indices+2,1]
    here=known[indices+6,4]
    there=known[indices+7,4]
    vals=[]
    for side in (1,-1):
        original=(side*(here-now)>0).astype(float)
        vals.extend([(side*(p-t1)>0).astype(float)-original for p in (there,here)])
    return np.stack(vals,axis=1)


class Matrix:
    def __init__(self):
        self.n=0
        self.parts=deque()
        self.left=None
        self.right=None

    def add(self,through,features,labels):
        if self.left is None:
            p=features.shape[1]
            self.left=np.zeros((p,p))
            self.right=np.zeros((p,4))
        self.left+=features.T@features
        self.right+=features.T@labels
        self.n+=len(labels)
        self.parts.append((through,features,labels))

    def expire(self,lo):
        while self.parts and self.parts[0][0]<=lo:
            _,x,y=self.parts.popleft()
            self.n-=len(y)
            self.left-=x.T@x
            self.right-=x.T@y

    def solve(self):
        cov=self.left.copy()
        cov.flat[::len(cov)+1]+=self.n*.02
        cov[0,0]=self.n
        return np.linalg.solve(cov,self.right)


def fit(raw,log,venue,coin):
    dates=(raw[:,0]+W).astype(np.int64)
    bound=np.where(np.diff((dates+3*DAY)//WEEK))[0]+1
    series=np.full((len(raw),4),np.nan)
    train=Matrix()
    batch=0
    for lo,hi in zip(np.r_[0,bound],np.r_[bound,len(raw)]):
        start=week(int(dates[lo]))*WEEK-3*DAY
        assert start<=dates[lo]<=dates[hi-1]<start+WEEK
        if lo>0:
            assert dates[lo]==start and dates[lo-1]<start
        x0=max(lo,WARM)
        if x0>=hi:
            continue
        available=lo-LAG//W
        # 当前周 [lo,hi) 的收盘不参与标签，训练末根的第48根恰好是 lo-1。
        if available>WARM:
            y0=max(WARM,batch)
            assert y0<available and available==lo-48
            previous=np.searchsorted(dates[:lo],start-104*WEEK)
            earliest=max(WARM,int(previous))
            train.expire(earliest)
            for left,right in ((y0,min(available,lo-BARS)),(max(y0,lo-BARS),available)):
                if right<=left:
                    continue
                x=design(raw[left-WARM:right])
                y=target(raw[:lo],np.arange(left,right))
                train.add(right,x,y)
            batch=available
            assert train.n==available-earliest
            assert dates[available-1]+LAG<start and dates[available]+LAG==start
            if train.n>=13*BARS:
                beta=train.solve()
                current=design(raw[x0-WARM:hi])
                series[x0:hi]=current@beta
                log.append(dict(平台=venue,币=coin,周开始=stamp(start),最早起点=stamp(int(dates[earliest])),
                                最晚起点=stamp(int(dates[available-1])),最晚成熟=stamp(int(dates[available-1])+LAG),
                                样本数=train.n,维度=len(beta),最后决策=stamp(int(dates[hi-1]))))
    return series

def score(g,market,row,key,c,route):
    """当根已知价、原始条件和本周事前增量。"""
    if not route.active and row['quick']!='1':
        return
    if key not in g:
        regime=side_reg(c)
        limit=0 if regime=='未预热' else LIMIT[c.family][('顺势','震荡','逆势').index(regime)]
        g[key]=(limit,{})
    limit,signals=g[key]
    k=(int(row['at'])-c.at)//W
    t=0 if c.side==1 else 2
    result=market[t:t+2]
    delta=float(min(result)) if np.isfinite(result).all() else None
    for mode in (TOP,*COST):
        if mode in signals:
            continue
        if not route.active:
            cause='重新达标'
        elif row['opposite']=='1':
            cause='原生分型' if k==0 else '延伸后分型'
        elif k>=limit:
            cause='达到上限'
        elif delta is None:
            cause='未预热'
        elif mode==TOP or delta>COST[mode]:
            continue
        else:
            cause='立即' if k==0 else '增量不足'
        signals[mode]=(int(row['seq']),cause)


def process(venue,coin,folder,prices,clocks):
    raw=frame(prices/(coin+'_bars.csv'))
    forecasts=fit(raw,clocks,venue,coin)
    assigned={}
    closed={}
    pool={}
    for i,r in enumerate(read_csv(folder/(coin+'.csv'))):
        assert int(r['seq'])==i
        key=coin,r['id'],int(r['follow'])
        if r['firstQuick']=='1':
            c=cue(coin,raw,r,EXT if r['selected']=='1' else TURN)
            assert key not in assigned and key==make_key(c)
            route=assigned[key]=Route.launch(c,r)
            pool[i]=c
        else:
            route=assigned.get(key)
            if not route:
                continue
            if F in route.fired and D1 in route.fired and len(closed[key][1])==len(COST)+1:
                continue
            route.see(r)
        ix=int(r['index'])
        assert raw[ix,0]+W==int(r['at'])
        score(closed,forecasts[ix],r,key,route.base,route)
        if (i not in pool and
            any(at==i for x in [closed[key][1],{k:v for k,v in route.fired.items() if k in (Q,D1,F)}] for at,why in x.values())):
            pool[i]=cue(coin,raw,r,route.base.branch)
    # 此后才联接正确时间上的价格和状态。
    facts={int(r['seq']):settle(pool[int(r['seq'])],raw,r) for r in read_csv(folder/(coin+'_outcomes.csv'))
           if int(r['seq']) in pool}
    formal=[settle(cue(coin,raw,r,FORMAL),raw) for r in read_csv(folder/(coin+'_formal.csv'))]
    keys={x.cue.key_at for x in formal}
    assert all(not r.hit or r.link in keys for r in facts.values())
    result={x:{} for x in MODES}
    for key,path in assigned.items():
        lim,stops=closed[key]
        side=0 if path.base.side>0 else 2
        for name,(i,action) in {**path.fired,**stops}.items():
            if name not in result:
                continue
            v=facts[i]
            dt=forecasts[v.cue.idx,side:side+2]
            d=forecasts[path.base.idx,side:side+2]
            assert key==make_key(v.cue)
            result[name][key]=(v,action,lim,*[float(x) if np.isfinite(x) else None for x in (*d,*dt)])
    return result,formal,forecasts


def verify(dev,run,clock0,clock1):
    count=0
    sizes={}
    for name in MODES:
        older=dev[name]
        actual={k:v for k,v in run[name].items() if v[0].cue.at<=CUT}
        assert older.keys()==actual.keys()
        for k,(v,a,n,*p) in older.items():
            r,t,l,*q=actual[k]
            assert v.cue==r.cue and (a,n)==(t,l)
            assert all(x==y or abs(x-y)<1e-11 for x,y in zip(p,q))
        sizes[name]=len(older)
        count+=len(older)
    v=clock1[:len(clock0)]
    assert np.isfinite(clock0).sum()==np.isfinite(v).sum() and np.allclose(clock0,v,atol=1e-11,rtol=0,equal_nan=True)
    return dict(截断=stamp(CUT),五分钟=len(v),可用根=int(np.isfinite(v[:,0]).sum()),
                最大偏差=float(np.nanmax(np.abs(clock0-v))),发报核对=count,差异=0,**sizes)


def run(prior,job,prefix,ref,target):
    target.mkdir(parents=True,exist_ok=False)
    clocks,checks,tables,changes,times,types=[],[],[],[],[],[]
    truth={(r['平台'],r['分期'],r['方案']):r for r in read_csv(ref/'方案.csv')}
    for venue in VENUES:
        book={m:{} for m in MODES}
        formal=[]
        for coin in COINS:
            src=job/'stream'/venue
            prices=prior/('long-'+venue)
            plans,real,native=process(venue,coin,src,prices,clocks)
            print(venue,coin,dict((k,len(v)) for k,v in plans.items()),flush=True)
            check_ledger([j[0] for j in plans[Q].values()]+real,prior/('app-long-'+venue)/(coin+'.json'))
            base,_,matrix=process(venue,coin,prefix/venue,prefix/venue,[])
            checks.append(dict(平台=venue,币=coin,**verify(base,plans,matrix,native)))
            del native,matrix,base
            for m in MODES:
                book[m].update(plans[m])
            formal.extend(real)
        seqs={m:sorted([v[0] for v in r.values()],key=lambda x:(x.cue.at,x.cue.coin,x.cue.seq)) for m,r in book.items()}
        for k,(v,_,cap,s1,s2,*_) in book[Q].items():
            c=v.cue
            for m in (TOP,*COST):
                f,act,_,_,_,f1,f2=book[m].get(k,(None,'未发',None,None,None,None,None))
                times.append(dict(平台=venue,方案=m,币=c.coin,编号=c.sig,跟随=c.follow,原版本=c.version,
                    原始时刻=stamp(c.at),原分支=c.branch,原行情=c.state,有向=side_reg(c),点型=c.point,
                    上限=cap,首根等长估计=s1,首根同截止估计=s2,行动=act,发报=stamp(f.cue.at) if f else None,
                    发报毫秒=f.cue.at if f else None,发报版本=f.cue.version if f else None,极值=f.cue.price if f else None,
                    极值毫秒=f.cue.extreme if f else None,等长估计=f1,同截止估计=f2,结构=f.status if f else None,
                    次开=f.entry if f else None,第六收=f.exit if f else None,顺向bp=f.bp if f else None,
                    提前根=f.lead if f else None,等待根=(f.cue.at-c.at)//W if f else None))
        for label,periods in spans().items():
            refsum,due0,book0=summarize(seqs[Q],formal,periods)
            kept0=keyset(seqs[Q],periods,formal)
            for mode in MODES:
                sums,due,whole=summarize(seqs[mode],formal,periods)
                if mode in (Q,D1,F):
                    row=truth[venue,label,mode]
                    assert all(row[k]==str(sums[k]) for k in ('满期','顺向','命中','提前覆盖','全体平均早分钟','整套顺向','整套总数'))
                kept=keyset(seqs[mode],periods,formal)
                meta=dict(平台=venue,分期=label,方案=mode)
                tables.append(dict(**meta,**sums,新增=len(kept.keys()-kept0.keys()),丢失=len(kept0.keys()-kept.keys()),
                    早报方向增量pp=round(sums['顺向率']-refsum['顺向率'],6),
                    全体提前差分=round(sums['全体平均早分钟']-refsum['全体平均早分钟'],6)))
                if label in CHECK and mode in (TOP,*COST):
                    lo,hi,n=paired_ci(due0,due,periods)
                    x,y,_=paired_ci(book0,whole,periods)
                    changes.append(dict(**meta,**cmp_end(due0,due),早报下限=lo,早报上限=hi,整套下限=x,整套上限=y,有效重抽=n))
                if label in CHECK and mode in (Q,G):
                    bins=defaultdict(list)
                    for e in due:
                        origin=book[Q][make_key(e.cue)][0].cue
                        for group,key in [('点类',origin.family),('点型',origin.point),('分支',origin.branch),
                                          ('当时行情',e.cue.state),('原格',origin.family+'·'+side_reg(origin)),
                                          ('动作',book[mode][make_key(e.cue)][1])]:
                            bins[group,key].append(e)
                    for (g,k),events in bins.items():
                        types.append(dict(**meta,维度=g,分组=k,**summary(events)))
    for name,items in [('训练周',clocks),('物理截断',checks),('方案',tables),('配对',changes),('分层',types)]:
        table(target/(name+'.csv'),items)
    write_gzip(target/'逐次.csv.gz',times)
    dump(target/'指纹.json',dict(版本='G1',周数=[13,104],成本=COST,上限=LIMIT,惩罚=.02,成熟=48,重抽种子=20261227,
        主底本=digest(job/'stream/连续输入.json'),截断=digest(prefix/'截断记录.json'),时钟对照=digest(ref/'指纹.json'),
        程序={f:digest(Path(__file__).with_name(f)) for f in ['价格增量.py','分型接续.py','分型协同.py','分型样本.py']},
        输出={f.name:digest(f) for f in sorted(target.iterdir())}))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('复算需要启用断言')
    cmd=argparse.ArgumentParser(description=__doc__)
    for key in ('prior','job','prefix','ref','target'):
        cmd.add_argument(key,type=Path)
    run(**vars(cmd.parse_args()))
