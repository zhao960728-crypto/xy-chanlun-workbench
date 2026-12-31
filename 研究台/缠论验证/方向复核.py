"""独立核对方向模型、周界、标准 K 线余量和逐根首发。只需 NumPy 和复算底稿。"""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal
import json
import math
from math import isclose
import os
from pathlib import Path
from types import SimpleNamespace
os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np

W=WIDTH=300_000
DAY=86_400_000
WK=7*DAY


def dtime(t):
    return datetime.fromtimestamp(t/1000,timezone.utc).strftime('%Y-%m-%d %H:%M')


def contains(a, b):
    return (a[0] >= b[0] and a[1] <= b[1]) or (a[0] <= b[0] and a[1] >= b[1])


def up(a, b):
    return a[0] > b[0] and a[1] > b[1]


def merge(a, b, rising):
    f = max if rising else min
    high, low = f(a[0], b[0]), f(a[1], b[1])
    return high, low, b[2] if b[0] == high else a[2], b[3] if b[1] == low else a[3]


class Developing:
    def __init__(self):
        self.std = []
        self.last_raw = None
        self.close_time = 0
        self.count = 0
        self.atr_sum = 0.

    def push(self, r):
        t = int(r[0])
        o, h, l, c = map(Decimal,r[1:5])
        if t % WIDTH or self.close_time > t or not (0 < l <= min(o,c) <= max(o,c) <= h):
            raise ValueError(f'行情时钟或 OHLC 无效 {t}')
        if t != self.close_time:
            self.__init__()
        if self.count > 0:
            if self.count > 14:
                self.atr_sum -= self.atr_sum / 14.
            # TechnicalHistory.cs 中 TR 先转 double 再作差，价格极值和包含关系始终十进制。
            h1, l1, c0 = float(h), float(l), float(self.close)
            self.atr_sum += max(h1-l1, abs(h1-c0), abs(l1-c0))
        self.close = c
        self.close_time = t+WIDTH
        self.count += 1
        p = (h,l,t,t)
        if not self.std:
            if self.last_raw is None:
                self.last_raw = self.seed_up = self.seed_down = p
                return
            if contains(self.last_raw,p):
                self.seed_up = merge(self.seed_up, p, True)
                self.seed_down = merge(self.seed_down, p, False)
                self.last_raw = p
                return
            self.rising = up(p,self.last_raw)
            self.std.append(self.seed_up if self.rising else self.seed_down)
        if contains(self.std[-1],p):
            self.std[-1] = merge(self.std[-1],p,self.rising)
        else:
            self.rising = up(p,self.std[-1])
            self.std.append(p)

    def features(self, w):
        if int(w['at']) != self.close_time or Decimal(w['close']) != self.close:
            raise ValueError(f'底稿与行情不齐 {self.close_time}')
        if w['aligned'] == '0':
            if w['eligible'] != '0':
                raise ValueError('未对齐极值却可用')
            raise ValueError('快验必须对齐')
        j = int(w['span'])
        s = int(w['side'])
        p = Decimal(w['price'])
        if s not in (1,-1) or j < 2 or j+2 > len(self.std):
            raise ValueError(f'不可重建的标准柱 {self.close_time}')
        high, low = (0,1) if s > 0 else (1,0)
        a = self.std[-j-2:]
        if a[1][low] != p or a[1][low+2] != int(w['extreme']):
            raise ValueError(f'端点价时不符 {self.close_time}')
        hi = [s*r[high] for r in a]
        lo = [s*r[low] for r in a]
        z = s*p
        barrier = max(hi[:3])
        floor = max(hi[2:-2], default=Decimal('-Infinity'))
        extended = hi[-1] > hi[-2] and hi[-1] > barrier and hi[-1] >= floor and lo[-1] > z
        opp = (j >= 5 and hi[-2] > hi[-1] and hi[-2] > hi[-3] and hi[-2] > barrier and
               hi[-2] >= floor and min(lo[-3:]) > z)
        if int(w['extending']) != extended or int(w['opposite']) != opp:
            raise ValueError(f'延伸或分型不符 {self.close_time}')
        if self.count <= 14 or self.atr_sum <= 0:
            raise ValueError('快验需要有效 ATR')
        unit = self.atr_sum/14.
        move = float((self.close-p)*s)/unit
        if not isclose(move,float(w['move']),rel_tol=1e-10,abs_tol=1e-10):
            raise ValueError(f'ATR 不符 {self.close_time}')
        sel = w['eligible']=='1' and extended and j >= 4
        q = (sel and move >= 2.5) or (w['eligible']=='1' and opp and move >= 1.25)
        if int(w['selected']) != sel or int(w['quick']) != q:
            raise ValueError(f'精选或快验不符 {self.close_time}')
        # 所有差价均为标准柱十进制先相减、再以当前 ATR 规范化。
        return float(min(lo[2:])-z)/unit


def smooth(f,n,first):
    a=np.full_like(f,np.nan,dtype=float)
    t=first+n-1
    a[t]=np.mean(f[first:t+1])
    for k in range(t+1,len(a)):a[k]=a[k-1]+(f[k]-a[k-1])/n
    return a
def ema(f,n):
    a=np.empty_like(f)
    a[0]=f[0]
    for k in range(1,len(a)):a[k]=a[k-1]+(f[k]-a[k-1])*2/(n+1)
    return a
def meanvol(v,n):return np.r_[np.full(n,np.nan),np.convolve(v,np.ones(n)/n,'valid')[:-1]]
def frame(data,m,START,STOP,history=None):
    b=np.loadtxt(data/(m+'_bars.csv'),delimiter=',',skiprows=1)
    if history is not None:
        prior=np.loadtxt(history/(m+'_bars.csv'),delimiter=',',skiprows=1)
        assert prior[-1,0]+W==b[0,0]
        b=np.vstack([prior,b])
    x=ohlcv_frame(b,START,STOP)
    if history is not None:
        return x
    original=np.loadtxt(data/(m+'_context.csv'),skiprows=1,delimiter=',',usecols=np.arange(10))
    errs=[]
    for j,k in enumerate(('at','atr','rsi','adx','di','rv','e20','e50','e200','macd')):
        est=getattr(x,k)
        want=original[:,j]
        diff=np.nanmax(abs(est[300:]-want[300:]))
        errs.append(round(diff,10))
        np.testing.assert_allclose(est[300:],want[300:],atol=1e-7,rtol=1e-9,err_msg=k)
    print(m,len(x.c),"根，按 OHLCV 重建技术指标最大偏差",max(errs),flush=True)
    return x


def ohlcv_frame(b,START,STOP):
    assert b[0,0]==START and b[-1,0]+W==STOP and (np.diff(b[:,0])==W).all()
    t,o,h,l,c,v=b.T;at=t.astype(np.int64)+W
    assert np.all((o>=l)&(c>=l)&(o<=h)&(c<=h)&(v>=0))
    prev=np.r_[np.nan,c[:-1]]
    atr=smooth(np.maximum(h,prev)-np.minimum(l,prev),14,1)
    delta=c-prev
    g=smooth(np.maximum(delta,0),14,1);d=smooth(np.maximum(-delta,0),14,1)
    rsi=np.where(g+d>0,100*g/(g+d),50)
    up=np.diff(np.rint(1e6*h),prepend=np.nan)/1e6
    dn=-np.diff(np.rint(1e6*l),prepend=np.nan)/1e6
    plus=100*smooth(np.where((up>dn)&(up>0),up,0),14,1)/atr
    minus=100*smooth(np.where((dn>up)&(dn>0),dn,0),14,1)/atr
    di=plus-minus
    adx=smooth(100*np.abs(di)/(plus+minus),14,14)
    dif=ema(c,12)-ema(c,26)
    macd=2*(dif-ema(dif,9))
    denom=meanvol(v,20)
    rv=np.divide(v,denom,out=np.full_like(v,np.nan),where=denom>0)
    x=SimpleNamespace(at=at,o=o,h=h,l=l,c=c,v=v,atr=atr,rsi=rsi,di=di,adx=adx,rv=rv,
                      e20=ema(c,20),e50=ema(c,50),e200=ema(c,200),macd=macd)
    return x


def delayed(v,n):
    return np.r_[np.repeat(v[0],n),v][:len(v)]
def rolling_mean(v,n):
    return np.r_[np.full(n-1,np.nan),np.convolve(v,np.ones(n)/n,'valid')]
def design_independent(f,frozen):
    # Independent inputs recomputed from prices. First 300 bars are not fitted.
    atr=f.atr;c=f.c
    z=[np.tanh((c-delayed(c,n))/(atr*np.sqrt(n)*1.1)) for n in [1,3,6,12,24,48,96,288]]
    for n in (20,50,200):z.append(np.tanh((c-getattr(f,'e'+str(n)))/(.55*np.sqrt(n)*atr)))
    z.extend([np.tanh(f.macd/(.55*atr)),np.tanh((f.rsi-50)/22), np.tanh(f.di/20),
              (2*c-f.h-f.l)/np.maximum(1e-12,f.h-f.l),np.tanh((c-(f.h+f.l)/2)/atr),
              np.tanh((c-f.o)/atr),np.tanh((f.o-delayed(c,1))/(atr*.10))])
    for n,d in ((3,1),(12,1.7),(48,3),(288,8)):
        volume=rolling_mean(f.v,n)
        vw=rolling_mean(c*f.v,n)/np.maximum(1e-12,volume)
        diff=np.tanh((c-vw)/(atr*d))
        z.append(diff if frozen else np.where(volume>0,diff,0))
    for n in (6,24,96):
        hi=np.r_[np.full(n-1,np.nan),np.lib.stride_tricks.sliding_window_view(f.h,n).max(1)]
        lo=np.r_[np.full(n-1,np.nan),np.lib.stride_tricks.sliding_window_view(f.l,n).min(1)]
        z.append((2*c-hi-lo)/np.maximum(1e-12,hi-lo))
    raw=np.stack(z,axis=1)
    strength=[np.nan_to_num(np.tanh(np.log(np.maximum(f.rv,.05)))),np.tanh((f.adx-25)/20),
              np.tanh(np.log(np.maximum(1e-6,atr/rolling_mean(np.nan_to_num(atr),288)))/.6),
              np.tanh(((f.h-f.l)/atr-1)/.8),np.tanh((atr/c*1e4-14)/12)]
    X=np.column_stack([raw]+[v[:,None]*raw[:,[0,2,4,6,8,10,12,14,15,16]] for v in strength])
    assert X.shape==(len(c),75) and np.isfinite(X[300:]).all()
    return X
def weekstart(t):return ((t+3*DAY)//WK)*WK-3*DAY

def train(f, X, coin):
    # 按实际第六根收盘日分组。模型端按序滑动更新，这里每周独立汇总训练窗口。
    n=len(f.at)
    forecast=np.full(n,np.nan)
    through=np.zeros(n,dtype=np.int64)
    samples=np.zeros(n,dtype=np.int64)
    weeks=np.unique(weekstart(f.at))
    width=X.shape[1]
    assert (np.diff(weeks)==WK).all()
    ranges=[]
    clocks=[]
    y=np.sign(f.c[6:]-f.o[1:-5])
    for wk,start in enumerate(weeks):
        l,r=np.searchsorted(f.at[6:],[start,start+WK])
        l=max(l,300)
        r=max(l,r)
        h=X[l:r]
        ranges.append((h.T@h,h.T@y[l:r]))
        if wk<10:
            continue
        cutoff=max(weeks[0],start-156*WK)
        i,j,k=np.searchsorted(f.at,[cutoff,start,start+WK])
        lo,hi=np.searchsorted(f.at[6:],[cutoff,start])
        lo=max(lo,300)
        assert f.at[hi-1+6]==start-W and f.at[hi-1]==start-7*W
        assert f.at[lo+6]>=cutoff and f.at[j]==start
        blocks=ranges[max(0,wk-156):wk]
        G=sum(a for a,b in blocks)
        v=sum(b for a,b in blocks)
        if wk in (10,156,157,len(weeks)-1):
            # 独立稠密解与按标签周汇总的正规方程也要一致。
            mat=X[lo:hi]
            np.testing.assert_allclose(mat.T@mat,G,rtol=1.e-10,atol=1.e-8)
            np.testing.assert_allclose(mat.T@y[lo:hi],v,rtol=1.e-10,atol=1.e-8)
        beta=np.linalg.solve(G+.005*(j-i)*np.eye(width),v)
        forecast[j:k]=X[j:k]@beta
        through[j:k]=f.at[hi-1+6]
        samples[j:k]=hi-lo
        clocks.append(dict(市场=coin,预测周一起点UTC=dtime(start),首条训练收盘=dtime(f.at[lo]),
                           末条训练收盘=dtime(f.at[hi-1]),最晚标签收盘=dtime(through[j]),
                           预测首根=dtime(f.at[j]),预测末根=dtime(f.at[k-1]),训练条数=int(hi-lo),
                           窗口柱数=int(j-i),惩罚项=.005*(j-i)))
    return forecast,through,samples,clocks


def check(data,market,cfg):
    f=frame(data,market,cfg['start'],cfg['end'])
    frozen=cfg['direction']=='chan-price-1.0'
    x=design_independent(f,frozen)
    model,through,samples,clocks=train(f,x,market)
    del x
    keys=('id','version','follow','at')
    state=Developing()
    origins={}
    sent=set()
    count=warm=0
    err=0.
    with (data/(market+'_bars.csv')).open(encoding='utf-8-sig') as fp,\
         (data/(market+'_5_watch.csv')).open(encoding='utf-8-sig') as fw,\
         (data/(market+'_scores.csv')).open(encoding='utf-8-sig') as fs:
        bars=csv.reader(fp)
        next(bars)
        scores=csv.DictReader(fs)
        for w in csv.DictReader(fw):
            if w['quick']!='1':
                continue
            count+=1
            row=next(scores)
            assert all(w[k]==row[k] for k in keys)
            while state.close_time<int(w['at']):
                state.push(next(bars))
            clearance=state.features(w)
            assert isclose(float(row['clearance']),clearance,abs_tol=1.e-11)
            key=(w['id'],w['follow'])
            assert (key not in origins)==(w['firstQuick']=='1')
            origins.setdefault(key,(w['at'],w['version']))
            assert origins[key]==(row['quickAt'],row['quickVersion'])
            i=(int(w['at'])-cfg['start'])//W-1
            assert f.at[i]==int(w['at']) and row['extension']==w['selected']
            estimate=model[i]*int(w['side'])
            if np.isfinite(estimate):
                assert int(row['trainedThrough'])==through[i] < weekstart(f.at[i])
                err=max(err,abs(estimate-float(row['score'])))
                assert err<1.e-6 and (estimate>=0)==(float(row['score'])>=0)
            else:
                warm+=1
                assert not row['score'] and not row['trainedThrough']
            assert samples[i]==int(row['samples'])
            flag=(estimate>=0 if frozen else estimate>0) and clearance>=.25 and key not in sent
            if flag:
                sent.add(key)
            assert flag==(row['released']=='1')
        assert next(scores,None) is None
    result=dict(币种=market,五分钟柱=len(f.at),周组=len(clocks),快验在途=count,未满预热=warm,
                方向首次=len(sent),最大方向分差=float(err),分类不符=0)
    print(result,flush=True)
    return result,clocks


def prefix(short,long,market):
    # 价格结果属于后验列。只比较当时可用的决定，比较截断尾部全部在途记录。
    for part in ('bars','scores','htf','context'):
        a=short/f'{market}_{part}.csv'
        b=long/f'{market}_{part}.csv'
        with a.open('rb') as left,b.open('rb') as right:
            while piece:=left.read(1024*1024):
                assert piece==right.read(len(piece)),(a,b)
    for part in ('5_watch','5_strict'):
        with (short/f'{market}_{part}.csv').open(encoding='utf-8-sig') as la,\
             (long/f'{market}_{part}.csv').open(encoding='utf-8-sig') as lb:
            it=csv.DictReader(lb)
            skip={'match','resolved','reason','status','move6','boundary'}
            for x in csv.DictReader(la):
                y=next(it)
                assert all(x[k]==y[k] for k in x if k not in skip),(market,part,x['at'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--prefix',type=Path,nargs='*',default=[])
    args=parser.parse_args()
    if not __debug__:
        raise RuntimeError('核验禁止关闭断言')
    np.seterr(invalid='ignore',divide='ignore')
    cfg=json.loads((args.data/'design.json').read_bytes())
    assert cfg['direction'] in ('chan-price-1.0','chan-price-1.0.1') and cfg['tf']==5
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    results=[]
    weeks=[]
    for m in ('BTC','ETH'):
        for sub in args.prefix:
            past=json.loads((sub/'design.json').read_bytes())
            assert past['venue']==cfg['venue'] and past['start']==cfg['start'] and past['end']<cfg['end']
            assert past['direction']==cfg['direction']
            prefix(sub,args.data,m)
        result,rows=check(args.data,m,cfg)
        results.append(result)
        weeks+=rows
    (out/'核验.json').write_text(json.dumps(dict(来源=cfg['venue'],前缀数=len(args.prefix),逐币=results),
                                    ensure_ascii=False,indent=2),encoding='utf-8')
    with (out/'逐周训练时钟.csv').open('x',encoding='utf-8-sig',newline='') as fp:
        writer=csv.DictWriter(fp,fieldnames=weeks[0].keys())
        writer.writeheader()
        writer.writerows(weeks)
