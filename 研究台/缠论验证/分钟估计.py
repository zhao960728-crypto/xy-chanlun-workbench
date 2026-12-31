"""G2 价格层。周界重新估计当刻相对后 1/3/5 分钟的方向增量，仅用本周之前已满 240 分钟的真实分钟。"""
from __future__ import annotations
import argparse,json
from collections import deque
from pathlib import Path
import numpy as np
from 分型样本 import M,END,COINS,stamp,ms,week,table,digest,dump
from 分型底稿 import minutes
from 分钟补取 import inputs
from 连续检验 import DAY,WEEK

ROWS=WEEK//M
PRE=360
WARM=13
PAST=52
HOLD=240
CUTOFF=ms('2024-01-01')


def files(cache,venue,coin):
    prior=inputs(cache,coin) if venue=='OKX' else []
    if prior:
        for p in prior:
            assert json.loads(p.with_suffix('.json').read_bytes())['sha256']==digest(p)
    return prior+minutes(cache,venue,coin)


def load_ticks(seq,first,end=END):
    result=np.empty(((end-first)//M,6))
    j=0
    for path in seq:
        if j==len(result):
            break
        rows=np.loadtxt(path,skiprows=1,usecols=range(6),delimiter=',',ndmin=2,max_rows=len(result)-j)
        assert int(rows[0,0])==first+j*M and np.all(np.diff(rows[:,0])==M)
        result[j:j+len(rows)]=rows
        j+=len(rows)
    assert j==len(result) and result[-1,0]+M==end and np.isfinite(result).all()
    return result


def ratio(a,b):
    return np.divide(a,b,out=np.zeros_like(a),where=b>0)


def features(own,peer):
    """本批次只收已存在的原始分钟。窗口中的第 361 行为第一条打分时刻。"""
    size=len(own)-PRE
    assert size>0 and np.array_equal(own[:,0],peer[:,0])
    t,o,h,l,c,v=own.T
    closed=(t[PRE:]+M).astype(np.int64)
    now=c[PRE:]
    def rolling(x,n):
        return np.lib.stride_tricks.sliding_window_view(x,n)[-size:]
    def delta(x,n):
        return x[PRE:]-x[PRE-n:-n]
    def accum(x,n):
        y=np.r_[0.,np.cumsum(x)]
        return (y[n:]-y[:-n])[-size:]
    def scale(z):
        differences=np.diff(z[:-1])
        u=rolling(differences,60)
        return np.maximum(np.sqrt(np.mean(u*u,axis=1)),z[PRE:]*1e-6)
    sig=scale(c)
    other=peer[:,4]
    pair=scale(other)
    momentum=delta(c,360)
    long=np.sqrt(np.maximum(0,accum(np.diff(c)**2,360)))
    x=[np.ones(size),ratio(momentum,long),np.log1p(1e4*sig/now),
       ratio(sig*np.sqrt(360),long),(now-o[PRE:])/sig,(o[PRE:]-c[PRE-1:-1])/sig]
    moves={}
    for n in (1,2,3,5,15,30):
        a=delta(c,n)/sig/np.sqrt(n)
        b=delta(other,n)/pair/np.sqrt(n)
        moves[n]=a
        x.extend((a,np.abs(a),np.sign(a),b,a-b))
        if n<=5:
            x.extend((a*np.abs(a),(a-b)*np.abs(a-b),a*np.sign(b)))
    for n in (1,3,5,15):
        start=o[PRE+1-n:len(o)+1-n]
        upper=rolling(h,n).max(axis=1)
        lower=rolling(l,n).min(axis=1)
        diff=upper-lower
        unit=sig*np.sqrt(n)
        location=ratio(2*now-lower-upper,diff)
        vol=np.log1p(ratio(accum(v,n)*60,accum(v[:-n],60)*n))
        a=moves[n]
        x.extend((diff/unit,location,(upper-np.maximum(start,now))/unit,
                  (np.minimum(start,now)-lower)/unit,vol,vol*a,vol*location))
    x.extend((moves[1]*moves[5],moves[1]-moves[5]/np.sqrt(5),
              moves[1]*np.abs(moves[15]),np.abs(moves[1])*moves[15]))
    for p in (DAY,60*M,5*M):
        angle=2*np.pi*(closed%p)/p
        x.extend((np.sin(angle),np.cos(angle)))
    x.append(((closed+3*DAY)%WEEK>=5*DAY).astype(float))
    x.append(((closed%DAY)<5*M).astype(float))
    result=np.clip(np.stack(x,axis=1),-4,4)
    assert np.isfinite(result).all()
    return result


def labels(raw,indices):
    assert indices[0]>=PRE and indices[-1]+HOLD<len(raw)
    entry=raw[indices+1,1]
    finish=raw[indices+30,4]
    outputs=[]
    for side in (1,-1):
        y=(side*(finish-entry)>0).astype(float)
        shifts=np.array([1,3,5])
        start=raw[indices[:,None]+1+shifts,1]
        final=raw[indices[:,None]+30+shifts,4]
        outputs.extend((y-np.mean(side*(z-start)>0,axis=1) for z in (final,finish[:,None])))
    return np.stack(outputs,axis=1)


def estimate(own,peer,coin,logs):
    """按真实收盘时钟组织周批，训练矩阵左端按起点截去，右端按标签成熟截去。"""
    dates=own[:,0].astype(np.int64)+M
    answers=np.full((len(own),4),np.nan)
    edges=np.where(np.diff((dates+3*DAY)//WEEK))[0]+1
    cursor=PRE
    hist=deque()
    for lo,hi in zip(np.r_[0,edges],np.r_[edges,len(dates)]):
        monday=week(int(dates[lo]))*WEEK-3*DAY
        assert monday<=dates[lo]<=dates[hi-1]<monday+WEEK
        if lo==0:
            continue
        assert dates[lo]==monday and dates[lo-1]==monday-M
        end=int(lo-HOLD)
        if end<=PRE:
            continue
        assert cursor<end
        # 每周训练的最后四小时下一周才成熟，作为一个独立块保存，确保左端准确过期。
        for a,b in ((cursor,min(end,lo-ROWS)),(max(cursor,lo-ROWS),end)):
            if a>=b:
                continue
            X=features(own[a-PRE:b],peer[a-PRE:b])
            Y=labels(own[:lo],np.arange(a,b))
            hist.append((a,b,X.T@X,X.T@Y))
        cursor=end
        first=max(PRE,int(np.searchsorted(dates[:lo],monday-PAST*WEEK)))
        while hist and hist[0][1]<=first:
            hist.popleft()
        n=end-first
        assert hist[0][0]==first and sum(b-a for a,b,_,_ in hist)==n
        if n<WARM*ROWS:
            continue
        left=sum(item[2] for item in hist)
        right=sum(item[3] for item in hist)
        p=len(left)
        left.flat[::p+1]+=.02*n
        left[0,0]=n
        beta=np.linalg.solve(left,right)
        x=features(own[lo-PRE:hi],peer[lo-PRE:hi])
        answers[lo:hi]=x@beta
        assert dates[end-1]+HOLD*M<monday==dates[end]+HOLD*M
        logs.append(dict(币=coin,周时刻=stamp(monday),起始=stamp(int(dates[first])),训练分钟=n,特征数=p,
                        最晚起点=stamp(int(dates[end-1])),最晚成熟=stamp(int(dates[end-1])+HOLD*M),本周末根=stamp(int(dates[hi-1]))))
        if len(logs)%50==0:
            print(coin,stamp(monday),n,flush=True)
    return answers


def verify_prefix(own,peer,coin,scores,checks):
    dates=own[:,0]+M
    cut=int(np.searchsorted(dates,CUTOFF,side='right'))
    assert dates[cut-1]==CUTOFF
    # 两个物理前缀。拟合函数及特征没有截断点之后的任何价格。
    p=estimate(own[:cut].copy(),peer[:cut].copy(),coin,[])
    assert np.allclose(scores[:cut],p,equal_nan=True,rtol=0,atol=1e-10)
    checks.append(dict(币=coin,类型='截到2024年初',截止=stamp(CUTOFF),分钟=cut,
        最大偏差=float(np.nanmax(np.abs(p-scores[:cut]))),不一致=0))
    for date in ('2024-02-01','2025-08-18','2026-09-01','2026-11-08','2026-12-21'):
        clock=ms(date)+137*M
        first=week(clock)*WEEK-3*DAY
        low=int(np.searchsorted(dates,first))
        high=min(len(own),low+ROWS)
        x=features(own[low-PRE:high],peer[low-PRE:high])
        for n in [1,2,3,(clock-first)//M,len(x)-1]:
            a=features(own[low-PRE:low+n],peer[low-PRE:low+n])
            assert np.array_equal(a,x[:n])
            checks.append(dict(币=coin,类型='特征截断',截止=stamp(int(dates[low+n-1])),分钟=n,最大偏差=0,不一致=0))


def run(venue,cache,dest):
    dest.mkdir(parents=True,exist_ok=False)
    first=ms('2020-01-01' if venue=='OKX' else '2020-09-01')
    sources={coin:files(cache,venue,coin) for coin in COINS}
    markets={coin:load_ticks(source,first) for coin,source in sources.items()}
    clocks=[];checks=[]
    for coin,peer in (COINS,COINS[::-1]):
        scores=estimate(markets[coin],markets[peer],coin,clocks)
        verify_prefix(markets[coin],markets[peer],coin,scores,checks)
        np.save(dest/(coin+'.npy'),scores,allow_pickle=False)
        print(venue,coin,len(scores),np.isfinite(scores[:,0]).sum(),flush=True)
        del scores
    table(dest/'训练时钟.csv',clocks)
    table(dest/'途中截断.csv',checks)
    dump(dest/'拟合.json',dict(版本='G2',平台=venue,起点=first,截止=END,程序=digest(Path(__file__)),
         训练周=[WARM,PAST],成熟分钟=HOLD,惩罚=.02,输入={c:{f.name:digest(f) for f in seq} for c,seq in sources.items()},
         输出={p.name:digest(p) for p in sorted(dest.iterdir())}))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('请启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('venue',choices=['OKX','Binance'])
    p.add_argument('cache',type=Path)
    p.add_argument('dest',type=Path)
    run(**vars(p.parse_args()))
