"""P1。同所另一币只用于发报之后的归因。先在当时可见的数据上计算前置系数。"""
from __future__ import annotations
import argparse,csv,gzip,math
from pathlib import Path
from collections import defaultdict
import numpy as np
from 分型样本 import (M,END,LAG,OLD,NEW,COINS,TURN,EXT,POINTS,STATES,ms,stamp,week,table,
                    dump,digest,read_csv,spans)
from 分型接续 import write_gzip
from 分钟估计 import files,load_ticks

Q,D,R,F='原快验','D1','R1','等到分型'
PLANS=(Q,D,R,F)
H=(1,2,3,5,10,15,20,30,45,60,90,120,240)
TARGET=H.index(30)
K=1440
LONG=7*K


def slope(x,y,n):
    """x、y 最后一项已经是截止于发报前一分钟的变化。"""
    a=x[-n:];b=y[-n:]
    assert len(a)==len(b)==n
    u=a-a.mean()
    v=b-b.mean()
    variance=v@v
    if variance==0:return 0.
    return float(np.clip((u@v)/variance,0.,3.))


def observe(cache,venue,coin,start,sources):
    paths=files(cache,venue,coin)
    sources[coin]={p.name:digest(p) for p in paths}
    d=load_ticks(paths,start)
    return d[:,1].copy(),d[:,4].copy()


def book(folder,start,market):
    events=[]
    with gzip.open(folder/'逐次.csv.gz','rt',encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            if r['方案'] not in PLANS or not r['发报毫秒']:continue
            at=int(r['发报毫秒'])
            if at<ms('2021-01-01') or at>END-LAG:continue
            assert (at-start)%M==0
            r['t']=at;r['i']=(at-start)//M
            assert r['平台']==market and r['i']>LONG+2 and r['处置']
            events.append(r)
    return sorted(events,key=lambda r:(r['t'],r['币'],r['编号'],r['跟随'],r['方案']))


def coefficients(price,evt,start):
    changes={k:np.diff(np.log(x[1])) for k,x in price.items()}
    slopes={}
    for r in evt:
        coin,i=r['币'],r['i']
        if (coin,i) in slopes:continue
        other=COINS[1-COINS.index(coin)]
        # diff 数组第 i-3 项用到收盘序号 i-2，时刻恰为发报前一分钟。
        a=changes[coin][:i-2];b=changes[other][:i-2]
        slopes[coin,i]=[slope(a,b,n) for n in (K,LONG)]
    del changes
    proof=[]
    for coin in COINS:
        other=COINS[1-COINS.index(coin)]
        seq=sorted(i for c,i in slopes if c==coin)
        for j in sorted(set(np.linspace(0,len(seq)-1,41).astype(int))):
            i=seq[j]
            for n,beta in zip((K,LONG),slopes[coin,i]):
                a,b=(p[1][i-2-n:i-1] for p in (price[coin],price[other]))
                assert len(a)==n+1
                x=np.log(a[1:]/a[:-1]);y=np.log(b[1:]/b[:-1])
                u,v=np.cov(x,y,ddof=0)[0,1],y.var()
                alt=float(np.clip(u/v,0.,3.)) if v else 0.
                assert abs(alt-beta)<1e-9
                # 末条分钟价格扰动不影响前置系数。
                clip=[p[1][i-2-n:i].copy() for p in (price[coin],price[other])]
                for z in clip:z[-1]*=1.7
                check=slope(*(np.diff(np.log(z))[:-1] for z in clip),n)
                assert check==beta
                proof.append(dict(币=coin,分钟数=n,发报=stamp(start+i*M),估计末收=stamp(start+(i-1)*M),
                                  原值=beta,截断=check,独立差=round(alt-beta,14)))
    return slopes,proof


def price_paths(price,events,beta,venue,output):
    n=len(events)
    data=np.empty((n,len(H),9))
    metric=np.empty((n,9))
    idx=np.array(H)-1
    detail=[]
    for j,r in enumerate(events):
        coin,i=r['币'],r['i']
        peer=COINS[1-COINS.index(coin)]
        side=1 if r['点型'].endswith('买') else -1
        b1,b7=beta[coin,i]
        own,other=price[coin],price[peer]
        x0,y0=own[0][i],other[0][i]
        endings=own[1][i:i+240]
        x,y=endings[idx],other[1][i:i+240][idx]
        assert len(endings)==240 and x0==float(r['次开']) and x[TARGET]==float(r['终点'])
        assert abs(side*(x[TARGET]-x0)/x0*1e4-float(r['方向bp']))<1e-8
        dx,dy=(x-x0)*side,(y-y0)*side
        lx=1e4*side*np.log(x/x0);ly=1e4*side*np.log(y/y0)
        common=b1*ly;rel=lx-common
        # 统一扣除浮点误差导致的近零假正值。原始盘口方向始终按真实涨跌。
        data[j]=np.stack((dx>0,dy>0,rel>1e-10,lx,common,rel,lx-ly>1e-10,lx-b7*ly>1e-10,dx/x0*1e4),axis=1)
        path=(endings[:30]-x0)*side/x0*1e4
        pos=np.where(path>0)[0]
        neg=np.where(path<0)[0]
        a=(int(pos[0])+1 if len(pos) else 31)
        b=(int(neg[0])+1 if len(neg) else 31)
        metric[j]=[(path>0).mean(),sum(path>0)>15,max(0,path.max()),min(0,path.min()),a<b,b<a,
                   (a<=30 and path[-1]<=0),(b<=30 and path[-1]>0),b1]
        detail.append(dict(平台=venue,币=coin,方案=r['方案'],编号=r['编号'],跟随=r['跟随'],点型=r['点型'],
             原分支=r['原分支'],原行情=r['原行情'],版本=r['版本'],时刻=stamp(r['t']),系数末收=stamp(r['t']-M),
             同所参照=peer,一天系数=b1,七天系数=b7,次开=x0,第30分收=x[TARGET],参照次开=y0,参照第30分收=y[TARGET],
             三十分顺向次数=int(sum(path>0)),首次正分=a if a<=30 else None,首次负分=b if b<=30 else None,
             原对数bp=lx[TARGET],共同对数bp=common[TARGET],差值对数bp=rel[TARGET],处置=r['处置']))
    write_gzip(output/'路径账.csv.gz',detail)
    assert np.max(np.abs(data[:,:,3]-data[:,:,4]-data[:,:,5]))<1e-9
    return data,metric

def rnd(x):
    return round(float(x),7)


def groups(e):
    p,s=e['点型'],e['原行情']
    yield '全体'
    yield e['原分支']
    yield p
    yield s
    yield e['币']
    if e['方案']==Q:
        yield e['原分支']+'·'+p
        yield e['原分支']+'·'+s
        if p=='三卖':yield e['原分支']+'·'+p+'·'+s


def boot(events,a,seq,period,rng):
    lo,hi=spans()[period][0]
    begin=week(lo)
    n=week(hi-LAG)-begin+1
    values=np.zeros((n,7))
    for i in seq:
        j=week(events[i]['t'])-begin
        values[j,0]+=1
        values[j,1:]+=a[i,TARGET,:6]
    result=[]
    for _ in range(40):
        w=values[rng.integers(0,n,(250,n))].sum(axis=1)
        assert (w[:,0]>0).all()
        w=w[:,1:]/w[:,0,None]
        w[:,:3]*=100
        result.append(w)
    return np.concatenate(result)


def evaluate(venue,events,a,m,ref,target):
    times=[];prices=[];ranges=[]
    focus=(TURN,TURN+'·三卖',EXT)
    groups_95={}
    # 同组两段分开抽样，同期各组共用完全相同的抽周顺序。
    rngs={g:np.random.default_rng(20261227) for g in focus}
    models={(r['方案'],r['分期']):r for r in read_csv(ref)}
    for period,interval in spans().items():
        by=defaultdict(list)
        for i,e in enumerate(events):
            if any(lo<=e['t']<=hi-LAG for lo,hi in interval):
                for group in groups(e):
                    by[e['方案'],group].append(i)
        for (plan,group),seq in sorted(by.items()):
            tag=dict(平台=venue,分期=period,方案=plan,分组=group,满期=len(seq))
            z=a[seq]
            confirmed=sum(events[j]['处置']=='原极值确认' for j in seq)
            win=z[:,:,0].sum(axis=0).astype(int)
            avg=z.mean(axis=0)
            if group=='全体':
                r=models[plan,period]
                assert (len(seq),int(win[TARGET]),confirmed)==tuple(int(r[k]) for k in ('满期','顺向','命中'))
                assert abs(avg[TARGET,8]-float(r['均值bp']))<1e-6
            if plan==Q and group in focus and period in (OLD,NEW):
                groups_95[group,period]=boot(events,a,seq,period,rngs[group])
            for j,h in enumerate(H):
                s,o,d,x,c,u,y,v,b=avg[j]
                times.append(dict(**tag,确认数=confirmed,分钟=h,顺向=int(win[j]),顺向率=rnd(s*100),
                    另一币同向率=rnd(o*100),差值为正率=rnd(d*100),等权差正率=rnd(y*100),七日差正率=rnd(v*100),
                    均值bp=rnd(b),本币对数bp=rnd(x),共同对数bp=rnd(c),差值对数bp=rnd(u)))
            x,y,u,d,first,bad,loss,turn,beta=m[seq].mean(axis=0)
            prices.append(dict(**tag,三十分结束顺向率=rnd(avg[TARGET,0]*100),三十分平均顺向占比=rnd(x*100),
                超半数分钟顺向率=rnd(y*100),三十分收盘最大顺行均值bp=rnd(u),三十分收盘最大逆行均值bp=rnd(d),
                先正比例=rnd(first*100),先负比例=rnd(bad*100),曾正末不正比例=rnd(loss*100),
                曾负末正比例=rnd(turn*100),系数均值=rnd(beta)))
    for group in focus:
        change=groups_95[group,NEW]-groups_95[group,OLD]
        for j,k in enumerate(('顺向率','另一币同向率','差值为正率','本币对数bp','共同对数bp','差值对数bp')):
            x,y=np.percentile(change[:,j],[2.5,97.5])
            z=[r[k] for r in times if r['分组']==group and r['方案']==Q and r['分钟']==30 and r['分期'] in (OLD,NEW)]
            assert len(z)==2
            ranges.append(dict(平台=venue,分组=group,指标=k,长期=z[0],近期=z[1],差值=rnd(z[1]-z[0]),
                               下限=rnd(x),上限=rnd(y)))
    for f,s in [('各时点',times),('路径',prices),('周区间',ranges)]:
        table(target/(f+'.csv'),s)
    for r in ranges:
        if r['分组'] in (TURN,TURN+'·三卖'):
            print(*(r[k] for k in ['分组','指标','长期','近期','下限','上限']))


def main(venue,cache,job,target):
    assert (venue in ('OKX','Binance')) and __debug__
    target.mkdir(parents=True,exist_ok=False)
    code='O' if venue=='OKX' else 'B'
    input_data={}
    source=job/('g2'+code+'-final')
    ref=job/('v1'+code+'-a')/'主表.csv'
    start=ms('2020-01-01' if venue=='OKX' else '2020-09-01')
    price={c:observe(cache,venue,c,start,input_data) for c in COINS}
    seq=book(source,start,venue)
    print('分钟输入',len(price[COINS[0]][0]),'事件',len(seq))
    beta,proof=coefficients(price,seq,start)
    table(target/'系数截断.csv',proof)
    print('系数核对',len(proof))
    a,m=price_paths(price,seq,beta,venue,target)
    del price,beta
    evaluate(venue,seq,a,m,ref,target)
    dump(target/'指纹.json',dict(程序=digest(Path(__file__)),输入=input_data,原账=digest(source/'逐次.csv.gz'),
        时钟对照=digest(ref),事件=len(seq),边界核验=len(proof),周重抽=10000,分期连续抽样种子=20261227,
        输出={p.name:digest(p) for p in sorted(target.iterdir())}))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('复算需启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('venue',choices=('OKX','Binance'))
    for k in ('cache','job','target'):p.add_argument(k,type=Path)
    main(**vars(p.parse_args()))
