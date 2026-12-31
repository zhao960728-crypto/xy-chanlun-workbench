"""用同批原快验和正式时点测量 55 个起止组合，严格按原目标比较 T9。"""
from __future__ import annotations
import json
from 取价敏感 import *
from 双币核算 import interval,rnd


def load(src,v,s):
    files=json.loads((src/'核验.json').read_bytes())['文件']
    rows=[]
    for c in COINS:
        f=src/f'{v}-{s}-{c}-逐次.csv.gz'
        assert digest(f)==files[f.name]
        rows.extend(z for z in zipped(f) if z['顺向组合'])
    keep=('时刻','阶段','点类','点型','分支','方向bp')
    meta={k:np.array([z[k] for z in rows],dtype=int if k=='时刻' else float if k=='方向bp' else str) for k in keep}
    views=np.frombuffer(''.join(z['顺向组合'] for z in rows).encode('ascii'),np.uint8).reshape(len(rows),len(CASES))==49
    x=np.array([[float(z[k] or 'nan') for k in MODES] for z in rows])
    tags=np.array([[z[k+'档'] for k in MODES] for z in rows])
    assert np.array_equal(views[:,MAINCASE],meta['方向bp']>0)
    assert np.all(np.isfinite(x)==np.isfinite(x[:,:1]))
    return meta,views,x,tags


def curve(y,bp,tag):
    def rates(b):return 100*b.mean(0) if len(b) else np.full(y.shape[1],np.nan)
    upper=tag[:,0]=='高';lower=tag[:,0]=='低'
    a,u,l=rates(y),rates(y[upper]),rates(y[lower])
    gap=u-l
    all_y=y.all(1);any_y=y.any(1);flip=all_y!=any_y
    end=y[:,:len(ENDS)]
    flat=y[:,SAME]
    n=len(y)
    summary=dict(满期=n,顺向=int(y[:,MAINCASE].sum()),顺向率=rnd(a[MAINCASE]),迟两分等长=rnd(a[LATE]),
          全顺=int(all_y.sum()),全不顺=int((~any_y).sum()),变号=int(flip.sum()),
          变号率=ratio(flip.sum(),n),仅动终点变号率=ratio((end.any(1)!=end.all(1)).sum(),n),
          保持三十分变号率=ratio((flat.any(1)!=flat.all(1)).sum(),n),最低率=rnd(a.min()),最高率=rnd(a.max()),
          等长最低=rnd(a[SAME].min()),等长最高=rnd(a[SAME].max()),上档=int(upper.sum()),下档=int(lower.sum()),
          同类高减低=rnd(gap[MAINCASE]),档差最低=rnd(gap.min()),档差最高=rnd(gap.max()),
          档差为正=int((gap>0).sum()) if np.isfinite(gap).all() else None,
          顺超5基点=int((bp>5).sum()),逆超5基点=int((bp<-5).sum()),
          **{f'正负{k}基点内':int((np.abs(bp)<=k).sum()) for k in (1,5,10)})
    cells=[dict(起分=i,止分=j,实际间隔=j-i,满期=n,顺向=int(g),顺向率=rnd(fr),上档率=rnd(top),下档率=rnd(low),档差=rnd(top-low)) for (i,j),g,fr,top,low in zip(CASES,y.sum(0),a,u,l,strict=True)]
    return summary,cells


def estimates(t,y,x,tags,uncertain):
    good=np.isfinite(x[:,0])
    p=np.clip(.5+np.where(np.isfinite(x),x,0)/2,.25,.75)
    truth=y[:,MAINCASE,None]
    squared=(p-truth)**2*good[:,None]
    u=tags=='高';l=tags=='低'
    a=np.column_stack((good,squared,u,l,u*truth,l*truth))
    def perf(data):
        def d(a,n):return np.divide(a,n,out=np.full_like(a,np.nan),where=n>0)
        err,h,j,hr,jr=np.split(data[:,1:],5,axis=1)
        rate=d(hr,h)
        return d(err,data[:,:1]),rate*100,(rate-d(jr,j))*100
    overall=perf(a.sum(0,keepdims=True))
    if uncertain:
        grp=week(t);grp-=grp.min()
        z=np.zeros((grp.max()+1,a.shape[1]));np.add.at(z,grp,a)
        w=np.random.default_rng(SEED).multinomial(len(z),np.ones(len(z))/len(z),size=5000)
        draws=perf(w@z)
    for j,m in enumerate(MODES):
        row=dict(模型=m,样本=len(t),有读数=int(good.sum()),上档=int(u[:,j].sum()),下档=int(l[:,j].sum()))
        for k,h in enumerate(('Brier','上档率','高减低')):
            delta=overall[k][0]-overall[k][0,0]
            row[h]=rnd(overall[k][0,j]);row[h+'差']=rnd(delta[j])
            low,high=interval(draws[k][:,j]-draws[k][:,0]) if uncertain else (None,None)
            row[h+'差下']=rnd(low);row[h+'差上']=rnd(high)
        for metric,idx in [('迟两分高减低',LATE),('全部55差均值',None)]:
            if not row['上档'] or not row['下档']:row[metric]=None;continue
            gaps=100*(y[u[:,j]].mean(0)-y[l[:,j]].mean(0))
            row[metric]=rnd(gaps.mean() if idx is None else gaps[idx])
        yield row


def run_stats(job,out):
    from 量价核算 import POINTS
    out.mkdir(exist_ok=False,parents=True)
    block=[];main=[];errors=[]
    for v in VENUES:
        for s in range(5):
            meta,y,x,bands=load(job/'window9',v,s)
            t=meta['时刻']
            for name,(a,b) in INTERVALS.items():
                for stage in (CUES,FORM):
                    choose=(t>=a)&(t<=b-LAG)&(meta['阶段']==stage)
                    groups=[(BOTH,choose)]
                    if name in MAIN:
                        for k in (*TYPES,EXT,TURN):
                            groups.append((k,choose&((meta['点类']==k)|(meta['分支']==k))))
                        if s==0:groups.extend((k,choose&(meta['点型']==k)) for k in POINTS)
                    for key,subset in groups:
                        if not subset.any():continue
                        g=dict(平台=v,偏移=s,分期=name,阶段=stage,分组=key)
                        z,trail=curve(y[subset],meta['方向bp'][subset],bands[subset])
                        main.append(g|z)
                        if name in MAIN:block.extend(g|r for r in trail)
                        errors.extend(g|q for q in estimates(t[subset],y[subset],x[subset],bands[subset],s==0 and name in MAIN and key==BOTH))
            print(v,s,len(main),flush=True)
    checks={(r['平台'],r['偏移'],r['分期'],r['阶段'],r['分组']):r for r in main}
    matched=0
    for r in read_csv(job/'relatives/相对强弱.csv'):
        if r['模型']!='D3' or r['分期'] not in MAIN:continue
        m=checks.get((r['平台'],int(r['偏移']),r['分期'],r['阶段'],r['分组']))
        if not m or m['同类高减低'] is None or not r['高减低']:continue
        assert abs(m['同类高减低']-float(r['高减低']))<1e-6
        matched+=1
    assert matched>=300
    summary=[r for r in main if not r['偏移'] and r['分组'] in (BOTH,TURN,EXT) and r['分期'] in MAIN]
    for label,part in [('区间分组',main),('逐分钟对照',block),('误差比较',errors),('主钟概览',summary)]:
        table(out/(label+'.csv'),part)
    dump(out/'核对.json',dict(版本='T9',周抽样=5000,随机种子=SEED,档差复核=matched,读数=len(errors),对照=len(block),
        程序=digest(Path(__file__)),文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('T9_PASS',len(main),len(block),len(errors),matched)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',type=Path)
    args=p.parse_args()
    run_stats(args.job,args.out or args.job/'windowperf')
