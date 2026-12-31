"""P10。对各收盘起点分别重建已收特征。只在过去两年的普通收盘合并正规方程。"""
from __future__ import annotations
from dataclasses import dataclass
from 取价敏感 import (np,Path,argparse,defaultdict,labels,quarters,stamp,ms,DAY,M,W,LAG,END,
    WARM,VENUES,COINS,RAW,minute_files,original,dense,load_ticks,verify_bars,base,frame,zipped,write_gzip,dump,table,digest)
from 量价连续 import DECAY

MODELS=('D2','P10','P10双币','T9','P10平滑')
CHECK=(ms('2024-05-19')+7*60*M+13*M,ms('2026-09-19')+12*60*M+17*M)


def anchor(start):
    return ms(str(int(stamp(start)[:4])-2)+stamp(start)[4:10])


@dataclass
class Moment:
    a:int
    b:int
    n:int
    gram:np.ndarray
    xy:np.ndarray


def merge(items):
    return Moment(min(x.a for x in items),max(x.b for x in items),sum(x.n for x in items),
                  sum(x.gram for x in items),sum(x.xy for x in items))


def collect(five,minutes,alerts,stop):
    """截至 stop 物理截断。普通训练标签与测试信号严格分离，刻意不读当前信号结果。"""
    n=int((stop-int(five[0,0]))//W)
    assert 0<n<=len(five)
    five,minutes=five[:n],minutes[:n*5]
    t,x,_,_=dense(five,minutes)
    assert x.shape[1]==66 and t[-1]<=stop<t[-1]+W
    y=labels(minutes,n)[:,[2,0]]
    keep=[a for a in alerts if a[0]<=stop]
    ix=np.searchsorted(t,[a[0] for a in keep])
    use=[(a[0],a[1],x[i]*a[2]) for a,i in zip(keep,ix,strict=True) if t[i]==a[0]]
    assert all(a[0]<t[0] or t[i]==a[0] for a,i in zip(keep,ix,strict=True))
    pools={}
    spans={start:(int(np.searchsorted(t,anchor(start))),int(np.searchsorted(t,start-DAY-LAG)))
           for start,_,_ in quarters(stop)}
    edges=sorted({i for pair in spans.values() for i in pair})
    parts={}
    for a,b in zip(edges,edges[1:]):
        assert a<b and np.isfinite(y[a:b]).all()
        parts[a]=Moment(int(t[a]),int(t[b-1]),b-a,x[a:b].T@x[a:b],x[a:b].T@y[a:b])
    for start,(a,b) in spans.items():
        if b-a<60*288:continue
        pool=merge([z for k,z in parts.items() if a<=k<b])
        assert pool.n==b-a and anchor(start)<=pool.a<=pool.b<start-DAY-LAG
        pools[start]=pool
    return pools,use


def beta(z):
    assert z.n>=60*288
    return np.linalg.solve(z.gram+np.eye(66)*(DECAY*z.n),z.xy)


def estimate(units,v,stop):
    figures=[];pred={};checks={}
    for start,end,_ in quarters(stop):
        book={(c,s):p[start] for (c,s),(p,_) in units.items() if start in p}
        if not book:continue
        assert len(book)==len(COINS)*5
        joint=merge(list(book.values()))
        all_coef=beta(joint)
        for c in COINS:
            together=merge([book[c,s] for s in range(5)])
            joint_coef=beta(together)
            for s in range(5):
                own=book[c,s];coef=beta(own)
                weights=np.column_stack((coef[:,0],joint_coef[:,0],all_coef[:,0],coef[:,1],joint_coef[:,1]))
                checks[c,s,start]=weights
                subset=[(k,a) for t,k,a in units[c,s][1] if start<=t<end]
                if not subset:continue
                vals=np.array([a for k,a in subset])@weights
                for point,(k,_) in zip(vals,subset,strict=True):
                    assert (c,s,k) not in pred
                    pred[c,s,k]=(start,joint.b,point)
                figures.append(dict(平台=v,币=c,偏移=s,季度=start,验证数=len(subset),本起点数=own.n,本起点止=own.b,
                             五起点数=together.n,五起点止=together.b,两币数=joint.n,最早=joint.a,最晚=joint.b,隔离分钟=(start-joint.b)//M))
    return pred,checks,figures


def grade(rows,stop):
    groups=defaultdict(list)
    for r in rows:groups[r['阶段'],r['点类']].append(r)
    for group in groups.values():
        t=np.array([x['时刻'] for x in group],dtype=np.int64)
        x=np.array([[r[k] for k in MODELS] for r in group],float)
        assert np.all(np.isfinite(x)==np.isfinite(x[:,:1]))
        for start,end,_ in quarters(stop):
            p=np.flatnonzero((t>=start)&(t<end)&np.isfinite(x[:,0]))
            if not len(p):continue
            a=(t>=anchor(start))&(t+DAY+LAG<start)&np.isfinite(x[:,0])
            if a.sum()<60:continue
            lo,hi=np.quantile(x[a],[1/3,2/3],axis=0)
            for i,row in zip(p,np.where(x[p]>hi,'高',np.where(x[p]<lo,'低','中')),strict=True):
                group[i].update({k+'档':str(y) for k,y in zip(MODELS,row,strict=True)})


def flagged(alerts,pred,c,s,stop):
    rows=[]
    for a in alerts:
        t=int(a['时刻'])
        if t>stop:continue
        k=int(a['记录'])
        z=pred.get((c,s,k))
        if z:
            q,b,w=z
            assert q<=t and b+DAY+LAG<q
            scores=np.round(w,10).tolist()
        else:q=b=None;scores=[None]*len(MODELS)
        row=dict(币=c,记录=k,时刻=t,阶段=a['阶段'],点类=a['点类'],点型=a['点型'],分支=a['分支'],季度=q,最晚训练=b)
        row.update(dict(zip(MODELS,scores,strict=True)))
        row.update({k+'档':'无' for k in MODELS})
        rows.append(row)
    grade(rows,stop)
    return rows


def run(job,out,raw=RAW):
    import json
    out.mkdir(parents=True,exist_ok=False)
    reference=json.loads((job/'window9'/'核验.json').read_bytes())['文件']
    detail=[];stats=[];audit=[];count=0
    for v in VENUES:
        panels={stop:{} for stop in (*CHECK,END)}
        batch={}
        for c in COINS:
            paths,first=minute_files(v,c,raw)
            assert {x.name:digest(x) for x in paths}==original(v)['分钟'][c]
            tape=load_ticks(paths,first)
            for s in range(5):
                path=base(job/'reflow',v)/str(s)/(c+'_bars.csv')
                assert digest(path)==original(v)['输入'][f'{s}/{c}_bars.csv']
                bars=frame(path); minutes=tape[s:s+5*len(bars)]
                verify_bars(minutes,bars)
                src=[z for z in zipped(job/'relatives'/f'{v}-{s}-同类.csv.gz') if z['币']==c]
                batch[c,s]=src
                orders=[(int(r['时刻']),int(r['记录']),int(r['方向'])) for r in src]
                for stop in panels:panels[stop][c,s]=collect(bars,minutes,orders,stop)
                print('ordinary',v,c,s,len(src),flush=True)
            del tape,bars,minutes
        forecasts={stop:estimate(plan,v,stop) for stop,plan in panels.items()}
        main,coefficients,figures=forecasts[END]
        stats.extend(figures)
        for stop in CHECK:
            sub,sub_coef,_=forecasts[stop]
            assert set(sub_coef)=={k for k in coefficients if k[2]<=stop}
            delta=max(float(np.max(np.abs(a-coefficients[k]))) for k,a in sub_coef.items())
            assert delta<=1e-10
            assert all(np.max(np.abs(a[2]-main[k][2]))<=1e-10 for k,a in sub.items())
        for (c,s),src in batch.items():
            result=flagged(src,main,c,s,END)
            for stop in CHECK:
                reduced=flagged(src,forecasts[stop][0],c,s,stop)
                ahead=[z for z in result if z['时刻']<=stop]
                for a,b in zip(ahead,reduced,strict=True):
                    for k in b:
                        if k in MODELS and b[k] is not None:assert abs(a[k]-b[k])<=1.1e-10
                        else:assert a[k]==b[k]
                audit.append(dict(平台=v,币=c,偏移=s,物理截止=stop,信号=len(ahead),读数=sum(x['D2'] is not None for x in ahead),
                                  系数最大差=max(float(np.max(np.abs(a-coefficients[k]))) for k,a in forecasts[stop][1].items() if k[:2]==(c,s))))
            old=job/'window9'/f'{v}-{s}-{c}-逐次.csv.gz'
            assert digest(old)==reference[old.name]
            for a,b in zip(result,zipped(old),strict=True):
                assert str(a['记录'])==b['记录'] and str(a['时刻'])==b['时刻'] and a['阶段']==b['阶段']
                for k in ('D2','T9'):
                    assert a[k+'档']==b[k+'档']
                    if b[k]:assert abs(float(b[k])-a[k])<=1.1e-10
                    else:assert a[k] is None
                a.update(顺向组合=b['顺向组合'],方向bp=b['方向bp'])
            path=out/old.name
            write_gzip(path,result)
            count+=len(result)
            detail.append(dict(平台=v,币=c,偏移=s,条数=len(result),读数=sum(r['P10'] is not None for r in result),
                            有档=sum(r['P10档']!='无' for r in result),校验=digest(path)))
        del forecasts,batch,panels,main,sub
    assert count==226607 and len(audit)==40
    for key,data in (('逐组',detail),('物理截断',audit),('训练边界',stats)):table(out/(key+'.csv'),data)
    dump(out/'核验.json',dict(版本='P10',程序=digest(Path(__file__)),截断=len(audit),记录=count,
         文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('P10_PASS',count,len(stats),len(audit))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',type=Path);p.add_argument('--raw',type=Path,default=RAW)
    args=p.parse_args()
    run(args.job,args.out or args.job/'pool10',args.raw)
