"""V1。只在原延伸的合法分钟时点选择继续等待或发报。已结算路径与实时可读状态分离。"""
from __future__ import annotations
import argparse,csv,gzip,json
from collections import defaultdict
from dataclasses import dataclass,field
from pathlib import Path
from decimal import Decimal
import numpy as np
from 分型样本 import (M,W,LAG,END,COINS,TURN,EXT,FORMAL,read_csv,cue,frame,ms,
    spans,stamp,settle,table,digest,dump,ratio,avg)
from 分型协同 import current,make_key
from 分型接续 import Q,D1,F,side_reg,write_gzip,CHECK
from 分钟估计 import files,load_ticks,CUTOFF,WEEK
from 分钟择时 import R,Alert,Mark,summary,compare

V='V1'
CONSTANT='只看分钟'
CONFIG={V:(.003,True),CONSTANT:(.003,False),'不计时间':(0.,True),'双倍时间':(.006,True)}
REF=(Q,D1,F,R)
CAP=15
RETRY=360
SAFE=(RETRY+240)*M
START=ms('2021-01-04')
BATCH=13*WEEK
WARM=500
WINDOW=104*WEEK
FIXED=[f'定时{i:02}' for i in range(CAP+1)]


@dataclass(slots=True)
class Pathway:
    source:object
    quote:tuple
    last:int
    atr:float
    clearance:float
    active:bool=True
    options:list=field(default_factory=list)
    forced:object=None


@dataclass(slots=True)
class State:
    t:int
    origin:object
    when:int
    action:str
    x:object


@dataclass(slots=True)
class Score:
    mark:Mark
    fixed:bool
    rolling:bool
    delay:int
    def utility(self):
        assert self.mark.bp is not None
        return (int(self.mark.bp>0)+int(self.fixed)+int(self.rolling))/3+int(self.mark.hit)


def state_vector(history,p,wait):
    """history 的末行就是所决策的已收分钟。未传入处置、后续分钟和未来状态。"""
    c=p.source
    a=p.atr
    s=c.side
    assert int(history[-1,0])+M==c.at+wait*M
    assert a>0
    z=0 if c.z is None else c.z*s
    _,o,h,l,cl,vol=history.T
    now=cl[-1]
    peak=history[-wait-1:,2].max() if s>0 else history[-wait-1:,3].min()
    adverse=(peak-now)*s/a
    loc=((2*now-h[-1]-l[-1])/(h[-1]-l[-1]))*s if h[-1]>l[-1] else 0
    delta=lambda n:(now-cl[-1-n])*s/a
    mean=vol[-61:-1].mean()
    volume=np.log1p(vol[-1]/mean)-np.log(2) if mean>0 else 0.
    features=[1.,float(c.family=='一类'),float(c.family=='二类'),float(c.family=='类二'),
        float(z>=1),float(z<=-1),z,s,float(c.coin=='ETH'),s*(c.close-c.price)/a-2.5,
        p.clearance/a,np.log(1e4*a/c.close)-3.,
        s*(now-c.close)/a,adverse,delta(1),delta(3),delta(5),delta(15),
        loc,(h[-1]-max(now,o[-1]))/a,(min(now,o[-1])-l[-1])/a,volume,
        adverse*z,delta(1)*z,delta(3)*z,delta(3)*loc,delta(1)*volume]
    return np.clip(features,-4.,4.)


def available(src,five,ticks,coin,stop):
    assert int(ticks[-1,0])+M==stop and int(five[-1,0])+W==stop
    first=int(ticks[0,0])
    paths={}
    for n,row in enumerate(read_csv(src/(coin+'.csv'))):
        clock=int(row['at'])
        if clock>stop:break
        assert n==int(row['seq']) and int(row['seen'])<=clock
        k=coin,row['id'],int(row['follow'])
        if row['firstQuick']=='1':
            assert k not in paths and row['eligible']=='1'
            c=cue(coin,five,row,EXT if row['selected']=='1' else TURN)
            paths[k]=p=Pathway(c,current(row),clock,float(row['atr']),float(row['clearance'] or 0.))
        elif k in paths:
            p=paths[k]
            if p.forced or clock-p.source.at>RETRY*M:continue
            p.active=p.active and clock==p.last+W and current(row)==p.quote and row['eligible']=='1'
            p.last=clock
            if not p.active and row['quick']!='1':continue
            c=cue(coin,five,row,p.source.branch)
        else:continue
        step=(clock-p.source.at)//M
        assert 0<=step<=RETRY and clock%W==0
        reason=('原生分型' if p.source.branch==TURN else
                '重新达标' if not p.active else '延伸后分型' if row['opposite']=='1' else
                '到期' if step>=CAP else '')
        if reason:
            p.forced=State(step,c,clock,reason,None)
            continue
        assert p.source.branch==EXT and p.active
        start=(clock-first)//M-1
        for j in range(5):
            i=start+j
            if i>=len(ticks):break
            t=int(ticks[i,0])+M
            assert t==clock+j*M and t<=stop
            if j:
                extreme=ticks[i,3 if c.side>0 else 2]
                if (extreme-c.price)*c.side<=0:break
            assert 0<=step+j<CAP
            x=state_vector(ticks[max(0,i-60):i+1],p,step+j)
            assert np.isfinite(x).all()
            p.options.append(State(step+j,c,t,'按时判断',x))
    assert all(v.source.branch==TURN or v.options and v.options[0].t==0 for v in paths.values())
    return paths


def outcomes(src,coin,stop):
    status={}
    for v in read_csv(src/(coin+'_outcomes.csv')):
        at=int(v['at'])
        if at>stop:break
        res=int(v['resolved']) if v['resolved'] else None
        if res is not None and res>stop:
            status[int(v['seq'])]=('待确认',None)
        else:
            status[int(v['seq'])]=v['status'],res
    return status


def price(event,raw,answer,opening):
    """仅在历史训练或统一结算阶段使用。"""
    t=event.when
    c=event.origin
    status,res=answer[c.seq]
    assert c.at<=t<c.at+W
    assert res is None or t<res<=t+LAG
    j=(t-int(raw[0,0]))//M
    op=finish=bp=None
    fixed=rolling=False
    if j+30<=len(raw):
        assert t==raw[j,0] and raw[j+29,0]+M==t+30*M
        op=float(raw[j,1]);finish=float(raw[j+29,4])
        bp=c.side*10000*(finish-op)/op
        if j+32<=len(raw):
            late=raw[j+2,1]
            fixed=bool(c.side*(finish-late)>0)
            rolling=bool(c.side*(raw[j+31,4]-late)>0)
    record=Mark(c,Alert(c.seq,t,event.action),status,res,op,finish,bp)
    return Score(record,fixed,rolling,(t-opening)//M)


def settle_paths(paths,raw,answer):
    labels={}
    for k,p in paths.items():
        for e in p.options+([p.forced] if p.forced else []):
            labels[k,e.t]=price(e,raw,answer,p.source.at)
    return labels


def examples(paths,labels):
    order=sorted((k for k,p in paths.items() if p.source.branch==EXT),key=lambda k:(paths[k].source.at,k))
    n=len(order)
    width=next(p.options[0].x.size for p in paths.values() if p.source.branch==EXT)
    raw=np.zeros((n,CAP,width))
    mask=np.zeros((n,CAP),bool)
    utility=np.zeros((n,CAP+1))
    minutes=np.zeros((n,CAP+1))
    dates=np.empty(n,np.int64)
    for i,k in enumerate(order):
        p=paths[k]
        dates[i]=p.source.at
        for e in p.options:
            label=labels[k,e.t]
            raw[i,e.t]=e.x
            mask[i,e.t]=True
            if label.mark.bp is not None:
                utility[i,e.t]=label.utility()
                minutes[i,e.t]=e.t
        if p.forced is not None:
            label=labels[k,p.forced.t]
            if label.mark.bp is not None:
                utility[i,-1]=label.utility()
                minutes[i,-1]=p.forced.t
    return dates,raw,mask,utility,minutes


def fit(batch,mode):
    dates,x,mask,u,mins=batch
    cost,features=CONFIG[mode]
    payoff=u-cost*mins
    best=payoff[:,-1].copy()
    beta=np.zeros((CAP,x.shape[-1]))
    for t in range(CAP-1,-1,-1):
        ids=mask[:,t]
        a=x[ids,t]
        n=len(a)
        if not n:continue
        y=best[ids]-payoff[ids,t]
        if features and n>=80:
            c=a.T@a
            c.flat[::len(c)+1]+=.1*n
            c[0,0]=n
            beta[t]=np.linalg.solve(c,a.T@y)
        else:
            beta[t,0]=y.mean()
        idx=np.flatnonzero(ids)[a@beta[t]<=0]
        best[idx]=payoff[idx,t]
    assert np.isfinite(beta).all()
    return beta


def estimate(dataset,end):
    times=dataset[0]
    models={}
    log=[]
    for day in range(START,end+1,BATCH):
        low=int(np.searchsorted(times,day-WINDOW))
        high=int(np.searchsorted(times,day-SAFE))
        if high-low<WARM:continue
        batch=[part[low:high] for part in dataset]
        assert batch[0][0]>=day-WINDOW and batch[0][-1]+SAFE<day
        models[day]={s:fit(batch,s) for s in CONFIG}
        log.append(dict(生效=stamp(day),最早延伸=stamp(int(batch[0][0])),最晚延伸=stamp(int(batch[0][-1])),
                    最晚完整=stamp(int(batch[0][-1]+SAFE)),延伸数=high-low,分钟状态数=int(batch[2].sum()),
                    最少分钟组=int(batch[2].sum(axis=0).min()),维数=batch[1].shape[2],
                    主系数=digest_array(models[day][V])))
    return models,log


def digest_array(a):
    import hashlib
    return hashlib.sha256(a.tobytes()).hexdigest()


def choose(p,weights):
    # 依次取第一个同意立即发报的合法收盘。不看后续有没有分型、改版或价格结果。
    for e in p.options:
        if weights is None:
            return e,None,'未预热'
        estimate=float(e.x@weights[e.t])
        if estimate<=0:
            return e,estimate,'立即发出' if e.t==0 else '停止等待'
    return p.forced,None,p.forced.action if p.forced else '未发'


def decisions(paths,models,include_fixed):
    chosen={s:{} for s in CONFIG}
    if include_fixed:chosen.update({s:{} for s in FIXED})
    audit=[]
    for k,p in paths.items():
        day=START+((p.source.at-START)//BATCH)*BATCH
        assert day<=p.source.at<day+BATCH
        use=models.get(day,{})
        for code in CONFIG:
            e,value,why=choose(p,use.get(code))
            if e is not None:chosen[code][k]=e.t
            if include_fixed:
                audit.append(dict(币=k[0],编号=k[1],跟随=k[2],方案=code,点型=p.source.point,
                    行情=p.source.state,有向=side_reg(p.source),原分支=p.source.branch,
                    原报=p.source.at,原版=p.source.version,生效=day if use and p.options else None,
                    决定=why,估计=value,发报=e.when if e else None,等待=e.t if e else None,
                    主收盘=e.origin.at if e else None,发报版=e.origin.version if e else None))
        if include_fixed:
            for t,code in enumerate(FIXED):
                e=next((v for v in p.options if v.t>=t),p.forced)
                if e is not None:chosen[code][k]=e.t
    return chosen,audit

def benchmark(calc):
    output=defaultdict(dict)
    cfg=json.loads((calc/'指纹.json').read_bytes())
    assert all(digest(calc/k)==v for k,v in cfg['输出'].items())
    with gzip.open(calc/'逐次.csv.gz','rt',encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            mode=r['方案']
            if mode not in REF or not r['发报毫秒']:continue
            k=(r['币'],r['编号'],int(r['跟随']))
            t=int(r['主收盘毫秒'])
            output[k[0]][(k,t,mode)]=r
    return output


def recover(refs,coin,src,five,raw,answer,paths,all_scores):
    """只在新方案的可选时点建立后才取已冻结参照的真实发报。"""
    rows=refs[coin]
    for r in read_csv(src/(coin+'.csv')):
        k=(coin,r['id'],int(r['follow']))
        if k not in paths:continue
        t=int(r['at'])
        for label in REF:
            ref=rows.get((k,t,label))
            if ref is None:continue
            p=paths[k]
            c=cue(coin,five,r,p.source.branch)
            at=int(ref['发报毫秒'])
            assert p.source.at==int(ref['原毫秒']) and c.version==int(ref['版本'])
            assert c.price==float(ref['极值价']) and c.extreme==int(ref['极值毫秒'])
            item=price(State((at-p.source.at)//M,c,at,ref['动作'],None),raw,answer,p.source.at)
            assert item.mark.outcome==ref['处置'] and item.mark.resolution==(int(ref['处置毫秒']) if ref['处置毫秒'] else None)
            if item.mark.bp is not None:
                assert abs(item.mark.bp-float(ref['方向bp']))<1e-8
            assert k not in all_scores[label]
            all_scores[label][k]=item
    assert sum(len([k for k in all_scores[s] if k[0]==coin]) for s in REF)==len(rows)


def load(prior,cache,job,venue,stop,refs=None):
    first=ms('2020-01-01' if venue=='OKX' else '2020-09-01')
    if venue=='OKX':
        src=prices=job/'x1/phase/OKX/0'
    else:
        src=job/'stream'/venue;prices=prior/('long-'+venue)
    paths={};labels={};strict=[];reference={s:{} for s in REF}
    for coin in COINS:
        tick=load_ticks(files(cache,venue,coin),first,stop)
        five=frame(prices/(coin+'_bars.csv'))[:len(tick)//5].copy()
        assert np.array_equal(tick[::5,1],five[:,1]) and np.array_equal(tick[4::5,4],five[:,4])
        book=available(src,five,tick,coin,stop)
        solved=outcomes(src,coin,stop)
        labels.update(settle_paths(book,tick,solved))
        if refs is not None:
            recover(refs,coin,src,five,tick,solved,book,reference)
            strict.extend(settle(cue(coin,five,r,FORMAL),five) for r in read_csv(src/(coin+'_formal.csv')))
        paths.update(book)
        print('状态',venue,coin,stamp(stop),len(book),sum(len(p.options) for p in book.values()),flush=True)
        del tick,five,solved
    return paths,labels,strict,reference


def feeds(prior,cache,job,venue,stop,refs=None):
    paths,labels,strict,full=load(prior,cache,job,venue,stop,refs)
    models,log=estimate(examples(paths,labels),stop)
    ids,audit=decisions(paths,models,refs is not None)
    if refs is None:
        return ids,log,models
    for code,records in ids.items():
        full[code]={k:labels[k,t] for k,t in records.items()}
    assert set(full[Q])==set(paths) and set(full[FIXED[0]])==set(paths)
    for k,u in full[Q].items():
        v=full[FIXED[0]][k]
        assert u.mark.at==v.mark.at and u.mark.cue==v.mark.cue and u.mark.bp==v.mark.bp
    for x in audit:
        k=x['币'],x['编号'],x['跟随']
        info=full[x['方案']].get(k)
        a=info.mark if info else None
        x.update(原极值毫秒=paths[k].source.extreme,
                 极值毫秒=a.cue.extreme if a else None,极值价=a.cue.price if a else None,
                 次分开=a.entry if a else None,终价=a.finish if a else None,方向bp=a.bp if a else None,
                 处置=a.outcome if a else None,处置时刻=a.resolution if a else None,
                 晚两分同截止=int(info.fixed) if a and a.at+32*M<=stop else None,
                 晚两分等长=int(info.rolling) if a and a.at+32*M<=stop else None)
    return paths,full,strict,models,log,ids,audit


def verify(prefix,log,models,selected,full_log,all_models,paths):
    assert log==full_log[:len(log)]
    for period,betas in models.items():
        for label,x in betas.items():assert np.array_equal(x,all_models[period][label])
    proof=[]
    for label,d in prefix.items():
        subset={k:j for k,j in selected[label].items() if paths[k].source.at+j*M<=CUTOFF}
        assert d==subset,label
        proof.append(dict(方案=label,截止=stamp(CUTOFF),批次=len(log),核对发报=len(d),不同=0))
    return proof


def detail_marks(seq):
    return {k:u.mark for k,u in seq.items()}


def tally(venue,target,full,strict):
    tables=[];comparisons=[];groups=[];equal=[]
    scores={s:detail_marks(z) for s,z in full.items()}
    orig=scores[Q]
    labels=set(f.cue.key_at for f in strict)
    for a in scores.values():
        for v in a.values():
            if v.hit:assert v.link in labels and v.lead>0
    for period,ranges in spans().items():
        baseline,due0,base_cover=summary(orig,strict,ranges,orig)
        stage={}
        for mode,data in scores.items():
            raw,due,kept=summary(data,strict,ranges,orig)
            late=[full[mode][make_key(a.cue)] for a in due]
            fixed=sum(u.fixed for u in late);roll=sum(u.rolling for u in late)
            tag=dict(平台=venue,分期=period,方案=mode)
            item=dict(**tag,**raw,晚两分同截止顺向=fixed,晚两分同截止率=ratio(fixed,len(due)),
                      晚两分等长顺向=roll,晚两分等长率=ratio(roll,len(due)),
                      新增=len(kept.keys()-base_cover.keys()),丢失=len(base_cover.keys()-kept.keys()),
                      顺向差pp=round(raw['顺向率']-baseline['顺向率'],6))
            tables.append(item)
            stage[mode]=item
            if mode in FIXED or period not in CHECK:continue
            if mode!=Q:
                comparisons.append(dict(**tag,**compare(due0,due,ranges)))
            cells=defaultdict(list)
            for u in late:
                c=orig[make_key(u.mark.cue)].cue
                for dim,factor in [('币',c.coin),('点型',c.point),('原行情',c.state),('原分支',c.branch),
                    ('原方向点类',c.family+'·'+side_reg(c)),('原行情和点型',c.point+'·'+c.state)]:
                    cells[dim,factor].append(u)
            for (dim,key),z in sorted(cells.items()):
                n=len(z)
                groups.append(dict(**tag,维度=dim,分组=key,满期=n,顺向=sum(u.mark.bp>0 for u in z),
                        结构确认=sum(u.mark.hit for u in z),晚两分同截止=sum(u.fixed for u in z),晚两分等长=sum(u.rolling for u in z),
                        平均等待分=avg([u.delay for u in z])))
        wanted=stage[V]['平均等待分']
        left=max((stage[s] for s in FIXED if stage[s]['平均等待分']<=wanted),key=lambda a:a['平均等待分'],default=None)
        right=min((stage[s] for s in FIXED if stage[s]['平均等待分']>=wanted),key=lambda a:a['平均等待分'],default=None)
        if not left or not right:continue
        span=right['平均等待分']-left['平均等待分']
        weight=(wanted-left['平均等待分'])/span if span else 0.
        assert 0<=weight<=1
        x=dict(平台=venue,分期=period,实等=wanted,左=left['方案'],右=right['方案'],右比例=round(weight,7))
        for m in ('顺向率','晚两分同截止率','晚两分等长率','确认率','覆盖率','全体平均早分钟'):
            ref=(1-weight)*left[m]+weight*right[m]
            x['等时'+m]=round(ref,6)
            x[m+'净差']=round(stage[V][m]-ref,6)
        equal.append(x)
    for name,records in [('主表',tables),('配对',comparisons),('分组',groups),('等时',equal)]:
        table(target/(name+'.csv'),records)
    return tables


def run(venue,prior,cache,job,calc,target):
    target.mkdir(exist_ok=False,parents=True)
    prefix,early,model0=feeds(prior,cache,job,venue,CUTOFF)
    paths,full,strict,models,log,ids,audit=feeds(prior,cache,job,venue,END,benchmark(calc))
    proof=verify(prefix,early,model0,ids,log,models,paths)
    summaries=tally(venue,target,full,strict)
    lookup={(r['分期'],r['方案']):r for r in summaries}
    for row in read_csv(calc/'方案.csv'):
        if row['方案'] not in REF:continue
        other=lookup[row['分期'],row['方案']]
        for title in ('满期','顺向','命中','提前覆盖','正式点','整套顺向','全体平均早分钟','平均等待分','丢失','新增'):
            assert float(row[title])==other[title],(title,other)
    for row in summaries:
        if row['分期'] in ('长期','迁移合并','近期') and row['方案'] in (V,CONSTANT,R,Q):
            print(*(row[k] for k in ['分期','方案','顺向率','确认率','覆盖率','平均等待分','全体平均早分钟','晚两分等长率','丢失']))
    table(target/'截断.csv',proof)
    table(target/'训练时钟.csv',log)
    write_gzip(target/'逐次.csv.gz',audit)
    dump(target/'指纹.json',dict(版本=V,平台=venue,参照=digest(calc/'指纹.json'),常数=CONFIG,
             上限分钟=CAP,重达分钟=RETRY,更新周数=BATCH//WEEK,训练周数=WINDOW//WEEK,最少路径=WARM,
             程序={f:digest(Path(__file__).with_name(f)) for f in
                    ['继续等待.py','分钟择时.py','分钟估计.py','分型样本.py','分型接续.py','分型协同.py']},
             输出={p.name:digest(p) for p in sorted(target.iterdir())}))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('venue',choices=['OKX','Binance'])
    for f in ('prior','cache','job','calc','target'):
        p.add_argument(f,type=Path)
    run(**vars(p.parse_args()))
