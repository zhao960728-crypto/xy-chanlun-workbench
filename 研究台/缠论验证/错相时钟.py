"""W1。以分钟聚合的五种收盘起点同时重放五个提示时钟。冻结发报后才接未来处置。"""
from __future__ import annotations
import argparse,json,csv,gzip,hashlib
from pathlib import Path
from collections import defaultdict,Counter
import numpy as np
from 分型样本 import (M,W,LAG,END,COINS,FORMAL,BOTH,read_csv,cue,frame,spans,stamp,
                   digest,dump,table,QUICK,ratio,week)
from 分型接续 import write_gzip
from 分钟估计 import files,load_ticks,CUTOFF
from 分钟择时 import clocks
from 继续等待 import State,price,outcomes
from 右翼分钟 import replay
from 分层对照 import Seen,summarize,keys,check,CELLS
from 五种提示 import VENUES,FIVE,Q,D,R,F,C

MD=Path(__file__).parent


def start_known(folder,coin,five,raw):
    # 只取固定时钟。将 G2 的分数全部置为不可用，不输出该估计方案。
    final=int(raw[-1,0])+M
    original,observed=clocks(folder,five,raw,np.broadcast_to(np.nan,(len(raw),4)),coin,final)
    selected={p:{} for p in FIVE}
    for p in (Q,D,R,F):
        for k,m in original[p].items():
            c=observed[m.seq]
            lag=(m.when-original[Q][k].when)//M
            assert lag>=0 and c.at<=m.when<c.at+W
            selected[p][k]=State(lag,c,m.when,m.action,None)
    return selected


def verify_bars(raw,five):
    assert len(raw)==len(five)*5 and int(raw[-1,0])+M==int(five[-1,0])+W
    a=raw.reshape(-1,5,6)
    for n,column in enumerate((a[:,0,0],a[:,0,1],a[:,:,2].max(axis=1),a[:,:,3].min(axis=1),a[:,4,4])):
        assert np.array_equal(five[:,n],column)
    assert np.allclose(five[:,5],a[:,:,5].sum(axis=1),rtol=1e-12,atol=1e-7)


def events(venue,coin,offset,folder,five,raw,cuts):
    final=int(raw[-1,0])+M
    five_clock=start_known(folder,coin,five,raw)
    boundaries=replay(folder,coin,five,raw,final)
    for p in (Q,F):
        assert set(five_clock[p])==set(boundaries[p])
        for k,a in boundaries[p].items():
            b=five_clock[p][k]
            assert a.origin==b.origin and a.when==b.when and a.action==b.action
    five_clock[C]=boundaries[C]
    del boundaries
    # 首次在 2024 年后的越界。主钟只送该刻已完成的整五分钟，另一路把分钟裁到实际发报。
    hit=next(x for x in five_clock[C].values() if x.x and x.when>CUTOFF)
    i=(hit.origin.at-int(raw[0,0]))//M
    j=(hit.when-int(raw[0,0]))//M
    assert i%5==0 and 0<j-i<5
    n=0
    part=start_known(folder,coin,five[:i//5],raw[:i])
    for p in (Q,D,R,F):
        assert {k:e for k,e in five_clock[p].items() if e.when<=hit.origin.at}==part[p]
        n+=len(part[p])
    del part
    cuts.append(dict(平台=venue,币=coin,偏移分钟=offset,类型='最后完整主钟',截至=stamp(hit.origin.at),时钟=4,记录=n))
    n=0
    part=replay(folder,coin,five[:j//5],raw[:j],hit.when)
    for p in (Q,F,C):
        assert {k:e for k,e in five_clock[p].items() if e.when<=hit.when}==part[p]
        n+=len(part[p])
    cuts.append(dict(平台=venue,币=coin,偏移分钟=offset,类型='实际越界分钟',截至=stamp(hit.when),时钟=3,记录=n))
    return five_clock


def iter_alerts(venue,offset,selected):
    for k,q in selected[Q].items():
        for p in FIVE:
            z=selected[p].get(k);c=z.origin if z else None
            yield dict(平台=venue,偏移分钟=offset,币=k[0],编号=k[1],跟随=k[2],
                方案=p,首报分支=q.origin.branch,原行情=q.origin.state,原毫秒=q.when,
                点型=q.origin.point,发报毫秒=z.when if z else None,主收盘毫秒=c.at if z else None,
                版本=c.version if z else None,极值毫秒=c.extreme if z else None,极值价=c.price if z else None,
                动作=z.action if z else '未发')


def mark(coin,folder,selected,five,raw,strict,book,late):
    stop=int(raw[-1,0])+M
    answer=outcomes(folder,coin,stop)
    for r in read_csv(folder/(coin+'_formal.csv')):
        a=cue(coin,five,r,FORMAL)
        assert a.key_at not in strict and a.at<=stop
        strict[a.key_at]=a
    for p in FIVE:
        assert selected[p].keys()<=selected[Q].keys()
        for k,z in selected[p].items():
            key=k[1:]
            q=selected[Q][k]
            x=price(z,raw,answer,q.when)
            m=x.mark
            assert m.cue.point==q.origin.point and key not in book[p] and x.delay>=0
            if m.hit:assert m.link in strict and 0<m.lead<=240
            b=book[p][key]=Seen(key,m.cue.identity+(m.cue.version,),m.at,q.when,m.cue.point,q.origin.state,
                               m.bp,m.entry,m.finish,m.link if m.hit else None,m.lead if m.hit else None)
            if b.at+32*M<=stop:late[p,key]=int(x.fixed),int(x.rolling)
            yield dict(编号=k[1],跟随=k[2],方案=p,发报毫秒=b.at,处置=m.outcome,处置毫秒=m.resolution,
                次开=m.entry,终点=m.finish,方向bp=m.bp,迟两分同止=late.get((p,key),(None,None))[0],
                迟两分等长=late.get((p,key),(None,None))[1])


def all_groups(venue,offset,strict,book,late,weekly):
    for period,ranges in spans().items():
        groups=defaultdict(Counter)
        for p in FIVE:
            for v in book[p].values():
                if any(lo<=v.at<=hi-LAG for lo,hi in ranges):
                    fixed,rolling=late[p,v.id]
                    for u,w in keys(v.point,v.state):
                        count=groups[p,u,w]
                        count['n']+=1;count['fixed']+=fixed;count['rolling']+=rolling
                    weekrow=weekly[venue,offset,period,p,week(v.at)]
                    weekrow[0]+=1;weekrow[1]+=v.bp>0;weekrow[2]+=v.link is not None
                    weekrow[3]+=fixed;weekrow[4]+=rolling
        for r in summarize(book,strict,period,ranges):
            g=groups[r['方案'],r['点型'],r['行情']]
            n=g['n']
            assert n==r['满期']
            yield dict(平台=venue,偏移分钟=offset,**r,晚两分同截止顺向=g['fixed'],晚两分等长顺向=g['rolling'],
              晚两分同截止率=ratio(g['fixed'],n),晚两分等长率=ratio(g['rolling'],n))


def verify(venue,job,result,inputs):
    native=job/'compare5/分格明细.csv'
    ref0=job/('x1/复核/五种起点.csv' if venue=='OKX' else 'detail-c/分桶重算.csv')
    for name in (native,ref0):inputs[name.name]=digest(name)
    original={(r['分期'],r['方案'],r['点型'],r['行情']):r for r in read_csv(native) if r['平台']==venue}
    q={(r['分期'],int(r['偏移分钟']),r['分组'],r['行情']):r for r in read_csv(ref0)
       if r['平台'].startswith(venue) and r['分期'] in spans() and r['阶段']==QUICK}
    n=0
    for r in result:
        key=r['分期'],r['方案'],r['点型'],r['行情']
        if r['偏移分钟']==0:
            e=original.pop(key)
            check(r,e,{k:k for k in e if k not in ('平台','分期','方案','点型','行情')})
        if r['方案']==Q:
            e=q.get((key[0],r['偏移分钟'],*key[2:]))
            if e:
                check(r,e,dict(满期='满期',顺向='顺向',命中='命中',提前覆盖='已提前',正式点='正式点',均值bp='均值bp'))
                n+=1
    assert not original and n>=5*len(spans())*9
    return n


def run(venue,cache,job,target):
    src=job/('x1/phase' if venue=='OKX' else 'phase')/venue
    fit=json.loads((job/('g2'+venue[0]+'-a')/'拟合.json').read_bytes())
    inputs={};ticks={};result=[];cuts=[]
    for coin in COINS:
        paths=files(cache,venue,coin)
        assert {f.name:digest(f) for f in paths}==fit['输入'][coin]
        ticks[coin]=load_ticks(paths,fit['起点'])
    target.mkdir(parents=True,exist_ok=False)
    weekly=defaultdict(lambda:[0]*5)
    for shift in range(5):
        folder=src/str(shift)
        strict={};book={p:{} for p in FIVE};late={}
        for coin in COINS:
            for suffix in ('_bars.csv','.csv','_formal.csv','_outcomes.csv'):
                f=folder/(coin+suffix)
                inputs[str(shift)+'/'+f.name]=digest(f)
            five=frame(folder/(coin+'_bars.csv'))
            raw=ticks[coin][shift:shift+5*len(five)]
            assert five[0,0]==fit['起点']+shift*M and five[-1,0]+W==END-(5-shift)%5*M
            verify_bars(raw,five)
            selected=events(venue,coin,shift,folder,five,raw,cuts)
            prefix=f'{shift}-{coin}'
            write_gzip(target/(prefix+'-发报.csv.gz'),list(iter_alerts(venue,shift,selected)))
            write_gzip(target/(prefix+'-计价.csv.gz'),list(mark(coin,folder,selected,five,raw,strict,book,late)))
            print(venue,shift,coin,'底稿',len(five),'提示',sum(map(len,selected.values())),flush=True)
            del selected,five,raw
        one=list(all_groups(venue,shift,strict,book,late,weekly))
        assert len(one)==len(spans())*len(FIVE)*len(CELLS)
        result.extend(one)
        table(target/(str(shift)+'-分格.csv'),one)
        del strict,book,late
    n=verify(venue,job,result,inputs)
    table(target/'主表.csv',[r for r in result if r['点型']==r['行情']==BOTH])
    table(target/'时间截断.csv',cuts)
    table(target/'同周.csv',[dict(平台=v,偏移分钟=s,分期=t,方案=p,周=w,满期=a,顺向=b,命中=h,迟两分同止=l,迟两分等长=r)
             for (v,s,t,p,w),(a,b,h,l,r) in sorted(weekly.items())])
    dump(target/'时钟检查.json',dict(版本='W1',平台=venue,输入=inputs,分钟=fit['输入'],原相位=len(result)//5,分桶核对=n,截断=len(cuts),
        程序={s:digest(MD/(s+'.py')) for s in ('错相时钟','分型样本','分层对照','五种提示','分钟择时','右翼分钟','继续等待')},
        输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    print('W1_PASS',venue,len(result),n,len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('venue',choices=VENUES)
    for name in ('cache','job','target'):cli.add_argument(name,type=Path)
    run(**vars(cli.parse_args()))
