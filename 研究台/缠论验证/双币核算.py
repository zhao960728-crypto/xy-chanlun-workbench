"""对双币试验的密封读数按相同历史、相同信号做逐季比较。"""
from __future__ import annotations
import argparse,json
from collections import defaultdict
from pathlib import Path
import numpy as np
from 双币方向 import MODES,READS,quarters,COINS,VENUES,DAY,ms,stamp
from 量价核算 import (INTERVALS,MAIN,END,FORM,CUES,BOTH,EXT,TURN,TYPES,Q,HIT,LAG,week,ratio,match,events,
                         read_csv,zipped,write_gzip,digest,dump,table)
ALL=(*MODES,'五分')
SEED=41357


def join(job,venue,s,root):
    raw={}
    files=json.loads((root/'双币读数.json').read_bytes())['文件']
    for coin in COINS:
        name=f'{venue}-{s}-{coin}.csv.gz'
        assert digest(root/name)==files[name]
        old={r['记录']:r for r in zipped(job/'dense'/name)}
        for r in zipped(root/name):
            f=old.pop(r['记录'])
            assert all(r[k]==f[k] for k in ('币','记录','时刻','阶段','分支','点型'))
            assert all(bool(r[m])==bool(f['五分价格方向']) for m in MODES)
            r['五分']=f['五分价格方向']
            raw[coin,int(r['记录'])]=r
        assert not old
    return raw


def ranks(raw,until=END):
    # 本函数只能接触在历史上已经发出的读数和时点，不能接触处置与价格账。
    cells=defaultdict(list)
    result={}
    for key,r in raw.items():
        assert set(r)==set(READS)|set(ALL)|{'季度','截止','样本'}
        if int(r['时刻'])<=until:cells[r['币'],r['阶段'],r['点类']].append((key,r))
    for rows in cells.values():
        rows.sort(key=lambda e:int(e[1]['时刻']))
        times=np.array([int(r['时刻']) for _,r in rows])
        scores=np.array([[float(r[m]) if r[m] else np.nan for m in ALL] for _,r in rows])
        active=np.isfinite(scores[:,0])
        for start,end,_ in quarters(until):
            pick=np.flatnonzero((times>=start)&(times<end))
            if not len(pick):continue
            lo=ms(str(int(stamp(start)[:4])-2)+stamp(start)[4:10])
            prior=np.flatnonzero((times>=lo)&(times+DAY+LAG<start)&active)
            n=len(prior)
            if n:assert times[prior[-1]]+DAY+LAG<start
            if n>=60:
                low,high=np.quantile(scores[prior],[1/3,2/3],axis=0)
            for i in pick:
                k,d=rows[i]
                if active[i]:assert int(d['截止'])+DAY+LAG<start==int(d['季度'])
                tags=['无']*len(ALL) if n<60 or not active[i] else np.where(scores[i]>high,'高',np.where(scores[i]<low,'低','中')).tolist()
                result[k]=dict(币=k[0],记录=k[1],时刻=d['时刻'],阶段=d['阶段'],点类=d['点类'],季度=start,同类数=n,
                    末次=int(times[prior[-1]]) if n else None,**dict(zip(ALL,tags)))
    return result


def interval(x):
    valid=x[np.isfinite(x)]
    if len(valid)<4750:return (None,None)
    return tuple(float(v) for v in np.quantile(valid,[.025,.975]))


def div(x,n):
    return np.divide(x,n,out=np.full(np.shape(x),np.nan,dtype=float),where=n>0)


def rnd(x):return round(float(x),9) if x is not None and np.isfinite(x) else None


def estimate(items,stage,raw,tags,mask,bootstrap):
    # 按相同周权重重抽方向、误差及高档条件率，低高分母独立重算。
    accounting=Q if stage==CUES else FORM
    seq=[e for e in items if mask(e)]
    t=np.array([e.when for e in seq],dtype=np.int64)
    y=np.array([int(e.bills[accounting]['顺向']) for e in seq],dtype=float)
    late=np.array([int(e.bills[accounting]['迟两分等长']) for e in seq],dtype=float)
    for e in seq:
        assert int(raw[e.key]['时刻'])==e.when and e.row['编号']==raw[e.key]['编号']
    X=np.array([[float(raw[e.key][m]) if raw[e.key][m] else np.nan for m in ALL] for e in seq])
    B=np.array([[tags[e.key][m] for m in ALL] for e in seq])
    U=(B=='高');L=(B=='低')
    assert np.array_equal(B=='无',np.broadcast_to((B[:,0]=='无')[:,None],B.shape))
    good=np.isfinite(X).all(axis=1)
    loss=(np.clip(.5+np.where(np.isfinite(X),X,0.)/2,.25,.75)-y[:,None])**2
    a=np.column_stack((good,loss*good[:,None],U,L,U*y[:,None],L*y[:,None],U*late[:,None],L*late[:,None]))
    def stat(b):
        score,h,l,up,down,ul,ll=np.split(b[:,1:],7,axis=1)
        rates=div(up,h)
        return div(score,b[:,:1]),100*rates,100*(rates-div(down,l)),100*(div(ul,h)-div(ll,l))
    totals=stat(a.sum(axis=0,keepdims=True))
    if bootstrap:
        g=week(t);g-=g.min()
        x=np.zeros((g.max()+1,a.shape[1]))
        np.add.at(x,g,a)
        w=np.random.default_rng(SEED).multinomial(len(x),np.ones(len(x))/len(x),size=5000)
        sims=stat(w@x)
    for j,m in enumerate(ALL):
        row=dict(模型=m,满期=len(seq),有读数=int(good.sum()),上档=int(U[:,j].sum()),上顺=int(y[U[:,j]].sum()),
            下档=int(L[:,j].sum()),下顺=int(y[L[:,j]].sum()),上档占比=ratio(U[:,j].sum(),len(seq)))
        for label,idx in [('误差',0),('上档率',1),('高减低',2),('迟两分差',3)]:
            actual=totals[idx][0]
            row[label]=rnd(actual[j])
            for cmp in (0,4) if idx==0 else (0,):
                col=label+'相对'+ALL[cmp]
                row[col]=rnd(actual[j]-actual[cmp])
                lo,hi=interval(sims[idx][:,j]-sims[idx][:,cmp]) if bootstrap else (None,None)
                row[col+'下']=rnd(lo);row[col+'上']=rnd(hi)
        yield row


def run(job,out,scores=None):
    root=scores or job/'pairscore'
    out.mkdir(parents=True,exist_ok=False)
    cuts=[];results=[];checks=[];joint=[]
    for venue in VENUES:
        for s in range(5):
            meta=dict(平台=venue,偏移=s)
            raw=join(job,venue,s,root)
            tags=ranks(raw)
            assert len(raw)==len(tags)
            if s in (0,4):
                for stop in (ms('2024-04-30'),ms('2026-09-01')):
                    short=ranks({k:r for k,r in raw.items() if int(r['时刻'])<=stop},stop)
                    assert short=={k:v for k,v in tags.items() if int(v['时刻'])<=stop}
                    cuts.append(dict(**meta,截止=stop,记录=len(short)))
            previous=list(zipped(job/'relatives'/f'{venue}-{s}-同类.csv.gz'))
            for r in previous:
                a=tags[r['币'],int(r['记录'])]
                assert a['D2']==r['D3档'] and a['五分']==r['五分同类档'] and a['时刻']==r['时刻']
            assert len(previous)==len(tags)
            name=f'{venue}-{s}-位置.csv.gz'
            write_gzip(out/name,sorted(tags.values(),key=lambda r:(int(r['时刻']),r['币'],r['记录'])))
            checks.append(dict(**meta,事件=len(tags),文件=name,指纹=digest(out/name)))
            # 读数和档位固定后才加载原始计价。
            book=events(job/'samples',venue,s)
            for period,(a,b) in INTERVALS.items():
                if s and period not in MAIN:continue
                form={e.identity for e in book[FORM] if a<=e.when<b}
                for stage,seq in book.items():
                    src=[e for e in seq if a<=e.when<b]
                    labels=dict(**meta,分期=period,阶段=stage)
                    for group in ((BOTH,*TYPES,EXT,TURN) if stage==CUES else (BOTH,*TYPES)):
                        if group!=BOTH and period not in MAIN:continue
                        take=[e for e in src if group in (BOTH,e.family,e.branch)]
                        if not any(e.when<=b-LAG for e in take):continue
                        batch=estimate(take,stage,raw,tags,lambda e:e.when<=b-LAG,
                                    not s and group==BOTH and period in MAIN)
                        results.extend(dict(**labels,分组=group,**r) for r in batch)
                    for m in ALL:
                        entries=[e for e in src if tags[e.key][m]=='高' and float(raw[e.key][m])>0]
                        group=[e for e in entries if e.when<=b-LAG]
                        den=sum(e.when<=b-LAG for e in src)
                        p=Q if stage==CUES else FORM
                        up=sum(int(e.bills[p]['顺向']) for e in group)
                        cov=sum(match(e,e.bills[p]) in form for e in entries) if stage==CUES else None
                        joint.append(dict(**labels,模型=m,满期=den,子组=len(group),占比=ratio(len(group),den),
                             顺向=up,顺向率=ratio(up,len(group)),提前覆盖=cov,正式总数=len(form),
                             覆盖贡献=ratio(cov,len(form)) if cov is not None else None))
            print(venue,s,len(tags),flush=True)
    for tag,seq in [('双币完整',results),('正值上档',joint),('分档核验',checks),('分档截断',cuts),
         ('双币摘要',[r for r in results if r['分组']==BOTH and r['偏移']==0 and r['分期'] in MAIN])]:
        table(out/(tag+'.csv'),seq)
    assert sum(r['事件'] for r in checks)==226607 and len(cuts)==8
    dump(out/'验收.json',dict(程序=digest(Path(__file__)),读数=digest(root/'双币读数.json'),
        原分档重现=226607,周抽样=5000,种子=SEED,输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('C4_SCORE_PASS',len(results),len(joint),len(cuts),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('job',type=Path)
    cli.add_argument('--out',type=Path)
    cli.add_argument('--scores',type=Path)
    args=cli.parse_args()
    run(args.job,args.out or args.job/'pairperf',args.scores)
