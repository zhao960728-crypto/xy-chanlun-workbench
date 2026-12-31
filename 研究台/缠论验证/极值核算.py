"""R7 与 D2 的同批逐点配对比较。方向与结构账在决策完成后才载入。"""
from __future__ import annotations
from 极值量价 import *
from 量价核算 import events,EXT,match,POINTS
from 双币核算 import rnd,interval


def metrics(data,sel,uncertainty):
    t,y,u,v,tag=data
    t,y,u,v,tag=[q[sel] for q in (t,y,u,v,tag)]
    known=np.isfinite(v)
    assert np.array_equal(known,np.repeat(known[:,:1],len(MODES),axis=1))
    p=np.clip(.5+np.where(known,v,0)/2,.25,.75)
    loss=(p-y[:,None])**2
    up=tag=='高';bottom=tag=='低'
    assert np.array_equal(tag=='无',np.repeat(tag[:,:1]=='无',len(MODES),axis=1))
    a=np.column_stack((known[:,0],loss*known,up,bottom,up*y[:,None],bottom*y[:,None],up*u[:,None],bottom*u[:,None]))
    def values(b):
        def rat(x,n):
            return np.divide(x,n,out=np.full_like(x,np.nan),where=n>0)
        ll,h,l,w,q,hl,ql=np.split(b[:,1:],7,axis=1)
        return rat(ll,b[:,:1]),100*rat(w,h),100*(rat(w,h)-rat(q,l)),100*(rat(hl,h)-rat(ql,l))
    point=values(a.sum(0,keepdims=True))
    if uncertainty:
        grp=week(t);grp-=grp.min()
        x=np.zeros((grp.max()+1,a.shape[1]))
        np.add.at(x,grp,a)
        rng=np.random.default_rng(SEED)
        w=rng.multinomial(len(x),np.ones(len(x))/len(x),size=5000)
        boots=values(w@x)
    for j,m in enumerate(MODES):
        row=dict(模型=m,样本=len(t),有读数=int(known[:,j].sum()),顺向=int(y.sum()),原顺向率=ratio(y.sum(),len(t)),
            上档=int(up[:,j].sum()),上顺=int(y[up[:,j]].sum()),下档=int(bottom[:,j].sum()),下顺=int(y[bottom[:,j]].sum()))
        for k,name in enumerate(('Brier','上档率','高减低','迟两分高减低')):
            actual=point[k][0]
            row[name]=rnd(actual[j]);row[name+'较D2']=rnd(actual[j]-actual[0])
            row[name+'较前层']=rnd(actual[j]-actual[max(j-1,0)])
            low,high=interval(boots[k][:,j]-boots[k][:,0]) if uncertainty else (None,None)
            row[name+'下']=rnd(low);row[name+'上']=rnd(high)
        yield row


def run_stats(job,out):
    out.mkdir(parents=True,exist_ok=False)
    root=job/'anchored'
    files=json.loads((root/'量价复核.json').read_bytes())['输出']
    result=[];clock=[]
    for v in VENUES:
        for s in range(5):
            name=f'{v}-{s}-逐笔.csv.gz'
            assert digest(root/name)==files[name]
            raw={(r['币'],int(r['记录'])):r for r in zipped(root/name)}
            book=events(job/'samples',v,s)
            assert len(raw)==sum(map(len,book.values()))
            for phase,seq in book.items():
                plan=Q if phase==CUES else FORM
                for e in seq:
                    d=raw[e.key]
                    assert all(d[k]==e.row[k] for k in FIRST)
                t=np.array([e.when for e in seq])
                family=np.array([e.family for e in seq]);branch=np.array([e.branch for e in seq])
                kind=np.array([e.point for e in seq])
                y=np.array([int(e.bills[plan]['顺向'] or -1) for e in seq])
                late=np.array([int(e.bills[plan]['迟两分等长'] or -1) for e in seq])
                z=np.array([[float(raw[e.key][k] or 'nan') for k in MODES] for e in seq])
                bands=np.array([[raw[e.key][k+'档'] for k in MODES] for e in seq])
                data=t,y,late,z,bands
                for period,(a,b) in INTERVALS.items():
                    valid=(t>=a)&(t<=b-LAG)
                    assert min(y[valid].min(),late[valid].min())>=0
                    sub=dict(平台=v,偏移=s,阶段=phase,分期=period)
                    groups=[(BOTH,valid)]
                    if period in MAIN:
                        groups.extend((k,valid&(family==k)) for k in TYPES)
                        if phase==CUES:groups.extend((k,valid&(branch==k)) for k in (TURN,EXT))
                        if not s:groups.extend((k,valid&(kind==k)) for k in POINTS)
                    for k,mask in groups:
                        if mask.any():
                            result.extend(sub|dict(分组=k)|r for r in metrics(data,mask,not s and k==BOTH and period in MAIN))
                    formal={e.identity for e in book[FORM] if a<=e.when<b}
                    for j,m in enumerate(MODES):
                        votes=(z[:,j]>0)&(bands[:,j]=='高')
                        ids=np.flatnonzero(valid&votes)
                        covered=sum(match(seq[i],seq[i].bills[plan]) in formal for i in np.flatnonzero((t>=a)&(t<b)&votes)) if phase==CUES else None
                        clock.append(sub|dict(模型=m,总数=int(valid.sum()),上档且正=len(ids),顺向=int(y[ids].sum()),
                            顺向率=ratio(y[ids].sum(),len(ids)),覆盖=covered,正式=len(formal)))
            print(v,s,len(raw),flush=True)
    for f,r in [('比较',result),('上档且正',clock),('主表',[z for z in result if not z['偏移'] and z['分期'] in MAIN and z['分组']==BOTH])]:
        table(out/(f+'.csv'),r)
    dump(out/'核算.json',dict(版本='R7',抽样=5000,种子=SEED,比较=len(result),文件=digest(Path(__file__)),
      输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('ANCHOR_STATS_PASS',len(result),len(clock))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('job',type=Path)
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    run_stats(args.job,args.out or args.job/'anchorperf')
