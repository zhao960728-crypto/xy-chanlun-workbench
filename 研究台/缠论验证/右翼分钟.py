"""U1。由已收标准尾柱和下一组已收分钟探测反向分型右翼，严格点保持原时钟。"""
from __future__ import annotations
import argparse,csv,gzip,json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import numpy as np
from 分型样本 import (M,W,END,LAG,COINS,TURN,EXT,FORMAL,cue,frame,read_csv,settle,
                    spans,stamp,table,digest,dump,ratio,avg,week)
from 分型接续 import Q,F,Route,side_reg,write_gzip,CAPS
from 分型协同 import make_key
from 分钟估计 import files,load_ticks,CUTOFF
from 分钟择时 import summary,features,compare
from 继续等待 import State,price,outcomes

U='U1'
C='收盘越界'
D='分档越界'
A='先行'
ALL=(Q,F,U,C,D,A)
SCALE=1_000_000


def integer(z):
    a=np.rint(z*SCALE).astype(np.int64)
    if not np.array_equal(a/SCALE,z):raise ValueError('价格不是百万分之一的整数倍')
    return a


def included(h,l,u,d):
    return (h>=u and l<=d) or (h<=u and l>=d)


def tails(quotes):
    """逐根对应 StrokeDirection.Observe，包含时只更新此刻的尾柱，无回填。"""
    up=down=prev=None
    high=low=None
    for i,(h,l) in enumerate(quotes):
        if high is None:
            if not i:
                up=down=prev=h,l
                yield None
                continue
            if included(*prev,h,l):
                up=max(up[0],h),max(up[1],l)
                down=min(down[0],h),min(down[1],l)
                prev=h,l
                yield None
                continue
            rising=h>prev[0] and l>prev[1]
            high,low=up if rising else down
        if included(high,low,h,l):
            choose=max if rising else min
            high,low=choose(high,h),choose(low,l)
        else:
            rising=h>high and l>low
            high,low=h,l
        yield int(high),int(low),bool(rising)


def probes(c,row,tail,minutes,before):
    """每个已收分钟至多观察一次。只返回第一次满足条件的分钟与当时的边界。"""
    if row['selected']!='1':return
    margin=Decimal(row['clearance'])
    atr=Decimal(row['atr'])
    s=c.side
    assert int(row['span'])>=4 and row['extending']=='1' and row['eligible']=='1'
    assert tail and (tail[2]==(s==1))
    if margin<=0 or before and margin*4<atr:return
    h,l=tail[:2]
    peak,edge=(h,l) if s==1 else (-l,-h)
    extreme=Decimal(row['price'])*s*SCALE
    assert int(extreme)==extreme
    seen=False
    for j,m in enumerate(minutes,1):
        # 只读刚刚收完的 1 至 4 分钟，下一主收盘由上层处理。
        assert int(m[0])+M==c.at+j*M and j<=4
        high,low,last=(int(x) for x in integer(m[2:5]))
        a,b,cl=(high,low,last) if s==1 else (-low,-high,-last)
        if b<=extreme or a>=peak:return
        seen=seen or b<edge
        if not seen:continue
        if before and 4*(cl-extreme)<5*atr*SCALE:continue
        proof=(h,l,high,low,last)
        yield j,cl<edge,proof
        if before or cl<edge:return


def replay(src,coin,five,ticks,through):
    first=int(ticks[0,0])
    assert through==first+len(ticks)*M and len(five)==len(ticks)//5
    endings=tails(integer(five[:,2:4]))
    current=-1
    routes={};events={p:{} for p in ALL};tail=None
    for seq,r in enumerate(read_csv(src/(coin+'.csv'))):
        t=int(r['at'])
        if t>through:break
        i=int(r['index'])
        assert seq==int(r['seq']) and current<=i and first+(i+1)*W==t and int(r['seen'])<=t
        while current<i:
            tail=next(endings)
            current+=1
        k=coin,r['id'],int(r['follow'])
        opening=r['firstQuick']=='1'
        if not opening and k not in routes:
            assert r['quick']=='0'
            if k not in events[A] and r['selected']=='1':
                x=cue(coin,five,r,'精选先行')
                for j,_,proof in probes(x,r,tail,ticks[(i+1)*5:(i+1)*5+4],True):
                    events[A][k]=State(j,x,t+j*M,'快验前越界',proof)
                    break
            continue
        if opening:
            assert k not in routes and r['quick']=='1'
            c=cue(coin,five,r,EXT if r['selected']=='1' else TURN)
            path=routes[k]=Route.launch(c,r)
            q=State(0,c,t,path.fired[Q][1],None)
            events[Q][k]=q
            events[A].setdefault(k,q)
            if path.limit==0:events[D][k]=q
        else:
            if k in events[F]:continue
            path=routes[k]
            path.see(r)
            if not path.active and r['quick']!='1':continue
            c=cue(coin,five,r,path.base.branch)
        wait=(t-path.base.at)//M
        if F in path.fired:
            n,action=path.fired[F]
            assert n==seq
            for p in (F,U,C,D):events[p].setdefault(k,State(wait,c,t,action,None))
        elif k not in events[C]:
            assert path.active and r['opposite']=='0'
            for j,close,proof in probes(c,r,tail,ticks[(i+1)*5:(i+1)*5+4],False):
                e=State(wait+j,c,t+j*M,'分钟越界',proof)
                events[U].setdefault(k,e)
                if close:events[C].setdefault(k,State(wait+j,c,t+j*M,'分钟收破',proof))
                if path.limit==1:events[D].setdefault(k,e)
                elif close and path.limit==2:events[D].setdefault(k,events[C][k])
    for p in (F,U,C,D):
        assert events[F].keys()<=events[p].keys()<=events[Q].keys()
        assert all(events[p][k].when<=v.when for k,v in events[F].items())
    assert events[C].keys()<=events[U].keys()
    assert all(events[U][k].when<=v.when for k,v in events[C].items())
    assert all(events[A][k].when<=v.when for k,v in events[Q].items())
    for v in events.values():
        assert all(make_key(x.origin)==k and x.origin.seen<=x.origin.at<=x.when<x.origin.at+W and x.when<=through for k,x in v.items())
    return events


def first_rows(v,book):
    for p,events in book.items():
        for key,s in events.items():
            c=s.origin
            h,l,high,low,last=s.x or (None,)*5
            yield dict(平台=v,币=c.coin,编号=c.sig,跟随=c.follow,方案=p,点型=c.point,行情=c.state,有向=side_reg(c),
                       主收盘毫秒=c.at,发报毫秒=s.when,版本=c.version,极值毫秒=c.extreme,极值价=c.price,
                       动作=s.action,标准高=h,标准低=l,分钟高=high,分钟低=low,分钟收=last)


def matched(ledger,entries):
    n=0
    with gzip.open(ledger,'rt',encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            p=r['方案']
            if p not in (Q,F):continue
            n+=1
            k=r['币'],r['编号'],int(r['跟随'])
            if k not in entries[p]:
                assert r['动作']=='未发' and not r['发报毫秒']
                continue
            e=entries[p][k].mark
            assert e.alert.action==r['动作'] and e.at==int(r['发报毫秒'])
            assert e.cue.version==int(r['版本']) and e.cue.extreme==int(r['极值毫秒']) and e.cue.price==float(r['极值价'])
            assert e.outcome==r['处置'] and e.resolution==(int(r['处置毫秒']) if r['处置毫秒'] else None)
            assert all((float(r[k]) if r[k] else None)==x for k,x in [('次开',e.entry),('终点',e.finish),('方向bp',e.bp)])
    assert n==2*len(entries[Q])
    return n


def check_turns(src,coin,events):
    """仅在首报已落盘后核实下一主钟结果，不能用此标记挑选先行样本。"""
    check={}
    for p,group in events.items():
        for k,x in group.items():
            if x.x and k[0]==coin:
                check.setdefault((k,x.origin.at+W),x.origin)
    rows={k:'无同号候选' for k in check}
    for r in read_csv(src/(coin+'.csv')):
        k=(coin,r['id'],int(r['follow'])),int(r['at'])
        if k not in check:continue
        c=check[k]
        same=(c.extreme==int(r['extreme']) and c.price==float(r['price']) and c.version==int(r['version']))
        rows[k]=('版本已变' if not same else '资格中断' if r['eligible']=='0' else
                 '同版分型' if r['opposite']=='1' else '未成形')
    return rows


def timing(early,late):
    ref={make_key(o.cue):o for o in late}
    matched=[(x,ref[make_key(x.cue)]) for x in early if make_key(x.cue) in ref]
    faster=[(x,y) for x,y in matched if x.at<y.at]
    changed=[(x,y) for x,y in faster if x.cue.identity!=y.cue.identity or x.cue.version!=y.cue.version]
    pairs=[(x,y) for x,y in faster if x.cue.identity==y.cue.identity and x.cue.version==y.cue.version and y.at<x.at+30*M]
    assert all(x.at<=y.at for x,y in matched)
    return dict(同号=len(matched),仅本方案=len(early)-len(matched),仅对照=len(late)-len(matched),
        抢先=len(faster),抢先但换版=len(changed),同版可比=len(pairs),同版均早分=avg([(b.at-a.at)//M for a,b in pairs]),
        同版下一主钟=sum(b.at==a.cue.at+W for a,b in pairs),抢先顺向=sum(a.bp>0 for a,b in pairs),
        对照等长顺向=sum(b.bp>0 for a,b in pairs),对照同止顺向=sum((a.finish-b.entry)*a.cue.side>0 for a,b in pairs))

def run(venue,prior,cache,job,target):
    target.mkdir(parents=True,exist_ok=False)
    src=job/'x1/phase/OKX/0' if venue=='OKX' else job/'stream/Binance'
    prices=src if venue=='OKX' else prior/'long-Binance'
    code='g2O' if venue=='OKX' else 'g2B'
    meta=json.loads((job/(code+'-a')/'拟合.json').read_bytes())
    assert meta['平台']==venue and meta['截止']==END
    first=meta['起点']
    ledger=job/(code+'-final')/'逐次.csv.gz'
    checks=[];truth={};ticks={};five={};book={p:{} for p in ALL}
    for coin in COINS:
        paths=files(cache,venue,coin)
        assert meta['输入'][coin]=={p.name:digest(p) for p in paths}
        a=ticks[coin]=load_ticks(paths,first)
        b=five[coin]=frame(prices/(coin+'_bars.csv'))
        bars=a.reshape(-1,5,6)
        assert np.array_equal(b[:,2],bars[:,:,2].max(axis=1)) and np.array_equal(b[:,3],bars[:,:,3].min(axis=1))
        assert np.array_equal(b[:,1],bars[:,0,1]) and np.array_equal(b[:,4],bars[:,4,4])
        complete=replay(src,coin,b,a,END)
        cuts=[CUTOFF]+[next(x.when for x in complete[p].values() if x.x and x.when>CUTOFF) for p in (U,A)]
        for cut in cuts:
            n=(cut-first)//M
            clipped=replay(src,coin,b[:n//5],a[:n],cut)
            for p in ALL:assert {k:x for k,x in complete[p].items() if x.when<=cut}==clipped[p]
            checks.append(dict(币=coin,截至=stamp(cut),核对=sum(map(len,clipped.values())),差异=0))
        print(venue,coin,'已截断',len(cuts),{p:len(g) for p,g in complete.items()},flush=True)
        for p,g in complete.items():book[p].update(g)
    write_gzip(target/'首报.csv.gz',list(first_rows(venue,book)))
    scores={p:{} for p in ALL}
    formal=[];settled=[]
    for coin in COINS:
        truth.update(check_turns(src,coin,book))
        answer=outcomes(src,coin,END)
        b=five[coin]
        real=[settle(cue(coin,b,r,FORMAL),b) for r in read_csv(src/(coin+'_formal.csv'))]
        seen={r.cue.key_at for r in real}
        assert len(seen)==len(real)
        formal+=real
        for p,seq in book.items():
            for k,e in seq.items():
                if k[0]!=coin:continue
                x=scores[p][k]=price(e,ticks[coin],answer,book[Q].get(k,e).when)
                m=x.mark
                if m.hit:assert m.link in seen and m.lead>0
                if p not in (Q,A):assert x.delay>=0
                if p==A:assert x.delay<=0
                settled.append(dict(平台=venue,币=coin,编号=k[1],跟随=k[2],方案=p,发报毫秒=m.at,
                    次开=m.entry,终点=m.finish,方向bp=m.bp,处置=m.outcome,处置毫秒=m.resolution,提前分钟=m.lead if m.hit else None,
                    下一主钟=truth[k,m.cue.at+W] if e.x and m.cue.at+W<=END else None,
                    原快验毫秒=book[Q][k].when if k in book[Q] else None,纯等毫秒=book[F][k].when if k in book[F] else None,
                    两分同止=int(x.fixed) if m.at+32*M<=END else None,两分等长=int(x.rolling) if m.at+32*M<=END else None))
    del ticks,five,a,b,bars
    n=matched(ledger,scores)
    print(venue,'原快验与纯等',n,'正式',len(formal),flush=True)
    write_gzip(target/'处置.csv.gz',settled)
    del settled
    marks={p:{k:x.mark for k,x in seq.items()} for p,seq in scores.items()}
    # 先行案的信号可能从未出现过 Q。此处仅为 summary 提供发报时间参照，等待另按有共同编号者计算。
    def extra(p,due):
        keys=[make_key(e.cue) for e in due]
        a,b=(sum(getattr(scores[p][k],kind) for k in keys) for kind in ('fixed','rolling'))
        triggers=[truth[k,s.origin.at+W] for k in keys if (s:=book[p][k]).x]
        paired=[(x.at-marks[Q][k].at)//M for k,x in zip(keys,due) if k in marks[Q]]
        return dict(迟两分同止=a,迟两分同止率=ratio(a,len(due)),迟两分等长=b,迟两分等长率=ratio(b,len(due)),
            可配原号=len(paired),对原号等待分=avg(paired),无原号=len(keys)-len(paired),柱内=len(triggers),
            同版分型=triggers.count('同版分型'),分型率=ratio(triggers.count('同版分型'),len(triggers)),
            未成形=triggers.count('未成形'),版本已变=triggers.count('版本已变'),资格中断=triggers.count('资格中断'),无同号=triggers.count('无同号候选'))
    data=[];pairs=[];groups=[];speed=[]
    for title,ranges in spans().items():
        stats={p:summary(marks[p],formal,ranges,marks[p] if p==A else marks[Q]) for p in ALL}
        q,qd,qk=stats[Q]
        f,fd,fk=stats[F]
        for p,(v,due,kept) in stats.items():
            tag=dict(平台=venue,分期=title,方案=p)
            ref=Q if p==A else F
            baseline,basedue,basekept=stats[ref]
            # 先行可能没有快验。不给它虚构零等待或假定后来一定会有同类快验。
            if p==A:
                for col in ('平均等待分','同刻','先于下一主钟','晚于或等一整根'):v[col]=None
            data.append(dict(**tag,**v,**extra(p,due),新增=len(kept.keys()-qk.keys()),丢失=len(qk.keys()-kept.keys()),
                比纯等新增=len(kept.keys()-fk.keys()),比纯等丢失=len(fk.keys()-kept.keys()),
                对Q顺向差pp=round(v['顺向率']-q['顺向率'],6),对纯等顺向差pp=round(v['顺向率']-f['顺向率'],6),
                对Q提前差分=round(v['全体平均早分钟']-q['全体平均早分钟'],6),
                对纯等提前差分=round(v['全体平均早分钟']-f['全体平均早分钟'],6)))
            if p not in (Q,F):
                speed.append(dict(**tag,对照=ref,**timing(due,basedue)))
            for ref in (Q,F):
                if p==ref:continue
                ci=compare(stats[ref][1],due,ranges)
                pairs.append(dict(**tag,对照=ref,同号=ci['同号'],同版=ci['同版'],
                    早报差pp=round(v['顺向率']-stats[ref][0]['顺向率'],6),
                    下限pp=ci['早报下限pp'],上限pp=ci['早报上限pp']))
            grid=defaultdict(list)
            for e in due:
                k=make_key(e.cue)
                c=(e if p==A else marks[Q][k]).cue
                for label,g in [('有向格',c.family+'·'+side_reg(c)),('行情与点型',c.state+'·'+c.point),
                                ('点型',c.point),('点类',c.family),('行情',c.state),('币',c.coin),('动作',e.alert.action)]:
                    grid[label,g].append(e)
            for (label,g),seq in grid.items():
                x=features(seq,marks[p] if p==A else marks[Q])
                groups.append(dict(**tag,维度=label,分组=g,
                    **{k:z for k,z in x.items() if k not in ('平均等待分','同刻','先于下一主钟','晚于或等一整根')},
                    **extra(p,seq)))
    for name,rows in [('方案',data),('提前',speed),('分组',groups),('配对',pairs),('截断',checks)]:table(target/(name+'.csv'),rows)
    dump(target/'指纹.json',dict(版本=U,平台=venue,全量对照=n,正式点=len(formal),分钟起点=first,截止=END,
         分档=CAPS,价格整数倍数=SCALE,重抽种子=20261227,分钟=meta['输入'],对照=digest(ledger),
         程序={p:digest(Path(__file__).with_name(p)) for p in ['右翼分钟.py','继续等待.py','分钟择时.py',
            '分钟估计.py','分型接续.py','分型协同.py','分型样本.py']},
         输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    print(venue,'完成',len(data),len(groups))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('venue',choices=['OKX','Binance'])
    for name in ('prior','cache','job','target'):
        cli.add_argument(name,type=lambda s:Path(s).resolve())
    run(**vars(cli.parse_args()))
