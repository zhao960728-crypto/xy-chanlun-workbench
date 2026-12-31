"""G2 时钟层。到达的主收盘与至多四根已收分钟逐次推进。行情和正式处置事后联接。"""
from __future__ import annotations
import argparse,json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from statistics import median
import numpy as np
from 分型样本 import (M,W,LAG,END,COINS,TURN,EXT,FORMAL,read_csv,
                    cue,frame,week,spans,stamp,settle,table,digest,dump,ratio,avg)
from 分型协同 import make_key
from 分型接续 import Route,Q,D1,F,side_reg,write_gzip,CHECK
from 价格增量 import LIMIT
from 分钟估计 import files,load_ticks,CUTOFF

G='G2'
R='R1'
COST={G:.01,'即遇正分':0.,'高阈值':.02}
STOPS=(R,*COST)
MODES=(Q,D1,F,*STOPS)


@dataclass(frozen=True,slots=True)
class Alert:
    seq:int
    when:int
    action:str
    estimate:float|None=None


class Intrabar:
    def __init__(self,r,c,bar):
        self.origin=c
        self.price=Decimal(r['price'])*c.side
        self.atr=Decimal(r['atr'])
        self.peak=Decimal(str(bar[2 if c.side==1 else 3]))*c.side
        self.edge=Decimal(str(bar[3 if c.side==1 else 2]))*c.side
        self.record={}
        reg=side_reg(c)
        self.cap=0 if reg=='未预热' else 5*LIMIT[c.family][('顺势','震荡','逆势').index(reg)]

    def announce(self,seq,at,why):
        for plan in STOPS:
            self.record.setdefault(plan,Alert(seq,at,why))

    def observe(self,row,path,opening,minutes,score):
        """minutes[0] 是恰在当前主钟收完的一分钟。下一五分钟收盘须另取当时真实候选。"""
        seq=int(row['seq'])
        main=int(row['at'])
        if len(self.record)==len(STOPS):
            return
        if not path.active:
            if row['quick']=='1':
                self.announce(seq,main,'重新达标')
            return
        if row['opposite']=='1':
            self.announce(seq,main,'原生分型' if opening else '延伸后分型')
            return
        side=self.origin.side
        blocked=False
        assert 1<=len(minutes)<=5 and main==int(minutes[0,0])+M
        for j,bar in enumerate(minutes):
            t=int(bar[0])+M
            assert t==main+j*M
            wait=(t-self.origin.at)//M
            if not (opening and j==0):
                high=Decimal(str(bar[2 if side==1 else 3]))*side
                low=Decimal(str(bar[3 if side==1 else 2]))*side
                close=Decimal(str(bar[4]))*side
                # j=0 对应刚由主钟复核通过的上一柱末分。该分触价不能触发反转，
                # 但不能据此封锁新主柱。只有新柱的第 1 至 4 分钟会延续封锁。
                touched=low<=self.price
                blocked=j>0 and (blocked or touched)
                if not blocked and not touched and high<self.peak and close<self.edge and 2*(self.peak-close)>=self.atr:
                    self.record.setdefault(R,Alert(seq,t,'分钟反转'))
                self.peak=max(high,self.peak)
                self.edge=low
            if j and blocked:
                continue
            cols=score[j,:2] if side==1 else score[j,2:]
            pred=float(min(cols)) if np.isfinite(cols).all() else None
            for plan,threshold in COST.items():
                if plan in self.record:
                    continue
                if pred is None or wait>=self.cap or pred>threshold:
                    action='未预热' if pred is None else '达到上限' if wait>=self.cap else '相对增量'
                    self.record[plan]=Alert(seq,t,action,pred)
            if len(self.record)==len(STOPS):
                return


def clocks(folder,five,tick,scores,sym,cut):
    begin=int(tick[0,0])
    assert len(five)*5==len(tick)==len(scores)
    assert cut==int(tick[-1,0])+M
    assert np.array_equal(tick[::5,1],five[:,1]) and np.array_equal(tick[4::5,4],five[:,4])
    routes={};book={};last=0
    for i,row in enumerate(read_csv(folder/(sym+'.csv'))):
        t=int(row['at'])
        if t>cut:
            break
        assert i==int(row['seq']) and t>=last and int(row['seen'])<=t
        last=t
        k=sym,row['id'],int(row['follow'])
        opening=row['firstQuick']=='1'
        j=(t-begin)//M-1
        if opening:
            c=cue(sym,five,row,EXT if row['selected']=='1' else TURN)
            assert k not in routes and k==make_key(c)
            route=Route.launch(c,row)
            wait=Intrabar(row,c,tick[j])
            routes[k]=(route,wait)
        elif k in routes:
            route,wait=routes[k]
            if F in route.fired and D1 in route.fired and len(wait.record)==len(STOPS):
                continue
            route.see(row)
        else:
            assert row['quick']=='0'
            continue
        wait.observe(row,route,opening,tick[j:j+5],scores[j:j+5])
        if (opening or any(seq==i and m in (D1,F) for m,(seq,_) in route.fired.items())
                or any(s.seq==i for s in wait.record.values())):
            rec=cue(sym,five,row,route.base.branch)
            assert rec.at==t and k==make_key(rec)
            book[i]=rec
    events={m:{} for m in MODES}
    for key,(route,w) in routes.items():
        for mode in (Q,D1,F):
            if mode in route.fired:
                s,why=route.fired[mode]
                events[mode][key]=Alert(s,book[s].at,why)
        for mode,notice in w.record.items():
            events[mode][key]=notice
    return events,book


@dataclass(frozen=True,slots=True)
class Mark:
    cue:object
    alert:Alert
    outcome:str
    resolution:int|None
    entry:float|None
    finish:float|None
    bp:float|None
    @property
    def at(self):
        return self.alert.when
    @property
    def hit(self):
        return self.outcome=='原极值确认'
    @property
    def lead(self):
        return (self.resolution-self.at)//M if self.hit else 0
    @property
    def link(self):
        return self.cue.identity+(self.resolution,)


def score(folder,sym,tick,five,events,observed,finish):
    """此处才按实际时间取未来处置和价格。正式点独立保留。"""
    begin=int(tick[0,0])
    answers={int(r['seq']):r for r in read_csv(folder/(sym+'_outcomes.csv')) if int(r['seq']) in observed}
    formal=[settle(cue(sym,five,r,FORMAL),five) for r in read_csv(folder/(sym+'_formal.csv'))]
    keys={f.cue.key_at for f in formal}
    scored={m:{} for m in MODES}
    for mode,group in events.items():
        for key,a in group.items():
            x=observed[a.seq]
            r=answers[a.seq]
            assert x.at==int(r['at']) and x.at<=a.when<x.at+W
            res=int(r['resolved']) if r['resolved'] else None
            status=r['status']
            if res is not None:
                assert a.when<res<=a.when+LAG and res%W==0
            elif a.when+LAG<=finish:
                status='超出48根'
            j=(a.when-begin)//M
            entry=last=bp=None
            if j+30<=len(tick):
                assert int(tick[j,0])==a.when and int(tick[j+29,0])+M==a.when+30*M
                entry=float(tick[j,1]);last=float(tick[j+29,4])
                bp=x.side*10000*(last-entry)/entry
            m=Mark(x,a,status,res,entry,last,bp)
            if m.hit:
                assert m.link in keys and m.lead>0
            scored[mode][key]=m
    return scored,formal


def verify_prefix(data,early):
    n=0
    for mode in MODES:
        prefix={k:v for k,v in data[mode].items() if v.when<=CUTOFF}
        assert prefix==early[mode],mode
        n+=len(prefix)
    return n


def interval(seq,spans_,need):
    return [v for v in seq.values() if any(lo<=v.at and (v.at<=hi-LAG if need else v.at<hi) for lo,hi in spans_)]


def features(x,orig):
    n=len(x)
    h=sum(u.hit for u in x)
    wins=sum(u.bp>0 for u in x)
    leads=[u.lead for u in x if u.hit]
    wait=[(u.at-orig[make_key(u.cue)].at)//M for u in x]
    return dict(满期=n,顺向=wins,顺向率=ratio(wins,n),均值bp=avg([u.bp for u in x]),命中=h,
        确认率=ratio(h,n),命中提前中位分=median(leads) if leads else None,平均等待分=avg(wait),同刻=sum(k==0 for k in wait),
        先于下一主钟=sum(0<k<5 for k in wait),晚于或等一整根=sum(k>=5 for k in wait))


def summary(seq,formal,spans_,orig):
    targets=[f for f in formal if any(lo<=f.cue.at<hi for lo,hi in spans_)]
    all_keys={f.cue.key_at for f in targets}
    hits=[v for v in interval(seq,spans_,False) if v.hit and v.link in all_keys
          and any(lo<=v.at<v.resolution<hi for lo,hi in spans_)]
    kept={r.link:r for r in hits}
    assert len(kept)==len(hits)
    tail=[f for f in targets if f.cue.key_at not in kept and any(a<=f.cue.at<=b-LAG for a,b in spans_)]
    due=interval(seq,spans_,True)
    prices=[v.bp for v in due+tail]
    n=len(targets)
    w=sum(p>0 for p in prices)
    return dict(**features(due,orig),正式点=n,提前覆盖=len(hits),覆盖率=ratio(len(hits),n),
        全体平均早分钟=round(sum(v.lead for v in hits)/n,6),补位=len(tail),整套顺向=w,整套总数=len(prices),
        整套顺向率=ratio(w,len(prices)),整套均值bp=avg(prices)),due,kept

def compare(a,b,ranges):
    old={make_key(r.cue):r for r in a}
    records=[(old[make_key(y.cue)],y) for y in b if make_key(y.cue) in old]
    same=[(x,y) for x,y in records if x.cue.identity==y.cue.identity and x.cue.version==y.cue.version]
    late=[(x,y) for x,y in same if x.at<y.at<x.at+30*M]
    begin=week(ranges[0][0])
    n=week(ranges[-1][1]-LAG)-begin+1
    low=high=None
    if n>=8:
        groups=np.zeros((n,4))
        for i,v in enumerate((a,b)):
            for e in v:
                groups[week(e.at)-begin,2*i:2*i+2]+=(1,int(e.bp>0))
        delta=[]
        rng=np.random.default_rng(20261227)
        for _ in range(20):
            s=groups[rng.integers(0,n,(500,n))].sum(axis=1)
            base,u,after,v=s[(s[:,0]>0)&(s[:,2]>0)].T
            delta.extend(100*(v/after-u/base))
        low,high=[round(float(x),6) for x in np.percentile(delta,[2.5,97.5])]
    return dict(同号=len(records),同版=len(same),同版晚30分及以上=sum(y.at-x.at>=30*M for x,y in same),
        可比推迟=len(late),条件原顺向=sum(x.bp>0 for x,y in late),
        各自顺向=sum(y.bp>0 for x,y in late),同截止顺向=sum(y.cue.side*(x.finish-y.entry)>0 for x,y in late),
        可比推迟均分=avg([(y.at-x.at)//M for x,y in late]),早报下限pp=low,早报上限pp=high)


def detail(venue,full):
    out=[]
    for k,v in full[Q].items():
        c=v.cue
        for m in MODES:
            e=full[m].get(k)
            out.append(dict(平台=venue,币=c.coin,方案=m,编号=c.sig,跟随=c.follow,点型=c.point,原分支=c.branch,
                原毫秒=v.at,原版=c.version,原极值时刻=c.extreme,原极值价格=c.price,原行情=c.state,
                原有向=side_reg(c),原顺向bp=v.bp,动作=e.alert.action if e else '未发',
                触发估计=e.alert.estimate if e else None,主收盘毫秒=e.cue.at if e else None,
                发报毫秒=e.at if e else None,等待分钟=(e.at-v.at)//M if e else None,
                版本=e.cue.version if e else None,极值毫秒=e.cue.extreme if e else None,极值价=e.cue.price if e else None,
                次开=e.entry if e else None,终点=e.finish if e else None,方向bp=e.bp if e else None,处置=e.outcome if e else None,
                处置毫秒=e.resolution if e else None,提前分钟=e.lead if e and e.hit else None))
    return out


def run(venue,prior,cache,job,fitted,target):
    target.mkdir(parents=True,exist_ok=False)
    meta=json.loads((fitted/'拟合.json').read_bytes())
    assert meta['平台']==venue and meta['版本']=='G2' and meta['截止']==END
    assert meta['程序']==digest(Path(__file__).with_name('分钟估计.py'))
    assert all(digest(fitted/k)==v for k,v in meta['输出'].items())
    first=meta['起点']
    if venue=='OKX':
        src=prices=job/'x1/phase/OKX/0'
        base=digest(job/'x1/phase/底稿.json')
    else:
        src=job/'stream'/venue
        prices=prior/('long-'+venue)
        base=digest(job/'stream/连续输入.json')
    full={m:{} for m in MODES}
    formal=[];checks=[]
    for coin in COINS:
        seq=files(cache,venue,coin)
        assert meta['输入'][coin]=={f.name:digest(f) for f in seq}
        tick=load_ticks(seq,first)
        five=frame(prices/(coin+'_bars.csv'))
        forecasts=np.load(fitted/(coin+'.npy'),mmap_mode='r',allow_pickle=False)
        events,book=clocks(src,five,tick,forecasts,coin,END)
        n=(CUTOFF-first)//M
        clipped,_=clocks(src,five[:n//5],tick[:n],forecasts[:n],coin,CUTOFF)
        checks.append(dict(币=coin,截止=stamp(CUTOFF),核对时钟=verify_prefix(events,clipped),差异=0))
        scores,real=score(src,coin,tick,five,events,book,END)
        print(venue,coin,{k:len(v) for k,v in scores.items()},len(real),flush=True)
        for m in MODES:
            full[m].update(scores[m])
        formal.extend(real)
        del tick,five,forecasts,book,events,clipped
    tables=[];matched=[];cells=[]
    for title,periods in spans().items():
        ref,due0,kept0=summary(full[Q],formal,periods,full[Q])
        for m in MODES:
            v,due,kept=summary(full[m],formal,periods,full[Q])
            tag=dict(平台=venue,分期=title,方案=m)
            tables.append(dict(**tag,**v,新增=len(kept.keys()-kept0.keys()),丢失=len(kept0.keys()-kept.keys()),
                        早报差pp=round(v['顺向率']-ref['顺向率'],6),
                        全体平均提前差分=round(v['全体平均早分钟']-ref['全体平均早分钟'],6)))
            if title not in CHECK:
                continue
            if m!=Q:
                matched.append(dict(**tag,**compare(due0,due,periods)))
            groups=defaultdict(list)
            for item in due:
                c=full[Q][make_key(item.cue)].cue
                for label,k in [('原有向格',c.family+'·'+side_reg(c)),('点型',c.point),('点类',c.family),
                            ('原行情',c.state),('原分支',c.branch),('币',c.coin),('动作',item.alert.action)]:
                    groups[label,k].append(item)
            for (label,k),values in groups.items():
                cells.append(dict(**tag,维度=label,分组=k,**features(values,full[Q])))
    for name,records in [('方案',tables),('配对',matched),('分组',cells),('发报截断',checks)]:
        table(target/(name+'.csv'),records)
    write_gzip(target/'逐次.csv.gz',detail(venue,full))
    dump(target/'指纹.json',dict(版本='G2',平台=venue,原料=base,回归=digest(fitted/'拟合.json'),
         观察门槛=COST,上限根=LIMIT,重抽种子=20261227,
         程序={p:digest(Path(__file__).with_name(p)) for p in ['分钟择时.py','分钟估计.py','价格增量.py',
            '分型接续.py','分型协同.py','分型样本.py']},
         输出={p.name:digest(p) for p in sorted(target.iterdir())}))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('复算需要启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('venue',choices=['Binance','OKX'])
    for key in ('prior','cache','job','fitted','target'):
        p.add_argument(key,type=Path)
    run(**vars(p.parse_args()))
