"""D2 连续行情。只用主收盘已经闭合的分钟、五分与较大整桶。普通时钟训练，信号收盘取数。"""
from __future__ import annotations
import argparse
from collections import deque
from pathlib import Path
import numpy as np
from 量价底稿 import CODE,RAW,base,original,minute_files,VENUES,COINS
from 量价样本 import verify_bars,load_ticks,frame,zipped,write_gzip,digest,dump,table
from 量价前推 import quarters,DAY,END,LAG,M,W,Q,FORM,CUES,ms,stamp

WARM=300
DECAY=.02
MODELS=('五分价格','全量价','逆冲力')
EPS=1e-12


def div(a,b):
    return np.divide(a,b,out=np.zeros_like(a,dtype=float),where=b>0)


def dense(five,ticks):
    """第 i 行的末分钟下标为 5*i+4。不存在负下标绕回，预热段剔除。"""
    n=len(five)
    assert len(ticks)==n*5 and n>WARM and int(five[0,0])%(48*W)<W
    i=np.arange(WARM,n,dtype=np.int64)
    j=5*i+4
    t=(five[i,0]+W).astype(np.int64)
    assert np.array_equal(t,ticks[j,0]+M)
    c=five[:,4];v=five[:,5];pc=c[i]
    o,h,l=five[i,1],five[i,2],five[i,3]
    mt=ticks[:,4];mv=ticks[:,5]
    def sums(x):
        return np.cumsum(np.r_[0.,x],dtype=float)
    def mean(cum,end,size):
        return (cum[end+1]-cum[end+1-size])/size
    def pos(price,high,low):
        return div(2*price-high-low,high-low)
    def rel(x,y):
        return np.where(y>0,np.tanh(np.log(np.clip(div(x,y),.01,100))),0.)
    changes=np.abs(np.diff(c,prepend=c[0]))
    stab=sums(changes)
    atr=mean(sums(np.maximum(five[:,2],np.r_[c[0],c[:-1]])-np.minimum(five[:,3],np.r_[c[0],c[:-1]])),i,24)
    atr=np.maximum(atr,pc*1e-7)
    norm=np.maximum(mean(stab,i,48),atr*.15)
    def momentum(k):
        return np.tanh(div(pc-c[i-k],norm*np.sqrt(k)))
    def weight(k):
        vol=mean(sv,i,k)
        return np.where(vol>0,np.tanh(div(pc-div(mean(spv,i,k),vol),atr*np.sqrt(k)*.5)),0.)
    sv=sums(v);spv=sums(v*c)
    base=[momentum(k) for k in (1,3,6,12,24,48,96,288)]
    base.extend((np.tanh((pc-o)/atr),pos(pc,h,l),np.tanh((o-c[i-1])/(atr*.1))))
    micro=[]
    for k in (1,2,4,8,15):
        micro.append(np.tanh(div(mt[j]-mt[j-k],norm*np.sqrt(k/5))))
    micro.extend((pos(mt[j],ticks[j,2],ticks[j,3]),np.tanh((mt[j]-ticks[j,1])/atr*2)))
    higher=[]
    for step in (3,12,48):
        end=(i+1)//step*step-1
        assert np.all(end<=i) and end[0]-step*4>=0
        change=[c[end-step*k]-c[end-step*(k+1)] for k in range(4)]
        higher.extend([div(sum(change),np.sqrt(4*sum(x*x for x in change))),
                       np.tanh(div(change[0],norm*np.sqrt(step)))])
    # 共振、量、强弱都是当刻读数。量比基准不含当前段，方向特征关于涨跌对称。
    high=(higher[0]+higher[2]+higher[4])/3
    level=(np.sign(higher[0])+np.sign(higher[2])+np.sign(higher[4]))/3
    short=div(pc-c[i-6],mean(stab,i,6)*6)
    long=div(pc-c[i-36],mean(stab,i,36)*36)
    cap=np.tanh((h-l)/atr-1.)
    strength=rel(mean(stab,i,6),mean(stab,i-6,72))
    q=rel(v[i],mean(sv,i-1,20))
    q6=rel(mean(sv,i,6),mean(sv,i-6,36))
    minute_vol=sums(mv)
    last=rel(mv[j],mean(minute_vol,j-1,20))
    last3=rel(mean(minute_vol,j,3),mean(minute_vol,j-3,60))
    del minute_vol
    w=[weight(k) for k in (3,12,48,144)]
    more=[high,level,short,long,*w,high*np.abs(short),short*np.abs(high),high*np.abs(high),base[2]*short*long]
    for bg in (q,q6,strength,cap,np.abs(long),np.abs(high)):
        more.extend((base[0]*bg,base[2]*bg,micro[0]*bg,high*bg))
    for bg in (last,last3):
        more.extend((micro[0]*bg,micro[2]*bg,base[9]*bg))
    x=np.column_stack(base+micro+higher+more)
    assert np.isfinite(x).all() and x.max()<1.000001 and x.min()>-1.000001
    return t,x,len(base),norm


def returns(five,ticks,scale):
    result=np.full((len(five)-WARM,3),np.nan)
    i=np.arange(WARM,len(five)-6)
    j=(i+1)*5
    for k in (1,2):
        result[:-6,k-1]=np.tanh(div(ticks[j+k,1]-ticks[j,1],scale[:-6]*np.sqrt(k/5)))
    result[:-6,2]=np.sign(ticks[j+29,4]-ticks[j,1])
    assert np.array_equal(result[:-6,2],np.sign(five[i+6,4]-five[i+1,1]))
    return result


def fit_predict(t,x,k,y,orders,venue,coin,shift):
    times=[r[0] for r in orders]
    q=np.searchsorted(t,times)
    ds=np.array([r[1] for r in orders])
    good=(q<len(t))&(np.array(times)>=t[0])
    assert np.array_equal(t[q[good]],np.asarray(times)[good])
    store={};stats=[]
    # 预先计算当季之外的普通时钟矩阵，每个分块只在成熟之后加入。
    prev=None;queue=deque();width=x.shape[1]
    gram=np.zeros((width,width));cross=np.zeros((width,3))
    for start,end,_ in quarters(int(t[-1])):
        lo=ms(f'{int(stamp(start)[:4])-2}'+stamp(start)[4:10])
        a=int(np.searchsorted(t,lo));b=int(np.searchsorted(t,start-DAY-LAG))
        if b<=a:continue
        if prev is None:prev=a
        if prev<b:
            assert t[b-1]+DAY+LAG<start and np.isfinite(y[prev:b]).all()
            xx=x[prev:b]
            z=xx.T@xx;h=xx.T@y[prev:b]
            gram+=z;cross+=h
            queue.append((prev,b,z,h))
        while queue and queue[0][1]<=a:
            _,_,z,h=queue.popleft()
            gram-=z;cross-=h
        if queue and queue[0][0]<a:
            m,n,z,h=queue.popleft()
            gram-=z;cross-=h
            xx=x[a:n];z=xx.T@xx;h=xx.T@y[a:n]
            gram+=z;cross+=h
            queue.appendleft((a,n,z,h))
        prev=b
        assert queue[0][0]==a and queue[-1][1]==b
        pick=np.nonzero((np.asarray(times)>=start)&(np.asarray(times)<end)&good)[0]
        if b-a<60*288 or not len(pick):continue
        hold=q[pick]
        assert min(hold)>=b
        for name,sz in zip(MODELS,(k,width,3)):
            if name=='逆冲力':
                beta=np.array([[-1.,-1.,0.],[0.,0.,0.],[0.,0.,-1.]])
            else:
                beta=np.linalg.solve(gram[:sz,:sz]+np.eye(sz)*(DECAY*(b-a)),cross[:sz])
            # 训练时把做多和做空互为镜像。双侧绝对值中位数对应单侧最弱 25%。
            history=x[a:b,:sz]@beta
            limit=np.array([np.median(np.abs(history[:,0])),np.median(np.abs(history[:,1])),
                            np.quantile(np.abs(history[:,2]),1/3)])
            now=(x[hold,:sz]@beta)*ds[pick,None]
            for l,s in zip(pick,now):
                key=orders[l][2]
                assert (key,name) not in store
                store[key,name]=(np.round(s,10).tolist(),np.round(limit,10).tolist(),start,int(t[b-1]))
            stats.append(dict(平台=venue,币=coin,偏移=shift,季度=stamp(start),模型=name,维数=sz,最早=stamp(t[a]),最晚=stamp(t[b-1]),
                 训练数=b-a,验证数=len(pick),分钟界=round(float(limit[0]),10),两分界=round(float(limit[1]),10),
                 方向界=round(float(limit[2]),10)))
    return store,stats


def predict(five,ticks,rows,venue,coin,shift):
    t,x,k,scale=dense(five,ticks)
    y=returns(five,ticks,scale)
    orders=[(int(r['时刻']),int(r['方向']),int(r['记录'])) for r in rows]
    estimates,stats=fit_predict(t,x,k,y,orders,venue,coin,shift)
    ledger=[]
    for e in rows:
        num=int(e['记录'])
        d={j:e[j] for j in ('币','记录','时刻','阶段','点型','分支')}
        for name in MODELS:
            raw=estimates.get((num,name))
            if raw:
                (u,v,z),(u0,v0,z0),start,trained=raw
                assert trained+DAY+LAG<start<=int(e['时刻'])
                tag='高' if z>z0 else '低' if z<-z0 else '中'
                act=(int(u<-u0 and tag!='高'),int(v<-v0 and tag!='高'))
            else:
                z=u=v=None;tag='无';act=(0,0);trained=None
            d.update({name+'方向':z,name+'档':tag,name+'一分':u,name+'两分':v,
                      name+'等一':act[0],name+'等二':act[1],name+'训练止':trained})
        ledger.append(d)
    return ledger,stats


def run(job,samples,out,raw=RAW,offsets=range(5),venues=VENUES):
    out.mkdir(exist_ok=False,parents=True)
    cuts=[];stats=[];finger={}
    for venue in venues:
        spec=original(venue)
        for coin in COINS:
            sequence,start=minute_files(venue,coin,raw)
            assert {p.name:digest(p) for p in sequence}==spec['分钟'][coin]
            ticks=load_ticks(sequence,start)
            for shift in offsets:
                bars=base(job,venue)/str(shift)/(coin+'_bars.csv')
                assert digest(bars)==spec['输入'][str(shift)+'/'+bars.name]
                five=frame(bars)
                minute=ticks[shift:shift+5*len(five)]
                verify_bars(minute,five)
                path=samples/f'{venue}-{shift}-{coin}-特征.csv.gz'
                rows=list(zipped(path))
                pred,local=predict(five,minute,rows,venue,coin,shift)
                stats.extend(local)
                if shift in (0,4):
                    for cut in (ms('2024-02-19'),ms('2026-09-01')):
                        n=(cut-int(five[0,0]))//W
                        stop=int(five[n-1,0])+W
                        seq=[r for r in rows if int(r['时刻'])<=stop]
                        check,_=predict(five[:n],minute[:5*n],seq,venue,coin,shift)
                        reference=[r for r in pred if int(r['时刻'])<=stop]
                        assert len(check)==len(reference)>0
                        peak=0.
                        for a,b in zip(check,reference):
                            for key in a:
                                if key.endswith(('一分','两分','方向')) and a[key] is not None:
                                    peak=max(peak,abs(a[key]-b[key]))
                                else:assert a[key]==b[key]
                        assert peak<=1.1e-10
                        cuts.append(dict(平台=venue,币=coin,偏移=shift,截至=stop,一致=len(seq),数值最大差=peak))
                dest=out/f'{venue}-{shift}-{coin}.csv.gz'
                write_gzip(dest,pred)
                finger[dest.name]=digest(dest)
                print(venue,coin,shift,len(rows),len(local),flush=True)
                del five,minute,rows,pred
            del ticks
    table(out/'连续训练.csv',stats)
    table(out/'连续截断.csv',cuts)
    dump(out/'连续复核.json',dict(版本='D2',行数=len(stats),截断数=len(cuts),正则=DECAY,
           样本=digest(samples/'全量核对.csv'),程序=digest(Path(__file__)),发报=finger))
    print('D2 PASS',len(stats),len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('job','samples','out'):cli.add_argument(name,type=Path)
    cli.add_argument('--raw',type=Path,default=RAW)
    cli.add_argument('--offsets',nargs='+',type=int,choices=range(5),default=list(range(5)))
    cli.add_argument('--venues',nargs='+',choices=VENUES,default=VENUES)
    run(**vars(cli.parse_args()))
