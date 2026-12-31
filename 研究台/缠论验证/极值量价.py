"""R7。用可见腿起点、极值柱与首报收盘比较量价。历史归并多起点只限同所同阶段。"""
from __future__ import annotations
import argparse, json
from pathlib import Path
from collections import defaultdict
import numpy as np
from 量价连续 import base,frame,original,div,COINS,VENUES,DAY,W,M,LAG,END,ms,stamp,zipped,write_gzip,digest,dump,table,quarters
from 量价核算 import FORM,CUES,Q,TURN,TYPES,BOTH,INTERVALS,MAIN,week,ratio
from 量价因子 import ALL_COL

MODES=('D2','点类修正','当下量价','两段','R7')
TYPE=('一类','二类','类二','三类')
assert TYPE==TYPES
FIRST=('币','时刻','编号','跟随','版本','极值时','极值价','方向','记录','阶段','点型','点类','分支')
assert not set(FIRST).intersection(MODES)
K=0.35
SEED=49071


def extract(bars,rows):
    # 该函数完全不读结果。所有区间均在当前发报收盘处截断，累计和只向右取差。
    t=np.asarray([int(e['时刻']) for e in rows],dtype=np.int64)
    side=np.asarray([int(e['方向']) for e in rows])
    x=np.asarray([int(e['编号'].split('/')[3]) for e in rows],dtype=np.int64)
    z=np.asarray([int(e['极值时']) for e in rows],dtype=np.int64)
    p=np.asarray([float(e['极值价']) for e in rows])
    start=int(bars[0,0])
    h=(x-start)//W;j=(z-start)//W;i=(t-start)//W-1
    assert np.all((h>=0)&(h<j)&(j<i)&(i<len(bars)))
    assert np.array_equal(t,bars[i,0]+W) and np.array_equal(bars[h,0],x) and np.array_equal(bars[j,0],z)
    assert np.array_equal(np.where(side>0,bars[j,3],bars[j,2]),p)
    c=bars[:,4];v=bars[:,5]
    assert np.array_equal(c[i],[float(r['收盘']) for r in rows])
    cv=np.cumsum(np.r_[0.,v]);absd=np.cumsum(np.r_[0.,np.abs(np.diff(c,prepend=c[0]))])
    def mean(y,a,b):return div(y[b+1]-y[a],b-a+1)
    def rel(a,b):return np.where((a>0)&(b>0),np.tanh(np.log(np.clip(div(a,b),.01,100))),0.)
    # leg 起点侧价格，用原笔相反端的高/低。极值柱计入第一段，后一段由极值柱之后起算。
    origin=np.where(side>0,bars[h,2],bars[h,3])
    incoming=(origin-p)*side
    bounce=(c[i]-p)*side
    distance=i-j;length=j-h
    q0=mean(cv,h,j)
    q1=mean(cv,j+1,i)
    qlate=mean(cv,np.maximum(i-2,j+1),i)
    v0=rel(q0,mean(cv,np.maximum(h-36,0),np.maximum(0,h-1)))
    v1=rel(q1,q0)
    shock=rel(v[j],mean(cv,np.maximum(j-20,0),j-1))
    ease=rel(qlate,q1)
    unit=np.maximum(c[i]*1e-7,mean(absd,np.maximum(i-71,1),i))
    pre=div((c[h]-c[j])*side,absd[j+1]-absd[h+1])
    post=div((c[i]-c[j])*side,absd[i+1]-absd[j+1])
    assert np.all(np.maximum(np.abs(pre),np.abs(post))<=1.00001)
    span=rel(distance,length)
    retrace=rel(np.maximum(0.,bounce),incoming)
    first=np.tanh(div(incoming,unit*np.sqrt(length))/3)
    second=np.tanh(div(bounce,unit*np.sqrt(distance))/3)
    favorable=np.array([bars[u+1:r+1,2].max() if d==1 else bars[u+1:r+1,3].min() for u,r,d in zip(j,i,side)])
    pull=np.tanh((favorable-c[i])*side/(2*unit))
    ref=np.maximum(h,1)
    shift=rel(mean(absd,j+1,i),mean(absd,ref,j))
    shake=(post-pre)*.5
    def f(name):return np.array([float(r[name] or 0) for r in rows])
    strength=f('多周期合力')
    short=f('三柱冲力')
    a=np.asarray([r['点类'] for r in rows])
    masks=np.column_stack([a==k for k in TYPE])
    assert np.all(masks.sum(1)==1)
    stages=np.asarray([r['分支']==TURN for r in rows],dtype=float)
    g=np.column_stack((np.ones(len(rows)),side,masks,stages,*[stages*z for z in masks.T]))
    m=np.column_stack([f(k) for k in ALL_COL]+[np.tanh(f('强弱')/2)*side])
    travel=np.column_stack((v0,v1,shock,ease,pre,post,span,retrace,first,second,pull,shift,shake,
                  v1*post,post*strength,shock*short,pre*strength,pull*v1))
    # 各类共享弱先验并分开加交互；跟随类二单独一组。
    typecols=[]
    for k,flag in enumerate(masks.T):
        if k==0:
            add=(v0,shock,pre,shake,shift,pull,shock*shake,post*short,strength*(1-first))
        elif k in (1,2):
            add=(v0,v1,retrace,first,post,span,pre*v0,short*v1,strength*retrace)
        else:
            add=(v0,v1,ease,first,pre,second,post*ease,strength*v1,strength*post)
        typecols.extend([flag*y for y in add])
    X=np.column_stack((g,m,travel,*typecols))
    dims=(0,g.shape[1],g.shape[1]+m.shape[1],X.shape[1]-len(typecols),X.shape[1])
    assert np.isfinite(X).all() and np.abs(X).max()<=1.00001
    return X,dims


def pack(job,venue,coin,s,stop=END):
    name=f'{venue}-{s}-{coin}'
    rows=[r for r in zipped(job/'samples'/(name+'-特征.csv.gz')) if int(r['时刻'])<=stop]
    ids=[int(r['记录']) for r in rows]
    assert len(set(ids))==len(rows)
    lookup=dict(zip(ids,range(len(rows))))
    old=[r for r in zipped(job/'dense'/(name+'.csv.gz')) if int(r['时刻'])<=stop]
    assert len(old)==len(rows)
    for r,f in zip(rows,old):
        assert all(r[k]==f[k] for k in ('币','时刻','记录','阶段','分支','点型'))
        if f['全量价方向']:assert int(f['全量价训练止'])+DAY+LAG<int(r['时刻'])
    basevalue=np.array([float(r['全量价方向'] or 'nan') for r in old])
    path=base(job/'reflow',venue)/str(s)/(coin+'_bars.csv')
    assert digest(path)==original(venue)['输入'][f'{s}/{coin}_bars.csv']
    bars=frame(path)
    end=np.searchsorted(bars[:,0],stop-W,side='right')
    X,dims=extract(bars[:end],rows)
    records=[{k:r[k] for k in FIRST}|dict(偏移=s) for r in rows]
    # 只载入时点前已经兑现且留足四小时的标签。训练另按每季日期取更早的子集。
    y=np.full((len(rows),2),np.nan)
    for b in zipped(job/'samples'/(name+'-计价.csv.gz')):
        if int(b['发报'])+LAG>stop or b['方案'] not in (Q,FORM):continue
        k=lookup[int(b['记录'])]
        assert b['发报']==rows[k]['时刻'] and not np.isfinite(y[k,0])
        assert b['方案']==(Q if rows[k]['阶段']==CUES else FORM)
        y[k]=[int(b['顺向']),int(b['迟两分等长'])]
    assert all(np.isfinite(y[j]).all()==(int(r['时刻'])+LAG<=stop) for j,r in enumerate(rows))
    return X,dims,records,basevalue,y


def weights(t,c,d):
    # 只在本次训练行中去掉同币同向重复计数，两侧相距十五分钟纳入。
    w=np.zeros(len(t))
    for coin in range(2):
        for side in (-1,1):
            sel=(c==coin)&(d==side)
            ts=t[sel]
            assert np.all(np.diff(ts)>=0)
            w[sel]=1/(np.searchsorted(ts,ts+15*M,side='right')-np.searchsorted(ts,ts-15*M))
    assert np.all((w>0)&(w<=1))
    return w


def train(data,venue,stop=END):
    X=np.vstack([p[0] for p in data])
    dims=data[0][1]
    assert all(p[1]==dims for p in data)
    meta=[r for p in data for r in p[2]]
    base=np.hstack([p[3] for p in data])
    labels=np.vstack([p[4] for p in data])
    n=len(meta)
    t=np.array([int(r['时刻']) for r in meta])
    idx=np.argsort(t,kind='stable')
    g=np.array([r['阶段']==CUES for r in meta])
    coin=np.array([int(r['币']=='ETH') for r in meta]);side=np.array([int(r['方向']) for r in meta])
    phase=np.array([int(r['偏移']) for r in meta]);kind=np.array([r['点类'] for r in meta])
    assert t.max()<=stop
    values=np.tile(base[:,None],(1,len(dims)))
    good=np.isfinite(base)
    ledger=[]
    for start,end,lo in quarters(stop):
        for quick in (True,False):
            train=(g==quick)&(t>=lo)&(t+DAY+LAG<start)&good
            hold=(g==quick)&(t>=start)&(t<end)&good
            js=idx[train[idx]];hs=idx[hold[idx]]
            if not len(js) or not len(hs):continue
            assert t[js[-1]]+DAY+LAG<start<=t[hs[0]] and np.isfinite(labels[js]).all()
            w=weights(t[js],coin[js],side[js])
            mass=w.sum()
            ledger.append(dict(平台=venue,阶段=CUES if quick else FORM,季度=start,末次=int(t[js[-1]]),
                 样本=len(js),权重=round(mass,6),已拟合=int(mass>=500),应用=len(hs)))
            if mass<500:continue
            z=X[js];residual=2*labels[js,0]-1-base[js]
            gram=z.T@(w[:,None]*z)+np.eye(z.shape[1])*K*mass
            cross=z.T@(w*residual)
            for k,m in enumerate(dims):
                if not k:continue
                beta=np.linalg.solve(gram[:m,:m],cross[:m])
                values[hs,k]+=X[hs,:m]@beta
    z=np.round(values,10)
    groups=defaultdict(list)
    for j in idx:
        groups[phase[j],coin[j],g[j],kind[j]].append(j)
    bands=np.full(z.shape,3,dtype=np.int8) # 0 高 1 中 2 低 3 无
    for ids in groups.values():
        q=np.asarray(ids);ts=t[q]
        for start,end,_ in quarters(stop):
            lo=ms(str(int(stamp(start)[:4])-2)+stamp(start)[4:10])
            js=q[(ts>=lo)&(ts+DAY+LAG<start)&good[q]]
            sel=q[(ts>=start)&(ts<end)&good[q]]
            if len(js)<60 or not len(sel):continue
            assert t[js[-1]]+DAY+LAG<start<=t[sel[0]]
            lower,upper=np.quantile(z[js],[1/3,2/3],axis=0)
            bands[sel]=np.where(z[sel]>upper,0,np.where(z[sel]<lower,2,1))
    return meta,z,bands,ledger,labels


def key(r):return int(r['偏移']),r['币'],int(r['记录'])


def run(job,out):
    out.mkdir(parents=True,exist_ok=False)
    count=0;windows=[];cuts=[];files=[]
    for venue in VENUES:
        data=[]
        for s in range(5):
            for coin in COINS:
                data.append(pack(job,venue,coin,s))
            print(venue,s,'ok',flush=True)
        meta,z,bands,ledger,labels=train(data,venue)
        windows.extend(ledger);count+=len(meta)
        inverse={key(r):j for j,r in enumerate(meta)}
        assert len(inverse)==len(meta)
        # 两次价格边界截断。重新构造每根可见片段，并让未满期的账单保持空白。
        for stop in (ms('2024-05-07'),ms('2026-10-19')):
            trunc=[]
            for s in range(5):
                for coin in COINS:
                    d0=data[len(trunc)];p=pack(job,venue,coin,s,stop)
                    ii=[j for j,r in enumerate(d0[2]) if int(r['时刻'])<=stop]
                    assert np.array_equal(d0[0][ii],p[0])
                    trunc.append(p)
            short,v,b,_,_=train(trunc,venue,stop)
            ii=[inverse[key(r)] for r in short]
            assert np.array_equal(v,z[ii],equal_nan=True) and np.array_equal(b,bands[ii])
            cuts.append(dict(平台=venue,截止=stop,复算数=len(ii)))
            del trunc
            print(venue,stamp(stop),len(ii),'cut',flush=True)
        for s in range(5):
            refs={(r['币'],int(r['记录'])):r for r in zipped(job/'relatives'/f'{venue}-{s}-同类.csv.gz')}
            rows=[]
            for j,r in enumerate(meta):
                if int(r['偏移'])!=s:continue
                a=refs.pop((r['币'],int(r['记录'])))
                assert all(a[k]==r[k] for k in FIRST)
                tag='高中低无'[bands[j,0]]
                assert tag==a['D3档'] and (float(a['全量价方向'])==z[j,0] if a['全量价方向'] else not np.isfinite(z[j,0]))
                e=dict(r)
                for k,m in enumerate(MODES):
                    e[m]=float(z[j,k]) if np.isfinite(z[j,k]) else None
                    e[m+'档']='高中低无'[bands[j,k]]
                rows.append(e)
            assert not refs
            file=out/f'{venue}-{s}-逐笔.csv.gz'
            write_gzip(file,rows)
            files.append(dict(文件=file.name,条数=len(rows),指纹=digest(file)))
        del data,meta,z,bands
    assert count==226607
    for name,rows in [('滚动窗口',windows),('截断核对',cuts),('逐笔核对',files)]:
        table(out/(name+'.csv'),rows)
    dump(out/'量价复核.json',dict(版本='R7',总数=count,季度=len(windows),截断=cuts,惩罚=K,
        程序=digest(Path(__file__)),输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('ANCHOR_PASS',count,len(windows),len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('job',type=Path)
    cli.add_argument('--out',type=Path)
    args=cli.parse_args()
    run(args.job,args.out or args.job/'anchored')
