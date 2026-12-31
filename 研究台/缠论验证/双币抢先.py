"""J1 双币同步回撤。先冻结实际首报，再另读处置、正式目标及后续价格。"""
from __future__ import annotations
import argparse,csv,gzip,json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import numpy as np
from 分型样本 import (M,W,END,COINS,TURN,EXT,FORMAL,cue,frame,read_csv,settle,
                    spans,stamp,table,digest,dump,ratio,avg,week,LAG)
from 分型协同 import make_key
from 分型接续 import Route,Q,side_reg,write_gzip,CAPS
from 分钟估计 import files,load_ticks,CUTOFF
from 分钟择时 import R,features,compare,summary
from 继续等待 import State,price,outcomes

J='J1'
CONST='固定双币'
SOFT='单币放宽'
PLANS=(Q,R,J,CONST,SOFT)


def dec(x):
    return Decimal(str(x))


def tr_sum(five,i):
    """不含快验柱及此后的 14 根 TR 总和，缺前收时不估计。"""
    if i<15:return Decimal(0)
    return sum(max(dec(h),dec(prev))-min(dec(l),dec(prev))
               for (_,_,h,l,_,_),prev in zip(five[i-14:i],five[i-15:i-1,4]))


class Clock:
    def __init__(self,row,c,peer):
        self.path=Route.launch(c,row)
        self.price=c.side*dec(row['price'])
        self.peer_tr=tr_sum(peer,c.idx)
        self.can_lead=c.z is not None and self.peer_tr>0
        self.sent={}
        self.issue(Q,c,c.at,self.path.fired[Q][1])

    def issue(self,k,c,t,action):
        if k in self.sent:return
        wait=(t-self.path.base.at)//M
        assert wait>=0 and c.at<=t<c.at+W and c.seen<=c.at
        self.sent[k]=State(wait,c,t,action,None)

    def step(self,c,row,opening,now,other):
        s=c.side
        h,l=(2,3) if s==1 else (3,2)
        reason=('重新达标' if not self.path.active else
                ('原生分型' if opening else '延伸后分型') if row['opposite']=='1' else '')
        if reason:
            for p in PLANS:self.issue(p,c,c.at,reason)
            return
        assert c.branch==EXT
        blocked=False
        for j,(a,b) in enumerate(zip(now,other,strict=True)):
            t=int(a[0])+M
            assert t==c.at+j*M and t==int(b[0])+M
            high,low,close,ph,pc=[s*dec(v) for v in (a[h],a[l],a[4],b[h],b[4])]
            if opening and not j:
                self.peak,self.edge,self.other,self.last=high,low,ph,pc
                continue
            # 主钟末分触价只跳过当分。下一主柱内再触原极值，冻结至复核。
            touched=low<=self.price
            blocked=j>0 and (blocked or touched)
            if not blocked and not touched and high<self.peak and close<self.edge:
                drop=self.peak-close
                if 2*drop>=self.path.atr:
                    for p in PLANS:self.issue(p,c,t,'分钟反转')
                elif 4*drop>=self.path.atr:
                    self.issue(SOFT,c,t,'本币四分之一')
                    if self.can_lead and pc<self.last:
                        for k,level in [(J,self.path.limit),(CONST,1)]:
                            if (self.other-pc)*56>=level*self.peer_tr:
                                self.issue(k,c,t,'双币回撤')
            self.peak=max(high,self.peak)
            self.edge=low
            self.other=max(ph,self.other)
            self.last=pc
            if len(self.sent)==len(PLANS):return


def generate(src,coin,own,peer,five,other,stop):
    assert len(own)==len(peer) and len(own)//5==len(five)==len(other)
    first=int(own[0,0])
    assert first+len(own)*M==stop and int(own[-1,0])+M==stop==int(peer[-1,0])+M
    records={}
    last=0
    for i,r in enumerate(read_csv(src/(coin+'.csv'))):
        t=int(r['at'])
        if t>stop:break
        assert i==int(r['seq']) and t>=last and int(r['seen'])<=t
        last=t
        key=coin,r['id'],int(r['follow'])
        opening=r['firstQuick']=='1'
        if opening:
            assert key not in records and r['quick']=='1'
            c=cue(coin,five,r,EXT if r['selected']=='1' else TURN)
            records[key]=clock=Clock(r,c,other)
        elif key in records:
            clock=records[key]
            if len(clock.sent)==len(PLANS):continue
            clock.path.see(r)
            if not clock.path.active and r['quick']!='1':continue
            c=cue(coin,five,r,clock.path.base.branch)
        else:
            assert r['quick']=='0'
            continue
        assert key==make_key(c)
        j=(t-first)//M-1
        clock.step(c,r,opening,own[j:j+5],peer[j:j+5])
    events={p:{} for p in PLANS}
    for k,cl in records.items():
        for p,e in cl.sent.items():
            events[p][k]=e
            if e.action!='重新达标':
                assert e.origin.version==cl.path.base.version and e.origin.identity==cl.path.base.identity
        if R in cl.sent:
            assert all(cl.sent[p].when<=cl.sent[R].when for p in PLANS)
        for p in (J,CONST):
            if p in cl.sent:assert cl.sent[SOFT].when<=cl.sent[p].when
    return events


def equal_ledger(source,scored):
    checked=set()
    with gzip.open(source,'rt',encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            p=r['方案']
            if p not in (Q,R):continue
            k=r['币'],r['编号'],int(r['跟随'])
            assert (p,k) not in checked
            checked.add((p,k))
            q=scored[Q][k].mark
            assert int(r['原毫秒'])==q.at and int(r['原版'])==q.cue.version
            if k not in scored[p]:
                assert r['动作']=='未发' and not r['发报毫秒']
                continue
            x=scored[p][k].mark
            assert int(r['发报毫秒'])==x.at and int(r['版本'])==x.cue.version
            assert int(r['主收盘毫秒'])==x.cue.at and r['动作']==x.alert.action
            assert int(r['极值毫秒'])==x.cue.extreme and float(r['极值价'])==x.cue.price
            assert (int(r['处置毫秒']) if r['处置毫秒'] else None)==x.resolution
            assert r['处置']==x.outcome
            for key,v in [('次开',x.entry),('终点',x.finish),('方向bp',x.bp)]:
                assert (float(r[key]) if r[key] else None)==v
    assert len(checked)==2*len(scored[Q])
    return len(checked)


def early_compare(due,ref,ranges):
    # 同版且改期在 30 分钟内的共同终点，以较早发报的第 30 分钟为止。
    old={make_key(o.cue):o for o in ref}
    pairs=[(x,old[make_key(x.cue)]) for x in due if make_key(x.cue) in old]
    same=[(x,y) for x,y in pairs if x.cue.identity==y.cue.identity and x.cue.version==y.cue.version]
    assert all(x.at<=y.at for x,y in pairs)
    fast=[(x,y) for x,y in same if 0<y.at-x.at<30*M]
    first=week(ranges[0][0])
    n=week(ranges[-1][1]-LAG)-first+1
    g=np.zeros((n,3),np.int64)
    for x,y in fast:
        g[week(x.at)-first]+=(1,x.bp>0,y.cue.side*(x.finish-y.entry)>0)
    cases,wins,late=map(int,g.sum(axis=0))
    lo=hi=None
    if n>=8 and cases:
        rng=np.random.default_rng(20261227)
        samples=[]
        for _ in range(20):
            z=g[rng.integers(n,size=(500,n))].sum(axis=1)
            a,b,c=z[z[:,0]>0].T
            samples.extend(100*(b-c)/a)
        lo,hi=[round(float(t),6) for t in np.percentile(samples,[2.5,97.5])]
    return dict(同号=len(pairs),同版=len(same),改期=sum(x.at<y.at for x,y in pairs),同版提前30分及以上=sum(y.at-x.at>=30*M for x,y in same),
        可比提前=cases,本方案顺向=wins,R1同截止顺向=late,R1等长顺向=sum(y.bp>0 for x,y in fast),
        同截止净增=wins-late,同截止下限pp=lo,同截止上限pp=hi,
        可比平均提前分=avg([(y.at-x.at)//M for x,y in fast]))

def run(venue,prior,cache,job,target):
    target.mkdir(exist_ok=False,parents=True)
    src=prices=job/'x1/phase/OKX/0' if venue=='OKX' else job/'stream'/venue
    if venue=='Binance':prices=prior/'long-Binance'
    prefix='g2O' if venue=='OKX' else 'g2B'
    meta=json.loads((job/(prefix+'-a')/'拟合.json').read_bytes())
    assert meta['平台']==venue and meta['截止']==END
    first=meta['起点']
    ledger=job/(prefix+'-final')/'逐次.csv.gz'
    tick={};bars={};checks=[];events={};formal=[]
    scores={p:{} for p in PLANS}
    for coin in COINS:
        seq=files(cache,venue,coin)
        assert meta['输入'][coin]=={p.name:digest(p) for p in seq}
        tick[coin]=load_ticks(seq,first)
        bars[coin]=frame(prices/(coin+'_bars.csv'))
        assert len(tick[coin])==5*len(bars[coin])
        for i,c in [(0,0),(0,1),(4,4)]:
            assert np.array_equal(tick[coin][i::5,c],bars[coin][:,c])
    for coin,other in zip(COINS,reversed(COINS)):
        def replay(t):
            n=(t-first)//M
            return generate(src,coin,tick[coin][:n],tick[other][:n],bars[coin][:n//5],bars[other][:n//5],t)
        all_=events[coin]=replay(END)
        intraminute=next(v.when for k,v in all_[J].items() if v.when>CUTOFF and v.when%W and v.action=='双币回撤'
                         and k in all_[R] and v.when<all_[R][k].when)
        for cut in (CUTOFF,intraminute):
            early=replay(cut)
            for p in PLANS:
                assert {k:e for k,e in all_[p].items() if e.when<=cut}==early[p],(coin,p,cut)
            checks.append(dict(币=coin,截至=stamp(cut),物理截断='柱内' if cut%W else '主收',核对=sum(map(len,early.values())),差异=0))
        print(venue,coin,'已固定发报', {k:len(v) for k,v in all_.items()},flush=True)
    clocks=[]
    for coin,seq in events.items():
        for k,q in seq[Q].items():
            c=q.origin
            for p in PLANS:
                e=seq[p].get(k)
                clocks.append(dict(平台=venue,币=coin,编号=c.sig,跟随=c.follow,方案=p,原毫秒=c.at,原版=c.version,
                    原分支=c.branch,点型=c.point,原行情=c.state,原有向=side_reg(c),动作=e.action if e else '未发',
                    主收盘毫秒=e.origin.at if e else None,发报毫秒=e.when if e else None,版本=e.origin.version if e else None,
                    极值毫秒=e.origin.extreme if e else None,极值价=e.origin.price if e else None,等待分=e.t if e else None))
    write_gzip(target/'首报.csv.gz',clocks)
    del clocks
    # 先落首报，再联接结论。保留全部未发、失效、移版和追认记录。
    outcomes_= []
    for coin,book in events.items():
        status=outcomes(src,coin,END)
        settled=[settle(cue(coin,bars[coin],r,FORMAL),bars[coin]) for r in read_csv(src/(coin+'_formal.csv'))]
        formal.extend(settled)
        real={f.cue.key_at for f in settled}
        assert len(real)==len(settled)
        for k,q in book[Q].items():
            for p in PLANS:
                if k not in book[p]:continue
                scores[p][k]=x=price(book[p][k],tick[coin],status,q.when)
                m=x.mark
                if m.hit:assert m.link in real and m.lead>0
                outcomes_.append(dict(平台=venue,币=coin,编号=k[1],跟随=k[2],方案=p,发报毫秒=m.at,
                    次开=m.entry,终点=m.finish,方向bp=m.bp,两分同止=int(x.fixed) if m.at+32*M<=END else None,
                    两分等长=int(x.rolling) if m.at+32*M<=END else None,处置=m.outcome,处置毫秒=m.resolution,提前分=m.lead if m.hit else None))
    del tick,bars,events
    checked=equal_ledger(ledger,scores)
    print(venue,'复核既有账',checked,'正式',len(formal),flush=True)
    write_gzip(target/'处置.csv.gz',outcomes_)
    del outcomes_
    all_marks={p:{k:x.mark for k,x in seq.items()} for p,seq in scores.items()}
    def extra(p,due):
        raw=[scores[p][make_key(e.cue)] for e in due]
        a,b=sum(x.fixed for x in raw),sum(x.rolling for x in raw)
        return dict(迟两分同止=a,迟两分同止率=ratio(a,len(raw)),迟两分等长=b,迟两分等长率=ratio(b,len(raw)))
    data=[];matched=[];cells=[];speed=[]
    for title,ranges in spans().items():
        stats={p:summary(all_marks[p],formal,ranges,all_marks[Q]) for p in PLANS}
        base,old,keep=stats[Q]
        ref,refdue,rkeep=stats[R]
        for p,(v,due,kept) in stats.items():
            tag=dict(平台=venue,分期=title,方案=p)
            diff=lambda a,b,k:round(a[k]-b[k],6)
            data.append(dict(**tag,**v,**extra(p,due),新增=len(kept.keys()-keep.keys()),丢失=len(keep.keys()-kept.keys()),
                比R新增=len(kept.keys()-rkeep.keys()),比R丢失=len(rkeep.keys()-kept.keys()),
                对Q顺向差pp=diff(v,base,'顺向率'),对R顺向差pp=diff(v,ref,'顺向率'),对Q提前差分=diff(v,base,'全体平均早分钟'),
                对R提前差分=diff(v,ref,'全体平均早分钟'),双币或放宽触发=sum(x.alert.action in ('双币回撤','本币四分之一') for x in due)))
            if p!=Q:matched.append(dict(**tag,对照=Q,**compare(old,due,ranges)))
            if p not in (Q,R):
                matched.append(dict(**tag,对照=R,**compare(refdue,due,ranges)))
                speed.append(dict(**tag,**early_compare(due,refdue,ranges)))
            groups=defaultdict(list)
            for e in due:
                c=all_marks[Q][make_key(e.cue)].cue
                for label,k in [('原有向格',c.family+'·'+side_reg(c)),('原行情与点型',c.state+'·'+c.point),
                              ('点型',c.point),('点类',c.family),('原行情',c.state),('原分支',c.branch),('币',c.coin),('动作',e.alert.action)]:
                    groups[label,k].append(e)
            for (label,k),x in groups.items():
                cells.append(dict(**tag,维度=label,分组=k,**features(x,all_marks[Q]),**extra(p,x)))
    for name,records in [('方案',data),('配对',matched),('提前',speed),('分组',cells),('截断',checks)]:
        table(target/(name+'.csv'),records)
    dump(target/'指纹.json',dict(版本=J,平台=venue,全量Q与R核对=checked,正式数=len(formal),分钟起点=first,
        截止=END,重抽种子=20261227,另一币档位=CAPS,分钟=meta['输入'],对照=digest(ledger),
        程序={p:digest(Path(__file__).with_name(p)) for p in ['双币抢先.py','继续等待.py','分钟择时.py','分钟估计.py',
            '分型接续.py','分型协同.py','分型样本.py']},输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    print('完成',venue,len(data),len(cells),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('venue',choices=['OKX','Binance'])
    for name in ('prior','cache','job','target'):
        cli.add_argument(name,type=lambda s:Path(s).resolve())
    run(**vars(cli.parse_args()))
