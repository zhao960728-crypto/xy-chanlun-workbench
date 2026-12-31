"""五分钟首报研究。每次迭代只向判断器暴露当前候选及此前行情。定价与处置单独联接。"""
from __future__ import annotations
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
import numpy as np

from 分型底稿 import M,W,END,COINS,VENUES,digest,dump
from 统计 import table
from 方向统计 import ms,stamp
from 连续检验 import week

LAG=48*W
TYPES=('一类','二类','类二','三类')
SIDES=('买','卖')
POINTS=tuple(t.replace('类','')+s if t!='类二' else t+s for t in TYPES for s in SIDES)
BOTH='全部'
STATES=(BOTH,'上行','下行','震荡')
QUICK,TURN,EXT,FORMAL='全部快验','分型快验','延伸快验','正式确认'
BRANCHES=(QUICK,TURN,EXT,FORMAL)
OLD,NEW,TRANSFER,COMMON,DEC='长期','近期','迁移合并','共同前期','12月'
HIT='原极值确认'


def spans():
    def part(a,b):
        return [(ms(a),ms(b))]
    y1=part('2024-01-01','2025-01-01')
    y2=part('2025-01-01','2025-08-18')
    return {
        OLD:part('2021-01-01','2026-09-01'),NEW:part('2026-09-01','2026-12-26'),
        TRANSFER:y1+y2,COMMON:part('2025-12-01','2026-09-01'),DEC:part('2026-12-01','2026-12-26'),
        '2021年':part('2021-01-01','2022-01-01'),'2022年':part('2022-01-01','2023-01-01'),
        '2023年':part('2023-01-01','2024-01-01'),'2024年':y1,'2025年前段':y2,
        '9至11月':part('2026-09-01','2026-12-01'),
        **{str(m)+'月':part(f'2026-{m:02d}-01',f'2026-{m+1:02d}-01') for m in (9,10,11)}
    }


def read_csv(f):
    with f.open(encoding='utf-8-sig',newline='') as handle:
        yield from csv.DictReader(handle)


def ratio(x,n):
    return round(100*x/n,6) if n else None


def avg(values):
    return round(float(sum(values))/len(values),6) if len(values) else None


def frame(f):
    raw=np.loadtxt(f,delimiter=',',skiprows=1,ndmin=2)
    assert raw.shape[1]==6 and np.isfinite(raw).all() and np.all(np.diff(raw[:,0])==W)
    assert np.all(raw[:,3]>0) and np.all(raw[:,5]>=0)
    assert np.all(raw[:,2]>=np.maximum(raw[:,1],raw[:,4]))
    assert np.all(raw[:,3]<=np.minimum(raw[:,1],raw[:,4]))
    return raw


def regime(c):
    """c 的最后一个数是 i−1。按时间顺序相加，与桌面读数对照。"""
    if len(c)<73:
        return '未预热',None
    c=c[-73:]
    scale=sum(float(c[j]-c[j-1])**2 for j in range(1,73))**.5
    z=float(c[-1]-c[0])/scale if scale else 0.
    return ('上行' if z>=1 else '下行' if z<=-1 else '震荡'),z


@dataclass(frozen=True,slots=True)
class Cue:
    coin:str
    idx:int
    at:int
    sig:str
    follow:int
    version:int
    extreme:int
    price:float
    close:float
    side:int
    family:str
    point:str
    state:str
    z:float | None
    branch:str
    seq:int
    seen:int
    prior:bool
    @property
    def delay(self):
        return (self.at-self.extreme)//W-1
    @property
    def identity(self):
        return self.sig,self.follow,self.extreme,self.price
    @property
    def key(self):
        return self.identity+(self.at,self.version)
    @property
    def group(self):
        return (BOTH,self.point,self.family,'买点' if self.side>0 else '卖点',self.coin)
    @property
    def key_at(self):
        return self.identity+(self.at,)


@dataclass(frozen=True,slots=True)
class Fact:
    cue:Cue
    status:str
    result_at:int|None
    entry:float|None
    exit:float|None
    bp:float|None
    @property
    def hit(self):
        return self.status==HIT
    @property
    def lead(self):
        return (self.result_at-self.cue.at)//W if self.hit else None
    @property
    def link(self):
        return self.cue.identity+(self.result_at,)


def cue(coin,raw,row,branch,prior=False):
    t=int(row['at'])
    i=(t-int(raw[0,0]))//W-1
    assert 0<=i<len(raw) and t==raw[i,0]+W and float(row['close'])==raw[i,4]
    k,s,f=map(int,(row['kind'],row['side'],row['follow']))
    assert k in (1,2,3) and s in (-1,1) and (f==0 or k==2)
    fam='类二' if f else ('','一类','二类','三类')[k]
    name=('类二' if f else fam[0])+('买' if s>0 else '卖')
    zone,z=regime(raw[max(0,i-73):i,4])
    e=int(row['extreme'])
    seen=int(row.get('seen',t))
    assert e+W<=t and seen<=t and (t-e)%W==0
    return Cue(coin,i,t,row['id'],f,int(row['version']),e,float(row['price']),float(row['close']),s,
               fam,name,zone,z,branch,int(row.get('seq',-1)),seen,prior)


def quick_rows(path,limit=None):
    """恢复首次快验。早报取当根条件，首报之前出现过分型另记。"""
    issued=set()
    seen_turn=set()
    for i,row in enumerate(read_csv(path)):
        at=int(row['at'])
        if limit is not None and at>limit:
            break
        assert int(row['seq'])==i
        key=(row['legStart'] or row['extreme'],row['kind'],row['side'],row['follow'])
        ver=key+(row['version'],)
        eligible=row['eligible']=='1'
        ext=eligible and int(row['span'])>=4 and row['extending']=='1'
        turn=eligible and row['opposite']=='1'
        move=float(row['move'])
        accepted=(ext and move>=2.5) or (turn and move>=1.25)
        assert ext==(row['selected']=='1') and accepted==(row['quick']=='1')
        now=accepted and key not in issued
        assert now==(row['firstQuick']=='1')
        if now:
            assert not (ext and turn)
            issued.add(key)
            yield row,EXT if ext else TURN,ver in seen_turn
        if turn:
            seen_turn.add(ver)


def settle(c,raw,outcome=None):
    """仅在完成分层后给统计程序读处置和价格。"""
    if c.branch==FORMAL:
        state,clock='正式',None
    else:
        assert int(outcome['seq'])==c.seq and int(outcome['at'])==c.at
        state=outcome['status']
        clock=int(outcome['resolved']) if outcome['resolved'] else None
        assert clock is None or c.at<clock<=c.at+LAG
        if clock is None and c.idx+48<len(raw):
            state='超出48根'
    if c.idx+6>=len(raw):
        return Fact(c,state,clock,None,None,None)
    entry=float(raw[c.idx+1,1])
    finish=float(raw[c.idx+6,4])
    assert raw[c.idx+1,0]==c.at and raw[c.idx+6,0]+W==c.at+6*W
    return Fact(c,state,clock,entry,finish,10000*c.side*(finish-entry)/entry)


def load_coin(folder,bar_folder,coin,source=None):
    meta=json.loads((folder/(coin+'.ready')).read_bytes())
    bars=frame(bar_folder/(coin+'_bars.csv'))
    assert meta['firstOpen']==bars[0,0] and meta['lastClose']==bars[-1,0]+W and len(bars)==meta['bars']
    quick={int(row['seq']):cue(coin,bars,row,branch,prior)
           for row,branch,prior in quick_rows(folder/(coin+'.csv'))}
    strict=[settle(cue(coin,bars,r,FORMAL),bars) for r in read_csv(folder/(coin+'_formal.csv'))]
    official={v.cue.key_at:v for v in strict}
    assert len(official)==len(strict)==meta['formal']
    results=[settle(quick[int(r['seq'])],bars,r) for r in read_csv(folder/(coin+'_outcomes.csv'))
             if int(r['seq']) in quick]
    assert len(results)==len(quick)==meta['quick']
    assert len({v.cue.key for v in results})==len(results)
    hits=[v for v in results if v.hit]
    assert all(v.link in official and 0<v.lead<=48 for v in hits)
    assert len({v.link for v in hits})==len(hits)
    if source:
        check_ledger(results+strict,source)
    return results,strict


def check_ledger(facts,source):
    d=json.loads(source.read_bytes())
    q={v.cue.key:v for v in facts}
    paths={v['key']:v for v in d['paths']}
    res={v['key']:v for v in d['outcomes']}
    for e in d['notices']:
        if e['quick'] or e['formal']:
            x=q.pop((e['id'],e['follow'],e['extreme'],e['price'],e['at'],e['version']))
            assert e['seen']==x.cue.seen and e['close']==x.cue.close
            assert e['side']==x.cue.side and e['name']==x.cue.point,(e['name'],x.cue.point)
            if not e['formal']:
                assert bool(e['extension'])==(x.cue.branch==EXT)
                o=res.get(e['key'])
                assert not o or (o['at']==x.result_at and o['status']==x.status)
            p=paths.get(e['key'])
            assert (p is None)==(x.bp is None)
            if p is not None:
                assert p['entry']==x.entry and p['finish']==x.exit and abs(p['move']*10000-x.bp)<1e-8
    assert not q


def load(job,prior,venue,offset=None):
    early,strict=[],[]
    if offset is None:
        folder=job/'stream'/venue
        prices=prior/('long-'+venue)
        ledger=prior/('app-long-'+venue)
    else:
        folder=prices=job/'phase'/venue/str(offset)
        ledger=(prior/('app-decO' if venue=='OKX' else 'app-long-Binance')) if offset==0 else None
    for coin in COINS:
        a,b=load_coin(folder,prices,coin,ledger/(coin+'.json') if ledger else None)
        early.extend(a)
        strict.extend(b)
    return [sorted(items,key=lambda x:(x.cue.at,x.cue.coin,x.cue.seq)) for items in (early,strict)]


def include(events,periods,closed=False):
    return [r for r in events if any(lo<=r.cue.at and (r.cue.at<=hi-LAG if closed else r.cue.at<hi) for lo,hi in periods)]


def summary(records,strict=False):
    assert all(v.bp is not None for v in records)
    n=len(records)
    wins=sum(r.bp>0 for r in records)
    good=[v.lead for v in records if v.hit]
    return dict(满期=n,顺向=wins,顺向率=ratio(wins,n),均值bp=avg([v.bp for v in records]),
                命中=None if strict else len(good),确认率=None if strict else ratio(len(good),n),
                命中提前中位=median(good) if good else None,早至少三根=None if strict else sum(x>=3 for x in good))


def batches(events,conditions):
    parts={name:[] for name in conditions}
    for e in events:
        for g in e.cue.group:
            if g in parts:
                parts[g].append(e)
    return parts
