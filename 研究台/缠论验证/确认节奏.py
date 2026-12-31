"""同一原快验的结构确认节奏和方向分开评估。只在季初更新分支与点类的历史比例。"""
from __future__ import annotations
import argparse,json
from collections import defaultdict
from pathlib import Path
import numpy as np
from 量价核算 import (MAIN,INTERVALS,END,CUES,FORM,EXT,TURN,TYPES,POINTS,HIT,LAG,Q,M,BOTH,VENUES,events,week,
                      ratio,ms,stamp,table,digest,write_gzip,dump)
from 量价前推 import DAY,quarters,COINS
FLOORS=('全部','分支','分支与点类')
FIELDS=('五分内','十分内','三十分内','原极值确认','价格顺向')
MIN=60
SEED=30627
REPS=5000


def outcome(e):
    d=e.bills[Q]
    valid=d['处置']==HIT
    mins=int(d['提前']) if valid else 0
    assert not valid or 0<mins<=240 and int(d['处置时'])==e.when+M*mins
    return [0<mins<=5,0<mins<=10,0<mins<=30,valid,bool(int(d['顺向']))]


def predict(seq,until=END):
    estimates={}
    ledger=[]
    for start,end,_ in quarters(until):
        active=[e for e in seq if start<=e.when<end]
        if not active:continue
        past=ms(str(int(stamp(start)[:4])-2)+stamp(start)[4:10])
        groups=defaultdict(list)
        def buckets(e):return ((e.sym,BOTH,BOTH),(e.sym,e.branch,BOTH),(e.sym,e.branch,e.family))
        for e in seq:
            if past<=e.when and e.when+DAY+LAG<start:
                for k in buckets(e):groups[k].append(e)
        values={}
        for (sym,source,kind),hist in groups.items():
            y=np.array([outcome(e) for e in hist],dtype=int)
            n=len(y);latest=max(e.when for e in hist)
            assert latest+LAG+DAY<start
            wins=y.sum(axis=0)
            ledger.append(dict(季度=start,币=sym,分支=source,点类=kind,末次=latest,样本=n,
                          **dict(zip(FIELDS,wins.tolist()))))
            if n>=MIN:values[sym,source,kind]=wins/n
        for e in active:
            pred=[];choice=[];selected=-1
            for j,k in enumerate(buckets(e)):
                if k in values:selected=j
                if selected<0:break
                pred.append(values[buckets(e)[selected]])
                choice.append(selected)
            if len(pred)==3:
                estimates[e.key]=(np.array(pred),choice)
    return estimates,ledger


def calc(t,pred,kinds,y,mask,ci):
    use=mask&np.isfinite(pred[:,0,0])
    if not use.any():return
    h=pred[use];out=y[use]
    loss=(h-out[:,None,:])**2
    times=t[use]
    weekno=week(times);g=weekno-weekno.min()
    draws=None
    if ci:
        mat=np.zeros((int(g.max()+1),16))
        np.add.at(mat,g,np.column_stack((np.ones(len(g)),loss.reshape(len(g),-1))))
        w=np.random.default_rng(SEED).multinomial(len(mat),np.ones(len(mat))/len(mat),size=REPS)@mat
        draws=(w[w[:,0]>0,1:]/w[w[:,0]>0,:1]).reshape(-1,3,5)
    for j,model in enumerate(FLOORS):
        for k,name in enumerate(FIELDS):
            delta=loss[:,j,k]-loss[:,max(0,j-1),k]
            low=high=None
            if j and draws is not None:
                low,high=map(lambda n:round(n,9),np.quantile(draws[:,j,k]-draws[:,j-1,k],[.025,.975]))
            yield dict(模型=model,目标=name,比较数=len(times),本层=int(np.sum(kinds[use,j]==j)),
              实际率=ratio(int(out[:,k].sum()),len(out)),平均预估=round(h[:,j,k].mean()*100,6),
              Brier=round(loss[:,j,k].mean(),9),相对前层=round(delta.mean(),9),周下界=low,周上界=high)


def diagnostic(data):
    n=len(data)
    y=np.array([outcome(e) for e in data])
    a,b,c,h,win=y.T
    assert np.all(a<=b) and np.all(b<=c) and np.all(c<=h)
    age=[(e.when-int(e.row['极值时']))//M-5 for e in data]
    return dict(满期=n,五分内=int(a.sum()),五分内比例=ratio(a.sum(),n),十分内=int(b.sum()),十分内比例=ratio(b.sum(),n),
        三十分内=int(c.sum()),三十分内比例=ratio(c.sum(),n),确认=int(h.sum()),确认率=ratio(h.sum(),n),
        未中=int((~h).sum()),价格顺向=int(win.sum()),顺向率=ratio(win.sum(),n),
        五分内且顺向=int((a&win).sum()),五分内顺向率=ratio((a&win).sum(),a.sum()),
        较慢确认且顺向=int((~a&h&win).sum()),较慢确认顺向率=ratio((~a&h&win).sum(),(~a&h).sum()),
        未中且顺向=int((~h&win).sum()),未中顺向率=ratio((~h&win).sum(),(~h).sum()),
        极值收盘至快验均分=round(float(np.mean(age)),6),极值收盘至快验中位分=float(np.median(age)))


def run(job,out):
    out.mkdir(exist_ok=False,parents=True)
    estimates=[];windows=[];prices=[];cuts=[];total=0
    for venue in VENUES:
        for shift in range(5):
            label=dict(平台=venue,偏移=shift)
            seq=events(job/'samples',venue,shift)[CUES]
            total+=len(seq)
            values,ledger=predict(seq)
            windows.extend(label|x for x in ledger)
            # 原料也截断，仅已留满 240 分钟的结局可供历史估计读取。
            if shift in (0,4):
                for until in (ms('2023-10-01'),ms('2026-10-01')):
                    seen=events(job/'samples',venue,shift,until)[CUES]
                    check,archive=predict(seen,until)
                    expected={e.key for e in seq if e.when<=until and e.key in values}
                    assert expected==set(check)
                    assert all(np.array_equal(values[k][0],a) and values[k][1]==b for k,(a,b) in check.items())
                    cuts.append(dict(**label,截止=until,已估计=len(expected)))
            t=np.array([e.when for e in seq])
            branches=np.array([e.branch for e in seq])
            families=np.array([e.family for e in seq])
            x=np.full((len(seq),3,5),np.nan)
            chosen=np.full((len(seq),3),-1)
            y=np.zeros((len(seq),5))
            for i,e in enumerate(seq):
                if e.key in values:x[i],chosen[i]=values[e.key]
                if e.when+LAG<=END:y[i]=outcome(e)
            for period,(a,b) in INTERVALS.items():
                due=(t>=a)&(t<=b-LAG)
                groups=[(BOTH,due),(EXT,due&(branches==EXT)),(TURN,due&(branches==TURN))]
                for branch,mask in groups:
                    if not mask.any():continue
                    fields=dict(**label,分期=period,分支=branch)
                    estimates.extend(fields|r for r in calc(t,x,chosen,y,mask,shift==0 and period in MAIN))
                    if period not in MAIN and shift:continue
                    for family in (BOTH,*TYPES):
                        idx=mask if family==BOTH else mask&(families==family)
                        if not idx.any():continue
                        arr=[seq[i] for i in np.flatnonzero(idx)]
                        prices.append(dict(**fields,点类=family,**diagnostic(arr)))
            print(venue,shift,len(seq),flush=True)
    assert total==109996 and len(cuts)==8
    for name,records in [('节奏与价格',prices),('季度估计',estimates),('季初历史',windows),('截断',cuts),
        ('原起点摘要',[r for r in prices if r['点类']==BOTH and not r['偏移'] and r['分期'] in MAIN])]:
        table(out/(name+'.csv'),records)
    dump(out/'核验.json',dict(原快验=total,截断数=len(cuts),随机种子=SEED,周抽样=REPS,
        程序=digest(Path(__file__)),输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('TEMPO_PASS',total,len(cuts),len(prices),len(estimates))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path)
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    run(args.job,args.out or args.job/'tempo')
