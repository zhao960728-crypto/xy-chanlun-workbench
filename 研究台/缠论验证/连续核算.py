"""D2 连续样本估计与行情逐分对照，所有预判保留独立正式分母。"""
from __future__ import annotations
import argparse,json
from collections import defaultdict
from pathlib import Path
import numpy as np
from 量价底稿 import VENUES,COINS,KNOWN,digest,dump
from 量价前推 import events
from 量价连续 import MODELS
from 量价短等 import ONE,TWO
from 量价核算 import (MAIN,PAST,OOS,LATEST,BOTH,INTERVALS,Q,CUES,FORM,M,LAG,EXT,TURN,HIT,POINTS,TYPES,
              ms,stamp,week,zipped,write_gzip,table,read_csv,ratio,num,avg,groups,match,timing,weekly_ci,verify)

D2='D2'
E='只等延伸'
T='只等分型'
TWO_D='D2两分'
MIC='仅五分价格'
PULL='简单逆冲力'
ACTIONS=(Q,D2,E,T,TWO_D,MIC,PULL,ONE,TWO)


def load(samples,fore,waits,venue,shift):
    book=events(samples,venue,shift)
    forecasts={};delayed={}
    for coin in COINS:
        f=f'{venue}-{shift}-{coin}.csv.gz'
        for folder,certificate in ((fore,'连续复核.json'),(waits,'短等验收.json')):
            assert digest(folder/f)==json.loads((folder/certificate).read_bytes())['发报'][f]
        for r in zipped(fore/f):
            key=r['币'],int(r['记录'])
            assert r['币']==coin and key not in forecasts
            forecasts[key]=r
        for r in zipped(waits/f):
            key=(coin,int(r['记录'])),r['方案']
            assert key not in delayed
            delayed[key]=r
    for seq in book.values():
        for e in seq:
            h=forecasts[e.key]
            assert int(h['时刻'])==e.when and h['点型']==e.point and h['分支']==e.branch
    paths={}
    for e in book[CUES]:
        h=forecasts[e.key]
        gate=h['全量价等一']=='1'
        step={D2:gate,E:gate and e.branch==EXT,T:gate and e.branch==TURN,TWO_D:h['全量价等二']=='1',
              MIC:h['五分价格等一']=='1',PULL:h['逆冲力等一']=='1'}
        paths[e.key]={p:(TWO if p==TWO_D else ONE) if go else Q for p,go in step.items()}
        for p in (ONE,TWO):
            if (e.key,p) in delayed:
                e.bills[p]=delayed[e.key,p]
        for p,code in paths[e.key].items():
            if code in e.bills:e.bills[p]=e.bills[code]
    assert len(forecasts)==len(book[CUES])+len(book[FORM])
    return book,forecasts,paths


def study(book,forecasts,label,lo,hi,detail,models=MODELS):
    f=[e for e in book[FORM] if lo<=e.when<hi]
    formal={e.identity for e in f}
    observed={x:sum(x in (q.point,q.family,q.sym,BOTH) for q in f) for x in (*POINTS,*TYPES,*COINS)}
    for stage,events_ in book.items():
        p=Q if stage==CUES else FORM
        src=[e for e in events_ if lo<=e.when<hi]
        for tag,items in groups(src,detail).items():
            alln=sum(e.when<=hi-LAG for e in items)
            for name in models:
                buckets=defaultdict(list)
                for e in items:buckets[forecasts[e.key][name+'档']].append(e)
                for band,sel in buckets.items():
                    obs=[e.bills[p] for e in sel if e.when<=hi-LAG]
                    n=len(obs)
                    if not n:continue
                    hit=sum(d['处置']==HIT for d in obs)
                    given=[e.bills[p] for e in sel if match(e,e.bills[p]) in formal] if stage==CUES else []
                    m=observed.get(tag,len(f))
                    right=sum(int(d['顺向']) for d in obs)
                    yield dict(**label,阶段=stage,分组=tag,模型=name,档=band,全量=alln,分档数=n,占比=ratio(n,alln),
                              顺向=right,顺向率=ratio(right,n),迟两分同止率=ratio(sum(int(d['迟两分同止']) for d in obs),n),
                              迟两分等长率=ratio(sum(int(d['迟两分等长']) for d in obs),n),
                              平均方向bp=avg([float(d['方向bp']) for d in obs]),命中=hit if stage==CUES else None,
                              确认率=ratio(hit,n) if stage==CUES else None,
                              覆盖基准=('同组正式' if tag in observed else '全部正式') if stage==CUES else None,
                              正式分母=m if stage==CUES else None,
                              该档提前覆盖=len(given) if stage==CUES else None,该档覆盖率=ratio(len(given),m) if stage==CUES else None)


def contrast(book,forecasts,label,lo,hi,models=MODELS,tags=(BOTH,'一类','二类','类二','三类',EXT,TURN)):
    for stage,events_ in book.items():
        p=Q if stage==CUES else FORM
        src=[e for e in events_ if lo<=e.when<=hi-LAG]
        for tag,items in groups(src,True).items():
            if tag not in tags or len(items)<30:continue
            for name in models:
                group=np.array([forecasts[e.key][name+'档'] for e in items])
                high=group=='高';low=group=='低'
                if min(high.sum(),low.sum())<5:continue
                y=np.array([int(e.bills[p]['顺向']) for e in items])
                late=np.array([int(e.bills[p]['迟两分等长']) for e in items])
                pos=float(y[high].mean());neg=float(y[low].mean())
                left=right=None
                if tag==BOTH and label['偏移']==0 and label['分期'] in MAIN:
                    t=np.array([week(e.when) for e in items])
                    x=np.zeros((int(t.max()-t.min()+1),4))
                    np.add.at(x,t-t.min(),np.column_stack([high,y*high,low,y*low]))
                    z=np.random.default_rng(22711).multinomial(len(x),np.ones(len(x))/len(x),5000)@x
                    z=z[(z[:,0]>0)&(z[:,2]>0)]
                    left,right=np.round(100*np.quantile(z[:,1]/z[:,0]-z[:,3]/z[:,2],[.025,.975]),6)
                yield dict(**label,阶段=stage,分组=tag,模型=name,高档=int(high.sum()),低档=int(low.sum()),
                     高档顺向率=round(100*pos,6),低档顺向率=round(100*neg,6),高减低=round(100*(pos-neg),6),周下界=left,周上界=right,
                     迟两分等长高减低=round(100*(late[high].mean()-late[low].mean()),6))


def compare_wait(book,paths,label,lo,hi):
    cells=defaultdict(list)
    for e in book[CUES]:
        if lo<=e.when<=hi-2*LAG:
            tag=stamp(e.when)[:4],e.sym,e.point,e.branch
            cells[tag].append(e)
    for p in (D2,E,T,TWO_D,MIC,PULL):
        data=[];t=[];wait=0;miss=0
        for tag,items in cells.items():
            share=sum(paths[e.key][p]!=Q for e in items)/len(items)
            for e in items:
                q=e.bills[Q]
                v=e.bills.get(TWO if p==TWO_D else ONE)
                take=paths[e.key][p]!=Q
                miss+=take and not v
                wait+=take
                step=int(v['顺向'])-int(q['顺向']) if v else -int(q['顺向'])
                same=int(v['同止'])-int(q['顺向']) if v else -int(q['顺向'])
                alt=int(v['迟两分等长'])-int(q['迟两分等长']) if v else -int(q['迟两分等长'])
                data.append((1,step*take,step*(int(take)-share),same*take,alt*take))
                t.append(e.when)
        n=len(t)
        ci=weekly_ci(t,data) if label['偏移']==0 and label['分期'] in MAIN else [(None,None)]*4
        value=np.sum(data,axis=0)
        row=dict(**label,方案=p,共同快验=n,决定等待=wait,未发=miss,净增=int(value[1]),等量期望净增=round(value[1]-value[2],5))
        for index,k in enumerate(('较Q','较等量','同止较Q','迟两分等长较Q')):
            row[k]=round(value[index+1]*100/n,6)
            row[k+'下界'],row[k+'上界']=ci[index]
        yield row


def run(samples,fore,waits,out):
    out.mkdir(exist_ok=False,parents=True)
    summary=[];bands=[];differences=[];paired=[];n=0
    for venue in VENUES:
        for shift in range(5):
            book,forecasts,paths=load(samples,fore,waits,venue,shift)
            ref={(r['分期'],r['方案']):r for r in read_csv(KNOWN/venue/'主表.csv') if int(r['偏移分钟'])==shift
                 and r['方案'] in (Q,'R1') and r['分期'] in (PAST,LATEST)}
            group=[]
            for period,(lo,hi) in INTERVALS.items():
                label=dict(平台=venue,偏移=shift,分期=period)
                detail=not shift or period in MAIN
                bands.extend(study(book,forecasts,label,lo,hi,detail))
                differences.extend(contrast(book,forecasts,label,lo,hi))
                group.extend(timing(book,None,label,lo,hi,detail,(*ACTIONS,'R1')))
                paired.extend(compare_wait(book,paths,label,lo,hi))
            summary.extend(group)
            n+=verify(ref,group)
            print(venue,shift,len(group),flush=True)
            del book,forecasts,paths
    for file,items in (('全量等待',summary),('等量对照',paired),('分层',bands),('高低差',differences)):
        table(out/(file+'.csv'),items)
        subset=[d for d in items if not d['偏移'] and d['分期'] in MAIN and d.get('分组',BOTH)==BOTH]
        table(out/(file+'主钟.csv'),subset)
    dump(out/'验收.json',dict(版本='D2',程序=digest(Path(__file__)),基准核对=n,周抽次数=5000,高低种子=22711,对照种子=20261227,
          预测=digest(fore/'连续复核.json'),等待=digest(waits/'短等验收.json'),样本=digest(samples/'样本检查.json'),
          输出={f.name:digest(f) for f in sorted(out.iterdir())}))
    print('PASS',n,len(summary),len(bands))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('samples','fore','waits','out'):cli.add_argument(name,type=Path)
    run(**vars(cli.parse_args()))
