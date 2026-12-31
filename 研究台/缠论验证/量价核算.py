"""同号、同提前门槛、同等待份额对照。先读已封存的动作，再接计价，正式点为独立分母。"""
from __future__ import annotations
import argparse
from collections import defaultdict,Counter
from pathlib import Path
import numpy as np
from 分型样本 import POINTS,TYPES,week,ratio,avg
from 量价底稿 import KNOWN,VENUES
from 量价前推 import (FORM,CUES,SCHEMES,STRATA,MEAN,BASIC,FULL,MVT,TYPEWAIT,MVS,Q,R,CAP,HIT,
                  ms,stamp,END,LAG,M,read_csv,table,events,zipped,write_gzip,dump,digest,EXT,TURN)

LEARN='起步'
OOS='前推'
PAST='长期'
LATEST='近期'
BOTH='全部'
MAIN=(PAST,OOS,LATEST)
PLANS=(Q,TYPEWAIT,MVT,CAP,R)
START=ms('2021-01-01')
RECENT=ms('2026-09-01')
INTERVALS={PAST:(START,RECENT),LEARN:(START,ms('2023-01-01')),OOS:(ms('2023-01-01'),RECENT),LATEST:(RECENT,END),
           **{str(y):(ms(f'{y}-01-01'),min(RECENT,ms(f'{y+1}-01-01'))) for y in range(2021,2027)}}
B=5000


def load_scores(folder,venue,shift,trial,book,stage):
    name=f'{venue}-{shift}-{stage}-{trial}.csv.gz'
    sig=next(v['SHA256'] for v in read_csv(folder/'预测摘要.csv') if v['文件']==name)
    assert digest(folder/name)==sig
    rows=list(zipped(folder/name))
    assert len(rows)==len(book[stage])
    for row,e in zip(rows,book[stage]):
        assert (row['币'],int(row['记录']),int(row['时刻']),row['点型'])==(e.sym,e.idx,e.when,e.point)
    return {e.key:r for e,r in zip(book[stage],rows)}


def groups(src,detail):
    cells=defaultdict(list)
    for e in src:
        cells[BOTH].append(e)
        if detail:
            for tag in (e.family,e.point,e.branch,e.sym,e.row['行情']):cells[tag].append(e)
    return cells


def num(x,n):
    return round(x/n,7) if n else None


def wilson(x,n):
    if not n:return (None,None)
    s=1.96**2
    c=(x+s/2)/(n+s)
    d=1.96*np.sqrt(x*(n-x)/n+s/4)/(n+s)
    return round(100*(c-d),4),round(100*(c+d),4)


def weekly_ci(times,values,seed=20261227):
    """同周内两币一并抽取。各列分子按第 0 列的公共分母。"""
    w=np.array([week(t) for t in times],dtype=np.int64)
    a=np.array(values,dtype=np.float64)
    g=w-w.min()
    x=np.zeros((int(g.max()+1),a.shape[1]))
    np.add.at(x,g,a)
    sim=np.random.default_rng(seed).multinomial(len(x),np.ones(len(x))/len(x),size=B)@x
    draw=sim[sim[:,0]>0]
    p=np.quantile(draw[:,1:]/draw[:,0,None],[.025,.975],axis=0)
    return [(round(100*u,6),round(100*v,6)) for u,v in p.T]


def compare_direction(seq,stage,scores,label,metrics,bands,paired):
    p=FORM if stage==FORM else Q
    usable=[e for e in seq if scores[e.key][FULL]!='']
    if not usable:return
    y=np.array([int(e.bills[p]['顺向']) for e in usable])
    allm={name:np.array([float(scores[e.key][name]) for e in usable]) for name in SCHEMES}
    brier={k:(v-y)**2 for k,v in allm.items()}
    for k,pred in allm.items():
        delta=brier[k]-brier[BASIC]
        metrics.append(dict(**label,模型=k,全量=len(seq),有读数=len(y),顺向=int(y.sum()),实际率=ratio(y.sum(),len(y)),
                预估率=round(float(pred.mean()*100),6),Brier=round(float(brier[k].mean()),9),
                较基础=round(float(delta.mean()),9),较常数=round(float((brier[k]-brier[MEAN]).mean()),9)))
    if label['分组']==BOTH and not label['偏移'] and label['分期'] in MAIN:
        comparisons=[FULL,MEAN,'去M','去V','去S']
        diffs=[brier[FULL]-brier[BASIC]]+[brier[FULL]-brier[c] for c in comparisons[1:]]
        ci=weekly_ci([e.when for e in usable],np.column_stack([np.ones(len(y)),*diffs]))
        for name,x,(l,h) in zip([BASIC,*comparisons[1:]],diffs,ci):
            paired.append(dict(**label,对照=name,有读数=len(y),联合减对照Brier=round(float(np.mean(x)),9),
                         周区间下界=round(l/100,9),周区间上界=round(h/100,9)))
    for s in (FULL,BASIC):
        cells=defaultdict(list)
        for e in seq:cells[scores[e.key][s+'档']].append(e)
        for tag in STRATA:
            part=cells[tag]
            if not part:continue
            n=len(part)
            z=[e.bills[p] for e in part]
            right=sum(int(d['顺向']) for d in z)
            low,high=wilson(right,n)
            bands.append(dict(**label,模型=s,分档=tag,全量=len(seq),有读数=len(usable),分档数=n,分档占比=ratio(n,len(seq)),
                      预估率=avg([100*float(scores[e.key][s]) for e in part]) if tag!='无读数' else None,
                      顺向=right,顺向率=ratio(right,n),单点Wilson下限=low,单点Wilson上限=high,
                      迟两分同止率=ratio(sum(int(d['迟两分同止']) for d in z),n),
                      迟两分等长率=ratio(sum(int(d['迟两分等长']) for d in z),n),
                      确认数=sum(d['处置']==HIT for d in z) if p==Q else None,
                      确认率=ratio(sum(d['处置']==HIT for d in z),n) if p==Q else None,
                      平均方向bp=avg([float(d['方向bp']) for d in z])))


def clock(e,plan,w):
    code=w[e.key][plan+'档'] if plan in (MVT,TYPEWAIT) else plan
    return e.bills.get(code)


def match(e,d):
    if d and d['处置']==HIT:
        return (e.row['编号'],int(e.row['跟随']),int(d['极值时']),float(d['极值价']),int(d['处置时']))
    return None


def timing(book,routes,label,lo,hi,detail,plans=PLANS):
    formal=[e for e in book[FORM] if lo<=e.when<hi]
    byid={e.identity:e for e in formal}
    assert len(byid)==len(formal)
    official=defaultdict(list)
    for e in formal:
        for k in (BOTH,e.family,e.point,e.sym) if detail else (BOTH,):official[k].append(e.identity)
    for plan in plans:
        full=defaultdict(list)
        hits={}
        for e in book[CUES]:
            b=clock(e,plan,routes)
            if not b:continue
            at=int(b['发报'])
            if not lo<=at<hi:continue
            if at<=hi-LAG:
                for k in (BOTH,e.family,e.point,e.sym) if detail else (BOTH,):
                    full[k].append((e,b))
            f=match(e,b)
            if f and f[-1]<hi:
                assert f in byid and f not in hits and 0<int(b['提前'])<=240 and f[-1]-at==int(b['提前'])*M
                hits[f]=b
        for tag,keys in official.items():
            z=full[tag]
            n=len(z)
            m=len(keys)
            h=[hits[f] for f in keys if f in hits]
            core=[f for f in keys if lo+LAG<=f[-1]<hi-LAG]
            early=[hits[f] for f in core if f in hits]
            right=sum(int(b['顺向']) for _,b in z)
            confirmed=sum(b['处置']==HIT for _,b in z)
            late=sum(int(b['迟两分等长']) for _,b in z)
            row=dict(**label,分组=tag,方案=plan,满期=n,顺向=right,顺向率=ratio(right,n),命中=confirmed,确认率=ratio(confirmed,n),
                     迟两分同止率=ratio(sum(int(b['迟两分同止']) for _,b in z),n),迟两分等长=late,迟两分等长率=ratio(late,n),
                     平均等待分=avg([int(b['多等']) for _,b in z]),等待数=sum(int(b['多等'])>0 for _,b in z),
                     换版数=sum(e.row['版本']!=b['版本'] or e.row['极值时']!=b['极值时'] for e,b in z),
                     平均方向bp=avg([float(b['方向bp']) for _,b in z]),正式点=m,提前覆盖=len(h),覆盖率=ratio(len(h),m),
                     全体平均早分钟=num(sum(int(b['提前']) for b in h),m),共同正式=len(core))
            for gate in (1,5,10,15,20):
                given=[b for b in early if int(b['提前'])>=gate]
                yes=sum(int(b['顺向']) for b in given)
                row.update({f'早{gate}分':len(given),f'早{gate}分且顺':yes,f'早{gate}分且顺率':ratio(yes,len(core))})
            yield row


def paired_clock(book,routes,label,lo,hi,detail):
    cohort=[e for e in book[CUES] if lo<=e.when<=hi-2*LAG]
    for plan in (MVT,TYPEWAIT):
        groups=defaultdict(list)
        for e in cohort:
            key=e.sym,e.point,e.branch,stamp(e.when)[:4]
            groups[key].append(e)
        weights={k:sum(routes[e.key][plan+'档']==CAP for e in z)/len(z) for k,z in groups.items()}
        changes=[];times=[];waits=diff=lost=same=never=shift=0
        for k,items in groups.items():
            for e in items:
                old=e.bills[Q]
                opt=e.bills.get(CAP)
                chosen=routes[e.key][plan+'档']==CAP
                value=int(old['顺向'])
                new=int(opt['顺向']) if opt else 0
                direct=(new-value)*int(chosen)
                counter=(new-value)*weights[k]
                s=int(opt['同止'])-value if opt else -value
                late=(int(opt['迟两分等长']) if opt else 0)-int(old['迟两分等长'])
                times.append(e.when)
                changes.append((1,direct,direct-counter,s*int(chosen),late*int(chosen)))
                if chosen:
                    diff+=direct
                    same+=s
                    if not opt:never+=1
                    else:
                        waits+=int(opt['多等'])>0
                        shift+=opt['版本']!=old['版本'] or opt['极值时']!=old['极值时']
                    if value and not new:lost+=1
        n=len(changes)
        if not n:continue
        ci=weekly_ci(times,changes) if detail else [(None,None)]*4
        vals=np.sum(changes,axis=0)
        row=dict(**label,方案=plan,共同快验=n,实等=waits,未发=never,换版=shift,净增=diff,转好=lost+diff,转差=lost,
            同止净增=same,等量随机期望净增=round(float(vals[1]-vals[2]),4))
        for idx,x in enumerate(('较Q','较等量','同止较Q','迟两分等长较Q')):
            row[x]=round(100*vals[idx+1]/n,6)
            row[x+'下界'],row[x+'上界']=ci[idx]
        yield row


def verify(ref,rows):
    n=0
    for r in rows:
        k=r['分期'],r['方案']
        if r['分组']!=BOTH or k not in ref:continue
        c=ref[k]
        for f in ('满期','顺向','命中','正式点','提前覆盖'):assert r[f]==int(c[f]),(f,r,c)
        assert r['迟两分等长']==int(c['晚两分等长顺向'])
        assert abs(r['全体平均早分钟']-float(c['全体平均早分钟']))<1e-5
        n+=1
    assert n==4
    return n


def run(source,pred,out):
    out.mkdir(exist_ok=False,parents=True)
    metrics=[];bands=[];pair=[];timed=[];tegen=[];n=0
    for venue in VENUES:
        for shift in range(5):
            book=events(source,venue,shift)
            scores={stage:load_scores(pred,venue,shift,MVS,book,stage) for stage in (CUES,FORM)}
            wait=load_scores(pred,venue,shift,MVT,book,CUES)
            ref={(r['分期'],r['方案']):r for r in read_csv(KNOWN/venue/'主表.csv')
                   if int(r['偏移分钟'])==shift and r['分期'] in (PAST,LATEST) and r['方案'] in (Q,R)}
            rows=[]
            for phase,(lo,hi) in INTERVALS.items():
                label=dict(平台=venue,偏移=shift,分期=phase)
                detail=shift==0 or phase in MAIN
                for stage,seq in book.items():
                    current=[e for e in seq if lo<=e.when<=hi-LAG]
                    for tag,z in groups(current,detail).items():
                        compare_direction(z,stage,scores[stage],dict(**label,阶段=stage,分组=tag),metrics,bands,pair)
                rows.extend(timing(book,wait,label,lo,hi,detail))
                tegen.extend(paired_clock(book,wait,label,lo,hi,shift==0 and phase in MAIN))
            n+=verify(ref,rows)
            timed.extend(rows)
            print(venue,shift,len(rows),flush=True)
    tables={'前推误差':metrics,'分层读数':bands,'周误差':pair,'整体时钟':timed,'同量等待':tegen,
            '主时钟速览':[r for r in timed if not r['偏移'] and r['分期'] in MAIN and r['分组']==BOTH],
            '主分层速览':[r for r in bands if not r['偏移'] and r['分期'] in MAIN and r['分组']==BOTH and r['模型']==FULL]}
    for key,data in tables.items():table(out/(key+'.csv'),data)
    dump(out/'验收.json',dict(版本='MVS1+MVT1',时钟核对=n,周重抽=B,随机种子=20261227,程序=digest(Path(__file__)),
        预测=digest(pred/'前推核验.json'),样本=digest(source/'样本检查.json'),输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('PASS',n,len(timed),len(metrics),len(bands))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('source','pred','out'):cli.add_argument(name,type=Path)
    run(**vars(cli.parse_args()))
