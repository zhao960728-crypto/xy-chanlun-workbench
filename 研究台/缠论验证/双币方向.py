"""C4。两币同步截断，按已收 OHLCV 的区间位置、量和强弱估计普通时钟，再在实际首报取读数。"""
from __future__ import annotations
import argparse
from pathlib import Path
from collections import deque
import numpy as np
from 量价连续 import (WARM,DECAY,RAW,base,minute_files,original,load_ticks,frame,verify_bars,COINS,VENUES,
    M,W,DAY,LAG,ms,stamp,digest,dump,zipped,table,write_gzip,dense,div,quarters)
MODES=('D2','只加位置','只加双币','C4')
READS=('币','记录','时刻','阶段','点型','点类','方向','分支','编号','跟随','版本','极值时','极值价')


def run_mean(v,e,k):
    sub=np.cumsum(np.r_[0.,v],dtype=float)
    return (sub[e+1]-sub[e+1-k])/k


def inflow(bars,end,lengths):
    v=bars[:,5];hi=bars[:,2];lo=bars[:,3];c=bars[:,4]
    pos=div(2*c-hi-lo,hi-lo)
    sv=np.cumsum(np.r_[0.,v],dtype=float)
    net=np.cumsum(np.r_[0.,pos*v],dtype=float)
    for k in lengths:
        yield div(net[end+1]-net[end+1-k],sv[end+1]-sv[end+1-k])


def ratio(a,b):return np.where(b>0,np.tanh(np.log(np.clip(div(a,b),.01,100))),0.)


def features(five,minute,other,om,x,norm):
    assert len(five)==len(other) and len(om)==len(minute)==len(five)*5
    assert np.array_equal(minute[:,0],om[:,0]) and np.array_equal(five[:,0],other[:,0])
    n=len(five);i=np.arange(WARM,n);j=i*5+4
    c=five[:,4];v=five[:,5];cp=c[i]
    vol=ratio(v[i],run_mean(v,i-1,20))
    g=list(inflow(five,i,(3,12,48)))
    g.extend(inflow(minute,j,(1,5,15)))
    for k in (6,24,72):
        # 第 i 根收盘之前的 k 根区间，窗口右界恰为 i-1，不纳入当柱极值。
        h=np.lib.stride_tricks.sliding_window_view(five[:,2],k)[WARM-k:n-k].max(1)
        l=np.lib.stride_tricks.sliding_window_view(five[:,3],k)[WARM-k:n-k].min(1)
        rel=np.clip(div(2*cp-h-l,h-l),-1,1)
        out=np.tanh(div(cp-np.clip(cp,l,h),norm))
        efficiency=div(cp-c[i-k],k*run_mean(np.abs(np.diff(c,prepend=c[0])),i,k))
        g.extend((rel,out,out*vol,rel*vol,rel*np.abs(efficiency),g[0]*np.abs(rel)))
    # 与本币使用相同的五分钟方向归一化。另一币只取同刻已收的末价、成交量和整周期。
    z=other[:,4];q=other[:,5];prev=np.r_[z[0],z[:-1]]
    atr=run_mean(np.maximum(prev,other[:,2])-np.minimum(prev,other[:,3]),i,24)
    sc=np.maximum(run_mean(np.abs(z-prev),i,48),np.maximum(atr,z[i]*1e-7)*.15)
    dv=(vol-ratio(q[i],run_mean(q,i-1,20)))/2
    xt=[]
    for col,k in [(11,1),(13,4),(0,5),(1,15),(2,30),(3,60),(5,240)]:
        if k<5:
            lead=om[j-k,4]
        else:lead=z[i-k//5]
        mo=np.tanh((z[i]-lead)/(sc*np.sqrt(k/5)))
        own=x[:,col]
        rel=(own-mo)/2
        xt.extend((mo,rel,rel*dv,rel*(1-np.abs(mo))))
    for k in (3,12,48):
        end=(i+1)//k*k-1
        assert np.all(end<=i) and np.all(end>=k*4)
        diff=[z[end-k*t]-z[end-k*(t+1)] for t in range(4)]
        other_pressure=div(sum(diff),np.sqrt(4*sum(v*v for v in diff)))
        xt.extend((other_pressure,other_pressure*np.abs(x[:,26])))
    plus=np.column_stack(g+xt)
    assert np.max(np.abs(plus))<1.000001 and np.isfinite(plus).all()
    return plus,len(g)


def predict(five,minute,other,om,events):
    t,x,p,norm=dense(five,minute)
    add,q=features(five,minute,other,om,x,norm)
    y=np.full(len(t),np.nan)
    y[:-6]=np.sign(five[WARM+6:,4]-five[WARM+1:-5,1])
    a=x.shape[1];d=a+add.shape[1]
    ids=[np.arange(a),np.arange(a+q),np.r_[0:a,a+q:d],np.arange(d)]
    gram=np.zeros((d,d));cross=np.zeros(d)
    def design(i,j):return np.hstack((x[i:j],add[i:j]))
    def block(i,j):
        z=design(i,j)
        assert np.isfinite(y[i:j]).all()
        return z.T@z,z.T@y[i:j]
    times=np.array([int(r['时刻']) for r in events])
    positions=np.searchsorted(t,times)
    assert np.array_equal(t[positions[times>=t[0]]],times[times>=t[0]])
    side=np.array([int(r['方向']) for r in events])
    seq=deque();previous=None
    output=[{k:r[k] for k in READS}|dict(季度=None,截止=None,样本=None,**{m:None for m in MODES}) for r in events]
    flags=[]
    for start,end,_ in quarters(int(t[-1])):
        lo=ms(str(int(stamp(start)[:4])-2)+stamp(start)[4:10])
        begin=int(np.searchsorted(t,lo));stop=int(np.searchsorted(t,start-DAY-LAG))
        if stop<=begin:continue
        assert t[stop-1]+DAY+LAG<start
        if previous==None:previous=begin
        if previous<stop:
            g,c=block(previous,stop)
            gram+=g;cross+=c;seq.append((previous,stop,g,c))
        while seq and seq[0][1]<=begin:
            _,_,g,c=seq.popleft()
            gram-=g;cross-=c
        if seq[0][0]<begin:
            _,b,g,c=seq.popleft()
            gram-=g;cross-=c
            g,c=block(begin,b)
            gram+=g;cross+=c;seq.appendleft((begin,b,g,c))
        previous=stop
        assert seq[0][0]==begin and seq[-1][1]==stop
        hold=np.flatnonzero((times>=start)&(times<end)&(times>=t[0]))
        n=stop-begin
        if n<60*288 or not len(hold):continue
        assert min(positions[hold])>stop
        z=np.hstack((x[positions[hold]],add[positions[hold]]))
        for i in hold:output[i].update(季度=start,截止=int(t[stop-1]),样本=n)
        for label,cols in zip(MODES,ids):
            beta=np.linalg.solve(gram[np.ix_(cols,cols)]+DECAY*n*np.eye(len(cols)),cross[cols])
            scores=np.round((z[:,cols]@beta)*side[hold],10)
            for row,value in zip(hold,scores):output[row][label]=float(value)
            flags.append(dict(模型=label,季度=start,开始=int(t[begin]),截止=int(t[stop-1]),训练量=n,列数=len(cols),读数=len(scores)))
    return output,flags


def compare(pred,old,ref='D2'):
    assert len(pred)==len(old)>0
    worst=0
    for r,u in zip(pred,old):
        assert (r['币'],r['记录'],r['时刻'])==(u['币'],u['记录'],u['时刻'])
        if ref=='D2':
            assert (r['D2']==None)==(u['全量价方向']=='')
            if r['D2'] is not None:
                assert r['截止']==int(u['全量价训练止'])
                worst=max(worst,abs(r['D2']-float(u['全量价方向'])))
        else:
            for k in r:
                if k in MODES and r[k]!=None:worst=max(worst,abs(r[k]-u[k]))
                else:assert r[k]==u[k]
    assert worst<=1.2e-9,worst
    return worst


def run(job,out,raw=RAW):
    out.mkdir(parents=True,exist_ok=False)
    registry={};counts=0;proof=[];clocks=[];stats=[]
    for venue in VENUES:
        allm={}
        spec=original(venue)
        for coin in COINS:
            files,first=minute_files(venue,coin,raw)
            assert {p.name:digest(p) for p in files}==spec['分钟'][coin]
            allm[coin]=load_ticks(files,first)
        for shift in range(5):
            fives={};minutes={}
            for coin in COINS:
                path=base(job/'reflow',venue)/str(shift)/(coin+'_bars.csv')
                assert digest(path)==spec['输入'][f'{shift}/{path.name}']
                fives[coin]=frame(path)
                minutes[coin]=allm[coin][shift:shift+5*len(fives[coin])]
                verify_bars(minutes[coin],fives[coin])
            for coin in COINS:
                other=next(k for k in COINS if k!=coin)
                five,tick,pair,ptick=fives[coin],minutes[coin],fives[other],minutes[other]
                name=f'{venue}-{shift}-{coin}'
                rows=list(zipped(job/'samples'/(name+'-特征.csv.gz')))
                pred,fits=predict(five,tick,pair,ptick,rows)
                counts+=len(rows)
                fields=dict(平台=venue,偏移=shift,币=coin)
                stats.extend([fields|r for r in fits])
                again=list(zipped(job/'dense'/(name+'.csv.gz')))
                gap=compare(pred,again)
                proof.append(dict(**fields,原记录=len(rows),原D2最大差=gap))
                if shift in (0,4):
                    for cut in (ms('2024-05-16'),ms('2026-09-01')):
                        end=(cut-int(five[0,0]))//W
                        stop=int(five[end-1,0])+W
                        prefix=[r for r in rows if int(r['时刻'])<=stop]
                        only,_=predict(five[:end],tick[:5*end],pair[:end],ptick[:5*end],prefix)
                        old=[r for r in pred if int(r['时刻'])<=stop]
                        gap=compare(only,old,'prefix')
                        clocks.append(dict(**fields,截断=stop,条数=len(only),最大差=gap))
                dest=out/(name+'.csv.gz')
                write_gzip(dest,pred);registry[dest.name]=digest(dest)
                print(name,len(pred),len(fits),flush=True)
        del allm,five,tick,pair,ptick,fives,minutes
    table(out/'双币截断.csv',clocks);table(out/'双币训练.csv',stats);table(out/'双币对照.csv',proof)
    assert counts==226607 and len(clocks)==16
    dump(out/'双币读数.json',dict(方案='C4',事件=counts,截断=len(clocks),程序=digest(Path(__file__)),文件=registry))
    print('C4_FORECAST_PASS',counts,len(clocks),len(stats),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('job',type=Path)
    cli.add_argument('--out',type=Path)
    cli.add_argument('--raw',type=Path,default=RAW)
    args=cli.parse_args()
    run(args.job,args.out or args.job/'pairscore',args.raw)
