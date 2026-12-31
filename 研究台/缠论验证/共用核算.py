"""同一批发报，比较分起点拟合与共享过去普通量价。价格方向、分母和起讫时点均固定。"""
from __future__ import annotations
import json
from 取价敏感 import (Path,np,argparse,LAG,VENUES,COINS,INTERVALS,MAIN,CUES,FORM,TYPES,EXT,TURN,
                   BOTH,MAINCASE,LATE,CASES,SEED,stamp,week,zipped,dump,read_csv,digest,table)
from 共用量价 import MODELS
from 量价核算 import POINTS
from 双币核算 import interval,rnd


def read(job,v,s,folder,models=MODELS):
    root=job/folder
    hashes=json.loads((root/'核验.json').read_bytes())['文件']
    rows=[]
    for c in COINS:
        path=root/f'{v}-{s}-{c}-逐次.csv.gz'
        assert digest(path)==hashes[path.name]
        rows.extend(r for r in zipped(path) if r['顺向组合'])
    cols={k:np.array([r[k] for r in rows],dtype=np.int64 if k=='时刻' else str)
          for k in ('时刻','阶段','点型','点类','分支','币')}
    truth=np.frombuffer(''.join(r['顺向组合'] for r in rows).encode('ascii'),np.uint8).reshape(len(rows),len(CASES))==49
    x=np.asarray([[float(r[k] or 'nan') for k in models] for r in rows])
    band=np.asarray([[r[k+'档'] for k in models] for r in rows])
    assert np.all((band=='无')==(band[:,:1]=='无'))
    assert np.all(np.isfinite(x)==np.isfinite(x[:,:1]))
    return cols,truth,x,band


def compare(t,y,x,band,ci,models=MODELS):
    eligible=np.isfinite(x[:,0])
    p=np.clip(.5+np.where(np.isfinite(x),x,0)/2,.25,.75)
    t0=y[:,MAINCASE,None]
    sq=(p-t0)**2*eligible[:,None]
    u=band=='高';d=band=='低'
    z=np.column_stack((eligible,sq,u,d,u*t0,d*t0))
    def estimate(a):
        def div(v,n):return np.divide(v,n,where=n>0,out=np.full_like(v,np.nan))
        err,nu,nd,wu,wd=np.split(a[:,1:],5,axis=1)
        top=div(wu,nu)
        return div(err,a[:,:1]),top*100,(top-div(wd,nd))*100
    raw=estimate(z.sum(0,keepdims=True))
    weeks=week(t);weeks-=weeks.min()
    blocks=np.zeros((weeks.max()+1,z.shape[1]))
    np.add.at(blocks,weeks,z)
    if ci:
        times=np.random.default_rng(SEED).multinomial(len(blocks),np.full(len(blocks),1./len(blocks)),size=5000)
        boot=estimate(times@blocks)
    ym=np.array([stamp(a)[:7] for a in t])
    bucket=np.array([int(f[:4])*4+(int(f[5:])-1)//3 for f in ym])
    quarters=np.unique(bucket)
    idx=[(bucket==v)&eligible for v in quarters if np.any((bucket==v)&eligible)]
    for j,k in enumerate(models):
        h=u[:,j];l=d[:,j]
        out=dict(模型=k,满期=len(t),顺向=int(t0.sum()),有读数=int(eligible.sum()),上档=int(h.sum()),上顺=int(t0[h].sum()),
                 下档=int(l.sum()),下顺=int(t0[l].sum()),读数均值=rnd(100*p[eligible,j].mean()) if eligible.any() else None)
        for num,metric in enumerate(('Brier','上档率','高减低')):
            a=raw[num][0]
            out[metric]=rnd(a[j]);out[metric+'差']=rnd(a[j]-a[0])
            lower,upper=interval(boot[num][:,j]-boot[num][:,0]) if ci else (None,None)
            out[metric+'差下']=rnd(lower);out[metric+'差上']=rnd(upper)
        if h.any() and l.any():gap=100*(y[h].mean(0)-y[l].mean(0))
        else:gap=np.full(len(CASES),np.nan)
        out['迟两分高减低']=rnd(gap[LATE])
        out['全部55差均值']=rnd(gap.mean())
        out['有效季度']=len(idx)
        out['误差较小季']=sum(int(np.mean(sq[a,j]-sq[a,0])<0) for a in idx)
        both=[a for a in idx if np.any(a&h) and np.any(a&l)]
        out['可比季度']=len(both)
        out['正档差季']=sum(int(t0[a&h].mean()>t0[a&l].mean()) for a in both)
        out['上档过半季']=sum(int(t0[a&h].mean()>.5) for a in idx if np.any(a&h))
        out['有上档季']=sum(int(np.any(a&h)) for a in idx)
        out['上档保留']=int((h&u[:,0]).sum())
        out['新增上档顺']=int((h&~u[:,0]&t0[:,0]).sum())
        out['退出上档顺']=int((~h&u[:,0]&t0[:,0]).sum())
        yield out


def run(job,out,folder='pool10',models=MODELS):
    out.mkdir(exist_ok=False,parents=True)
    results=[]
    for v in VENUES:
        for s in range(5):
            m,y,x,bands=read(job,v,s,folder,models)
            t=m['时刻']
            for period,(start,end) in INTERVALS.items():
                for stage in (CUES,FORM):
                    take=(t>=start)&(t<=end-LAG)&(m['阶段']==stage)
                    groups={BOTH:take}
                    if period in MAIN:
                        for k in (*TYPES,TURN,EXT):
                            groups[k]=take&((m['点类']==k)|(m['分支']==k))
                        if s==0:
                            for k in POINTS:groups[k]=take&(m['点型']==k)
                            for c in COINS:groups[c]=take&(m['币']==c)
                    for label,sel in groups.items():
                        if not sel.any():continue
                        g=dict(平台=v,偏移=s,分期=period,阶段=stage,分组=label)
                        ci=s==0 and period in MAIN and label==BOTH
                        for row in compare(t[sel],y[sel],x[sel],bands[sel],ci,models):results.append(g|row)
            print(v,s,len(results),flush=True)
    def key(r):return tuple(str(r[k]) for k in ('平台','偏移','分期','阶段','分组','模型'))
    index={key(r):r for r in results}
    assert len(results)==len(index)
    verified=0
    for r in read_csv(job/'windowperf/误差比较.csv'):
        if r['模型'] not in models:continue
        actual=index[key(r)]
        for h,val in r.items():
            if h in actual and h not in ('平台','偏移','分期','阶段','分组','模型'):
                assert (actual[h] is None and val=='') or (val!='' and abs(actual[h]-float(val))<1.1e-8),(r,actual,h)
        verified+=1
    assert verified>=596
    table(out/'量价估计.csv',results)
    table(out/'主钟.csv',[r for r in results if not r['偏移'] and r['分组']==BOTH and r['分期'] in MAIN])
    dump(out/'核验.json',dict(模型=models,复核组数=verified,比较=len(results),周抽样=5000,种子=SEED,
        程序=digest(Path(__file__)),输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('POOL_MEASURE_PASS',len(results),verified)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',type=Path)
    a=p.parse_args()
    run(a.job,a.out or a.job/'poolperf')
