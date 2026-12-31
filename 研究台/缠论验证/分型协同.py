"""C1。只用 2023 年前物理截断材料生成参数，锁定后逐收盘回放并比较所有机会。"""
from __future__ import annotations
from dataclasses import dataclass,field
from decimal import Decimal
from fractions import Fraction
from collections import defaultdict
from pathlib import Path
from statistics import median
from itertools import product
import argparse,json
import numpy as np

from 分型样本 import (
    W,LAG,END,VENUES,COINS,TYPES,POINTS,QUICK,TURN,EXT,FORMAL,BOTH,OLD,NEW,TRANSFER,COMMON,DEC,
    cue,settle,frame,summary,read_csv,ratio,avg,include,stamp,ms,week,spans,table,digest,dump,check_ledger
)
from 分型底稿 import stream

EARLY=('照常','净空0.25','净空0.50','净空1.00','净空0.50且幅度2')
LATE=('照常','小净空','超3.5','收在外20%','所有延伸')
PARMS=tuple(product(range(5),repeat=2))
CELLS=tuple(f+'·'+z for f in TYPES for z in ('顺势','逆势','震荡'))
CUT=ms('2023-01-01')
TRAIN=(spans()['2021年'][0],spans()['2022年'][0])
LABEL='C1'
REFERENCE='原快验'
TOUCH='提前'
POST='等待一根'
RETRY='重新达标'
PHASES=(NEW,TRANSFER,COMMON,'2023年','2024年','2025年前段',DEC)


def make_key(c):
    return c.coin,c.sig,c.follow


def state(c):
    if c.z is None:
        return '未预热'
    return c.family+'·'+('震荡' if c.state=='震荡' else '顺势' if c.side*c.z>=1 else '逆势')


def cut(prior,folder):
    """物理截断底稿。重建内核输入时不带 2023 年及以后的五分钟柱。"""
    details={}
    for venue in VENUES:
        target=folder/venue
        target.mkdir(parents=True,exist_ok=False)
        for coin in COINS:
            name=coin+'_bars.csv'
            src=prior/('long-'+venue)/name
            with src.open('rb') as f,(target/name).open('xb') as out:
                out.write(f.readline())
                for b in f:
                    if int(b.split(b',',1)[0])>=CUT:
                        break
                    out.write(b)
            stream(target,target,coin,CUT)
            details[venue+coin]={p.name:digest(p) for p in sorted(target.glob(coin+'*'))}
    dump(folder/'截断记录.json',details)


@dataclass(slots=True)
class Route:
    cell:str
    at:int
    pending:tuple|None=None
    fired:dict=field(default_factory=dict)

    def issue(self,decisions,c,label):
        for num in decisions:
            if num not in self.fired:
                self.fired[num]=(c.seq,label)


def current(row):
    return int(row['version']),int(row['extreme']),Decimal(row['price'])


def decide(route,c,row,bar,codes):
    """决策函数只收当前候选、该柱价格和此前状态。"""
    if len(route.fired)==len(codes):
        return
    on=row['quick']=='1'
    ext=row['selected']=='1'
    if route.pending is not None:
        time,identity=route.pending
        assert time<c.at
        if time+W==c.at and identity==current(row) and row['eligible']=='1':
            route.issue(codes,c,POST)
        elif on:
            route.issue(codes,c,RETRY)
        return
    if not on and not ext:
        return
    # 标准柱实际余量用十进制除以当前 ATR 的文本值。幅度与内核阈值同口径。
    atr=Decimal(row['atr'])
    if not atr.is_finite() or atr<=0:
        assert not on
        return
    clearance=Decimal(row['clearance'])/atr
    move=float(row['move'])
    if on:
        assert row['firstQuick']=='1'
        route.pending=(c.at,current(row))
        if not ext:
            assert row['opposite']=='1'
            route.issue(codes,c,TURN)
            return
        high,low,close=(Decimal(str(float(bar[k]))) for k in (2,3,4))
        dist=high-close if c.side>0 else close-low
        outer=high>low and dist*5<=high-low
        wait=(False,clearance<Decimal('0.25'),move>=3.5,outer,True)
        route.issue((i for i in codes if not wait[PARMS[i][1]]),c,EXT)
    elif ext and 1.25<=move<2.5:
        tests=(False,clearance>=Decimal('0.25'),clearance>=Decimal('0.50'),clearance>=1,
               clearance>=Decimal('0.50') and move>=2)
        route.issue((i for i in codes if tests[PARMS[i][0]]),c,TOUCH)


def process(folder,prices,coin,plans=None,original=None):
    raw=frame(prices/(coin+'_bars.csv'))
    meta=json.loads((folder/(coin+'.ready')).read_bytes())
    assert meta['firstOpen']==raw[0,0] and meta['lastClose']==raw[-1,0]+W
    frozen=plans is not None
    routes={}
    keep={}
    last=0
    reference=set()
    for i,r in enumerate(read_csv(folder/(coin+'.csv'))):
        assert int(r['seq'])==i and int(r['at'])>=last
        last=int(r['at'])
        k=(coin,r['id'],int(r['follow']))
        route=routes.get(k)
        if not route and r['selected']=='0' and r['quick']=='0':
            continue
        if r['firstQuick']=='1':
            assert k not in reference
            reference.add(k)
        if route and len(route.fired)==(2 if frozen else len(PARMS)):
            continue
        branch=TURN if r['opposite']=='1' and r['selected']=='0' else EXT
        c=cue(coin,raw,r,branch)
        assert make_key(c)==k
        if not route:
            route=routes[k]=Route(state(c),c.at)
        n=len(route.fired)
        codes=((0,plans.get(route.cell,0)) if frozen else range(len(PARMS)))
        decide(route,c,r,raw[c.idx],codes)
        if n!=len(route.fired):
            keep[c.seq]=c
    assert len(reference)==meta['quick'] and reference=={k for k,g in routes.items() if 0 in g.fired}
    # 与决策循环分离。到此才允许读取结果和正式确认。
    marks={int(p['seq']):settle(keep[int(p['seq'])],raw,p) for p in read_csv(folder/(coin+'_outcomes.csv'))
           if int(p['seq']) in keep}
    assert len(marks)==len(keep)
    actual=[settle(cue(coin,raw,r,FORMAL),raw) for r in read_csv(folder/(coin+'_formal.csv'))]
    positions={e.cue.key_at for e in actual}
    assert len(positions)==len(actual) and all(not f.hit or f.link in positions for f in marks.values())
    if original:
        check_ledger([marks[a.fired[0][0]] for a in routes.values() if 0 in a.fired]+actual,original)
    return routes,marks,actual


def combine_sources(folder,prices,plans=None,book=None):
    paths,days,formal={},{},[]
    for coin in COINS:
        route,facts,strict=process(folder,prices,coin,plans,(book/(coin+'.json')) if book else None)
        paths.update(route)
        days[coin]=facts
        formal.extend(strict)
    return paths,days,formal

def training(paths,days):
    # 两个年度各留足 48 根，年界新柱与年界标签不进入开发。
    per={c:[{} for _ in PARMS] for c in CELLS}
    for k,g in paths.items():
        if g.cell not in per:
            continue
        for lo,hi in TRAIN:
            if not lo<=g.at<hi:
                continue
            for i,(seq,_) in g.fired.items():
                r=days[k[0]][seq]
                if g.at<=r.cue.at and r.cue.at+LAG<hi:
                    per[g.cell][i][k]=r

    def stats(x,base):
        changed=len(x.keys() ^ base.keys())+sum(x[k].cue.key!=base[k].cue.key for k in x.keys() & base.keys())
        return (len(x),sum(v.hit for v in x.values()),sum(v.lead or 0 for v in x.values()),
                sum(v.bp>0 for v in x.values()),changed)
    return {c:[stats(x,rows[0]) for x in rows] for c,rows in per.items()}


def choose(dev,folder):
    pools={}
    for ven in VENUES:
        f=dev/ven
        a,b,_=combine_sources(f,f)
        pools[ven]=training(a,b)
    selected={}
    report=[]
    summary_=[]
    for c in CELLS:
        rank=[]
        for k,(pre,post) in enumerate(PARMS):
            favorable=[]
            steps=hits=changes=0
            for v in VENUES:
                sample=pools[v][c]
                n,h,t,w,m=sample[k]
                n0,h0,t0,w0,_=sample[0]
                okay=bool(n0>=50 and n and h>=h0 and h*n0>=h0*n and t*100>=95*t0 and w*n0>=w0*n)
                if okay:
                    favorable.append(Fraction(w,n)-Fraction(w0,n0))
                steps+=t
                hits+=h
                changes+=m
                report.append(dict(分格=c,平台=v,序号=k,抢先=EARLY[pre],延迟=LATE[post],满足约束=int(okay),满期=n,确认=h,
                                   确认率=ratio(h,n),顺向=w,顺向率=ratio(w,n),提前总根=t,变化数=m))
            if len(favorable)==2:
                rank.append((min(favorable),steps,hits,-changes,-k))
        best=-max(rank)[-1] if rank else 0
        selected[c]=best
        early,late=PARMS[best]
        summary_.append(dict(分格=c,选取序号=best,抢先=EARLY[early],延迟=LATE[late],可用组合=len(rank),
                             最小方向增量pp=round(float(max(rank)[0])*100,6) if rank else None,
                             合计变更=-max(rank)[3] if rank else 0))
    folder.mkdir(parents=True,exist_ok=False)
    table(folder/'开发比较.csv',report)
    table(folder/'锁定分格.csv',summary_)
    dump(folder/'冻结.json',dict(版本=LABEL,规则=selected,训练截止=CUT,材料=digest(dev/'截断记录.json'),
                               程序=digest(Path(__file__)),样本=digest(Path(__file__).with_name('分型样本.py'))))
    print('锁定',selected,flush=True)


def actual(paths,days,choice):
    pairs={}
    for k,r in paths.items():
        index=choice.get(r.cell,0)
        if index in r.fired:
            ticket,how=r.fired[index]
            pairs[k]=days[k[0]][ticket],how
    return pairs


def different(paths,days,plan,cap=None):
    """截断和全长各自运行后，逐时点比较入组、真实版本和发报。"""
    laws={}
    for key,r in paths.items():
        if cap and r.at>cap:
            continue
        for i in {0,plan.get(r.cell,0)}:
            if i in r.fired:
                seq,label=r.fired[i]
                rec=days[key[0]][seq].cue
                if cap and rec.at>cap:
                    continue
                laws[key,i]=(r.at,r.cell,rec.key,label,rec.close)
    return laws


def unique(x):
    out={make_key(v.cue):v for v in x}
    assert len(out)==len(x)
    return out


def paired(base,after):
    a,b=unique(base),unique(after)
    both=a.keys() & b.keys()
    fixed=[k for k in both if a[k].cue.identity==b[k].cue.identity]
    moved=[k for k in fixed if a[k].cue.at!=b[k].cue.at]
    shared=[k for k in moved if b[k].cue.at<a[k].cue.at+6*W]
    return dict(同号=len(both),替换极值=len(both)-len(fixed),同价同极值改时=len(moved),有效同截止=len(shared),
                变更早报=sum(a[k].cue.at>b[k].cue.at for k in moved),变更晚报=sum(a[k].cue.at<b[k].cue.at for k in moved),
                改时原顺向=sum(a[k].bp>0 for k in moved),改时试验顺向=sum(b[k].bp>0 for k in moved),
                同截止原顺向=sum(a[k].bp>0 for k in shared),
                同截止试验顺向=sum((a[k].exit-b[k].entry)*b[k].cue.side>0 for k in shared),
                仅原快验=len(a.keys()-b.keys()),仅试验=len(b.keys()-a.keys()))


def summarize(early,formal,periods):
    f=include(formal,periods)
    due=include(early,periods,True)
    real={x.cue.key_at:x for x in f}
    for v in due:
        assert v.bp is not None
    hits=[e for e in include(early,periods)
          if e.hit and e.link in real and any(lo<=e.cue.at<e.result_at<hi for lo,hi in periods)]
    matched={e.link:e for e in hits}
    assert len(hits)==len(matched)
    fill=[x for x in include(formal,periods,True) if x.cue.key_at not in matched]
    book=due+fill
    n=len(f)
    s=sum(x.bp>0 for x in book)
    return dict(**summary(due),正式点=n,提前覆盖=len(hits),覆盖率=ratio(len(hits),n),
                全体平均早分钟=round(sum(x.lead for x in hits)*5/n,6) if n else None,
                距极值中位分钟=median([v.cue.delay*5 for v in due]) if due else None,
                补位=len(fill),整套总数=len(book),整套顺向=s,整套顺向率=ratio(s,len(book)),
                整套均值bp=avg([x.bp for x in book])),due,book


def paired_ci(x,y,interval):
    first=week(interval[0][0])
    n=week(interval[-1][1]-LAG)-first+1
    if n<8 or not x or not y:
        return (None,None,0)
    vals=np.zeros((n,4))
    for j,events in enumerate((x,y)):
        for r in events:
            k=week(r.cue.at)-first
            vals[k,2*j]+=1
            vals[k,2*j+1]+=int(r.bp>0)
    rng=np.random.default_rng(20261227)
    draws=[]
    for _ in range(20):
        groups=vals[rng.integers(0,n,(500,n))].sum(axis=1)
        a,u,b,v=groups[(groups[:,0]>0)&(groups[:,2]>0)].T
        draws.extend(100*(v/b-u/a))
    return tuple(round(float(x),6) for x in np.percentile(draws,[2.5,97.5]))+(len(draws),)

def evaluate(prior,job,dev,model,output,extra=None):
    report=json.loads((model/'冻结.json').read_bytes())
    assert digest(Path(__file__))==report['程序']
    assert digest(Path(__file__).with_name('分型样本.py'))==report['样本']
    assert report['训练截止']==CUT and report['材料']==digest(dev/'截断记录.json')
    plans=report['规则']
    assert set(plans)==set(CELLS)
    full,pairs,detail,cuts,impact=[],[],[],[],[]
    for ven in VENUES:
        groups={**spans(),'开发合并':list(TRAIN)}
        if extra:
            sample=extra/ven
            prices=Path((sample/'prices.txt').read_text('utf-8').strip())
            books=prices.with_name('app-'+prices.name)
            a,b=('2020-01-01','2020-09-01') if ven=='Binance' else ('2026-12-26','2026-12-27')
            groups={'补查 '+a:[(ms(a),ms(b))]}
        else:
            sample=job/'stream'/ven
            prices=prior/('long-'+ven)
            books=prior/('app-long-'+ven)
        paths,days,formal=combine_sources(sample,prices,plans,books)
        print(ven,len(paths),len(formal),flush=True)
        if not extra:
            early,calendar,_=combine_sources(dev/ven,dev/ven,plans)
            compared=different(early,calendar,plans)
            assert compared==different(paths,days,plans,CUT)
            cuts.append(dict(平台=ven,截止=stamp(CUT),时钟条数=len(compared),差异=0))
        routes={REFERENCE:actual(paths,days,{}),LABEL:actual(paths,days,plans)}
        feeds={tag:sorted([v[0] for v in data.values()],key=lambda f:(f.cue.at,f.cue.coin,f.cue.seq))
               for tag,data in routes.items()}
        for tag,way in routes.items():
            for key,(x,action) in way.items():
                r=x.cue
                start=paths[key]
                delta=routes[REFERENCE].get(key)
                detail.append(dict(平台=ven,阶段=tag,币=r.coin,编号=r.sig,跟随=r.follow,入组时刻=stamp(start.at),
                                   入组分格=start.cell,规则=plans.get(start.cell,0) if tag==LABEL else 0,动作=action,
                                   发报=stamp(r.at),发报毫秒=r.at,点型=r.point,行情=r.state,版本=r.version,
                                   极值=stamp(r.extreme),结构价=r.price,发报收盘=r.close,序号=r.seq,
                                   结果=x.status,处置=stamp(x.result_at) if x.result_at else None,命中=int(x.hit),
                                   提前根数=x.lead,次开=x.entry,第六收=x.exit,顺向bp=x.bp,
                                   原快验=stamp(delta[0].cue.at) if delta else None))
        for label,interval in groups.items():
            due=[]
            whole=[]
            for tag,events in feeds.items():
                fields,priced,book=summarize(events,formal,interval)
                due.append(priced)
                whole.append(book)
                full.append(dict(平台=ven,分期=label,阶段=tag,**fields))
                if extra or label in PHASES:
                    for name in TYPES+POINTS+('上行','下行','震荡'):
                        part=lambda e:name in e.cue.group or name==e.cue.state
                        # 只在点型固定时计算覆盖。行情行仅计发报自身，留空正式时钟字段。
                        if name in TYPES+POINTS:
                            s,_,_=summarize([v for v in events if part(v)],[v for v in formal if part(v)],interval)
                        else:
                            s={k:None for k in fields}
                            s.update(summary([v for v in priced if part(v)]))
                        impact.append(dict(平台=ven,分期=label,阶段=tag,分组=name,**s))
            lo,hi,d=paired_ci(*due,interval)
            wl,wh,u=paired_ci(*whole,interval)
            pairs.append(dict(平台=ven,分期=label,**paired(*due),
                              早报差下=lo,早报差上=hi,早报抽次=d,整套差下=wl,整套差上=wh,整套抽次=u))
    output.mkdir(exist_ok=False,parents=True)
    for key,values in [('方案对照',full),('时点对照',pairs),('发报明细',detail),('训练截断',cuts),('分行情点型',impact)]:
        table(output/(key+'.csv'),values)
    dump(output/'验证指纹.json',dict(锁定=digest(model/'冻结.json'),规则=plans,时钟='UTC',
         成交='只核验次开至第六收，平价未顺，不计费，不下单。',周重抽种子=20261227,
         结果={f.name:digest(f) for f in sorted(output.glob('*.csv'))}))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('mode',choices=('cut','fit','replay','extra'))
    cli.add_argument('prior',type=Path)
    cli.add_argument('job',type=Path)
    cli.add_argument('research',type=Path)
    cli.add_argument('--extra',type=Path)
    args=cli.parse_args()
    dev=args.research/'prefix'
    model=args.research/'policy'
    if args.mode=='cut':
        cut(args.prior,dev)
    elif args.mode=='fit':
        choose(dev,model)
    else:
        ex=args.mode=='extra'
        if ex and not args.extra:
            cli.error('需提供双所补查位置')
        evaluate(args.prior,args.job,dev,model,args.research/('extra' if ex else 'study'),args.extra if ex else None)
