"""D8 配对。只读取已冻结的发报决策和首报账，等额对照仅用于事后归因。"""
from __future__ import annotations
from 临收方向 import *
from 量价核算 import INTERVALS,MAIN,BOTH,TYPES,POINTS,week,ratio,HIT,read_csv,num
from 双币核算 import interval,rnd
SEED=81026
FAMILY={p:k for k in TYPES for p in POINTS if p.startswith(k if k=='类二' else k[0])}


def load(job,folder,v,s):
    root=job/'nearclose'
    check=json.loads((root/'发报核对.json').read_bytes())['输出']
    rows=[];formal={};q0=set()
    for c in COINS:
        name=f'{v}-{s}-{c}-发报.csv.gz'
        assert digest(root/name)==check[name]
        src={r['序号']:r for r in read(folder,v,s,c,'处置')}
        original={r['序号']:r for r in read(folder,v,s,c,'首报')}
        assert len(src)==len(original)
        for f in read(folder,v,s,c,'正式'):
            k=(c,f['编号'],f['跟随'],f['极值时'],f['极值价'],int(f['时间']))
            assert k not in formal
            formal[k]=f['点型']
        for r in zipped(root/name):
            a=original[r['序号']];b=src[r['序号']]
            assert all(r[k]==a[k] for k in r.keys()&a.keys())
            assert int(r[Q])==int(bool(int(a['方案位'])&1)) and int(r[S])==int(bool(int(a['方案位'])&4))
            r.update(b)
            r['id']=(c,r['编号'],r['跟随'])
            if int(r[Q]):
                assert r['id'] not in q0
                q0.add(r['id'])
            t=int(r['时间'])
            r['at']=t
            r['end']=int(r['处置时'] or 0)
            if r['处置']==HIT:
                k=(c,r['编号'],r['跟随'],r['极值时'],r['极值价'],r['end'])
                assert formal[k]==r['点型'] and 0<r['end']-t==M*int(r['提前'])<=LAG
                r['key']=k
            else:r['key']=None
            if t<=END-LAG:
                assert r['顺向'] in ('0','1') and r['迟两分等长'] in ('0','1')
                side=1 if r['点型'].endswith('买') else -1
                assert int((float(r['终点'])-float(r['次开']))*side>0)==int(r['顺向'])
            rows.append(r)
    for m in PLANS:
        keys=[r['id'] for r in rows if int(r[m])]
        assert len(set(keys))==len(keys) and q0.issubset(keys)
        for r in rows:r['Q存在']=int(r['id'] in q0)
    assert len(q0)==len({r['id'] for r in rows if int(r[Q])})
    return sorted(rows,key=lambda r:r['at']),formal


def paired(source,a,b):
    seq=[r for r in source if a<=r['at']<=b-LAG]
    t=np.array([r['at'] for r in seq])
    g=week(t);g-=g.min()
    x=np.zeros((g.max()+1,len(PLANS)*3))
    active=np.array([[int(r[k]) for k in PLANS] for r in seq],dtype=float)
    y=np.array([int(r['顺向']) for r in seq])
    aux=np.array([r['动作']==ADD for r in seq])
    np.add.at(x,g,np.column_stack((active,y[:,None]*active,aux[:,None]*active)))
    w=np.random.default_rng(SEED).multinomial(len(x),np.ones(len(x))/len(x),size=5000)
    total=w@x
    n,wins,add=np.split(np.vstack((x.sum(0),total)),3,axis=1)
    for j,name in enumerate(PLANS[2:],2):
        p=np.divide(add[:,j],add[:,1],out=np.zeros(len(n)),where=add[:,1]>0)
        same=(wins[:,0]+p*(wins[:,1]-wins[:,0]))/(n[:,0]+p*(n[:,1]-n[:,0]))
        row=dict(方案=name,补报期望占比=rnd(p[0]*100),等量预期顺向率=rnd(same[0]*100))
        for k,m in ((Q,wins[:,0]/n[:,0]),('等量补报',same)):
            d=100*(wins[:,j]/n[:,j]-m)
            lo,hi=interval(d[1:])
            row['较'+k]=rnd(d[0]);row[k+'差下']=rnd(lo);row[k+'差上']=rnd(hi)
        yield row


def count(src,fs,a,b):
    common={k for k in fs if a+LAG<=k[-1]<b-LAG}
    original=None
    for plan in PLANS:
        q=[r for r in src if int(r[plan])]
        due=[r for r in q if r['at']<=b-LAG]
        m=len(due)
        new=[r for r in due if r['动作']==ADD]
        n=len(new)
        matches=[r for r in q if r['key'] is not None and r['end']<b]
        keys={r['key'] for r in matches}
        assert len(keys)==len(matches) and keys.issubset(fs)
        hit=sum(r['key'] is not None for r in due)
        ok=sum(int(r['顺向']) for r in due)
        add=sum(int(r['顺向']) for r in new)
        def due_sum(data,key):return sum(int(r[key]) for r in data)
        if plan==Q:original=keys
        assert original is not None
        row=dict(方案=plan,满期=m,顺向=ok,顺向率=ratio(ok,m),命中=hit,确认率=ratio(hit,m),
            迟两分同止率=ratio(due_sum(due,'迟两分同止'),m),迟两分等长=due_sum(due,'迟两分等长'),
            迟两分等长率=ratio(due_sum(due,'迟两分等长'),m),正式点=len(fs),提前覆盖=len(keys),
            覆盖率=ratio(len(keys),len(fs)),全体平均早分钟=num(due_sum(matches,'提前'),len(fs)),
            新增覆盖=len(keys-original),丢失覆盖=len(original-keys),共同正式=len(common),临收=n,无原Q=n-due_sum(new,'Q存在'),
            取代原Q=due_sum(new,'Q存在'),临收命中=sum(r['key'] is not None for r in new),
            临收顺=add,临收顺向率=ratio(add,n),临收迟两分顺=due_sum(new,'迟两分等长'))
        for k in (1,5,10):
            prefix=f'早{k}分'
            early=[r for r in matches if r['key'] in common and int(r['提前'])>=k]
            row[prefix]=len(early)
            row[prefix+'且顺']=due_sum(early,'顺向')
            row[prefix+'全段']=sum(int(r['提前'])>=k for r in matches)
        yield row


def run_stats(job,folder,out):
    out.mkdir(parents=True,exist_ok=False)
    ref={(r['平台'],int(r['偏移']),r['分期']):r for r in read_csv(job/'perf2/整体时钟.csv') if r['方案']==Q and r['分组']==BOTH}
    cmp=[];rows=[];hits=0
    for v in VENUES:
        for s in range(5):
            raw,formal=load(job,folder,v,s)
            meta=dict(平台=v,偏移=s)
            for period,(a,b) in INTERVALS.items():
                scope=meta|dict(分期=period)
                src=[r for r in raw if a<=r['at']<b]
                official={k:p for k,p in formal.items() if a<=k[-1]<b}
                groups=[BOTH]
                if period in MAIN:
                    groups.extend(TYPES)
                    if not s:
                        groups.extend((*POINTS,*COINS))
                        cmp.extend(scope|z for z in paired(raw,a,b))
                for tag in groups:
                    part=[r for r in src if tag in (BOTH,r['币'],r['点型'],FAMILY[r['点型']])]
                    fs={k for k,p in official.items() if tag in (BOTH,k[0],p,FAMILY[p])}
                    for z in count(part,fs,a,b):
                        rows.append(scope|dict(分组=tag)|z)
                        if z['方案']==Q and tag==BOTH:
                            x=ref.pop((v,s,period))
                            for k in ('满期','顺向','命中','迟两分等长','正式点','提前覆盖','全体平均早分钟','共同正式','早1分','早5分','早10分','早10分且顺'):
                                assert float(x[k])==float(z[k]),(scope,k,x[k],z[k])
                            hits+=1
            print(v,s,hits,flush=True)
    assert not ref and hits==100
    for name,arr in [('逐组',rows),('整周复核',cmp),('主结果',[r for r in rows if not r['偏移'] and r['分期'] in MAIN and r['分组']==BOTH])]:
        table(out/(name+'.csv'),arr)
    dump(out/'试算核对.json',dict(版本='D8',窗口=hits,核算=len(rows),周重抽=5000,种子=SEED,程序=digest(Path(__file__)),
        输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('D8_PERF_PASS',len(rows),len(cmp),hits)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path)
    p.add_argument('--folder',type=Path)
    p.add_argument('--out',type=Path)
    a=p.parse_args()
    run_stats(a.job,a.folder or a.job/'lastminute/回放/clock',a.out or a.job/'nearperf')
