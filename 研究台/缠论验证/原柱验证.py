"""不改变原时钟的补充研究。分别检查精选、快验与正式点出现当根，另列取早方案。"""
from __future__ import annotations
import argparse
import csv
import json
import os
from pathlib import Path
os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
from 方向复核 import Developing, frame, design_independent, train, weekstart
from 方向统计 import Q, X, G, S, W, WEEK, DAY, POINTS, mask, join, score, windows
from 统计 import gains, coverage, first, table, measure, pct, clock


def build(folder,cfg,d,s):
    signed=np.full(len(d.at),np.nan)
    formal=np.full(len(s.at),np.nan)
    clearance=np.full(len(d.at),np.nan)
    for symbol in ('BTC','ETH'):
        f=frame(folder,symbol,cfg['start'],cfg['end'])
        model,through,samples,_=train(f,design_independent(f,False),symbol)
        for src,target in [(d,signed),(s,formal)]:
            k=np.flatnonzero(src.market==symbol)
            i=np.searchsorted(f.at,src.at[k])
            assert np.array_equal(f.at[i],src.at[k]) and np.array_equal(f.c[i],src.close[k])
            trained=samples[i]>0
            assert np.array_equal(through[i[trained]],weekstart(src.at[k[trained]])-W)
            target[k]=model[i]*src.side[k]
        # 精选可能早于第一次快验，不能挪用快验的净空。
        indices=np.flatnonzero((d.market==symbol)&((d.firstSelected>0)|(d.quick>0)))
        with (folder/f'{symbol}_bars.csv').open(encoding='utf-8-sig') as raw, \
             (folder/f'{symbol}_5_watch.csv').open(encoding='utf-8-sig') as alerts:
            bars=csv.reader(raw)
            next(bars)
            state=Developing()
            count=0
            for row in csv.DictReader(alerts):
                if row['firstSelected']=='0' and row['quick']=='0':
                    continue
                k=indices[count]
                assert (row['id'],int(row['at']),int(row['version']))==(d.id[k],d.at[k],d.version[k])
                while state.close_time<d.at[k]:
                    state.push(next(bars))
                clearance[k]=state.features(row)
                count+=1
            assert count==len(indices)
        del f
    ix=np.flatnonzero(d.quick>0)
    np.testing.assert_allclose(signed[ix],d.score[ix],rtol=1e-9,atol=1e-9,equal_nan=True)
    np.testing.assert_allclose(clearance[ix],d.margin[ix],rtol=1e-11,atol=1e-11)
    assert np.array_equal(signed[ix]>0,d.score[ix]>0)
    assert np.array_equal(clearance[ix]>=.25,d.margin[ix]>=.25)
    return signed,formal,clearance


def intervals_for(src,ids,base,ref,periods):
    start=(periods[0][0]+3*DAY)//WEEK
    end=(periods[-1][1]-48*W+3*DAY)//WEEK
    size=int(end-start+1)
    rng=np.random.default_rng(20261227)
    weeks=rng.integers(0,size,(10000,size))
    def rates(data,ix):
        blocks=((data.at[ix]+3*DAY)//WEEK-start).astype(int)
        def counts(vals):
            return np.bincount(blocks,weights=vals,minlength=size)[weeks].sum(axis=1)
        n=counts(np.ones(len(ix)))
        assert np.all(n>0)
        return counts(data.move6[ix]>0)*100/n
    a=rates(src,ids)
    b=rates(base,ref)
    return {'顺向差pp':measure([100*(np.mean(src.move6[ids]>0)-np.mean(base.move6[ref]>0))]),
            '差下限':measure(a-b,2.5),'差上限':measure(a-b,97.5),
            '顺向下限':measure(a,2.5),'顺向上限':measure(a,97.5)}


def generate(folder,out):
    cfg=json.loads((folder/'design.json').read_bytes())
    if cfg['direction']!='chan-price-1.0.1':
        raise ValueError('此处只检验修正后的 1.0.1')
    d,s,strict,methods=join(folder,cfg)
    signed,formal,clearance=build(folder,cfg,d,s)
    is_early=(d.firstSelected>0)&(signed>0)&(clearance>=.25)
    combined=is_early.copy()
    combined[methods[G]]=True
    earliest=first(d,combined)
    x,q,c=methods[X],methods[Q],methods[S]
    methods0=[
        ('精选同向',X,x[signed[x]>0]),('精选非同向',X,x[signed[x]<=0]),
        ('精选同向且净空达标',X,np.flatnonzero(is_early)),
        ('快验同向',Q,q[signed[q]>0]),('快验非同向',Q,q[signed[q]<=0]),
        ('快验同向且净空达标',Q,methods['同刻通过']),
        ('正式同向',S,c[formal[c]>0]),('正式非同向',S,c[formal[c]<=0]),
        ('精选与观察取早',G,earliest),('取早对照快验',Q,earliest)]
    rows=[]
    details=[]
    groups=[]
    for title,periods in windows(cfg).items():
        official=np.flatnonzero(mask(s.at,periods,tail=0,last=cfg['end']))
        if len(periods)==1 and not (title=='同期末段' and cfg['mode']=='replicate'):
            for i in np.flatnonzero(mask(s.at,periods)):
                details.append({'时间段':title,'合约':s.market[i],'点型':POINTS[s.point[i]]+('买' if s.side[i]>0 else '卖'),
                    '观察北京时间':clock(s.at[i]),'现版':int(s.version[i]),'结构价':s.price[i],
                    '极值柱开盘':clock(s.extreme[i]),'提示收盘价':s.close[i],'次开参考价':s.entry[i],
                    '同向':int(formal[i]>0),'有符号分数':formal[i],'训练截至':clock(weekstart(s.at[i])-W),
                    '第六根收盘时间':clock(s.at[i]+6*W),'六根顺向':int(s.move6[i]>0),'六根bp':round(s.move6[i]*1e4,4),
                    '编号':s.id[i],'跟随':int(s.follow[i]),'收盘毫秒UTC':int(s.at[i])})
        aligned=np.flatnonzero(mask(s.at,periods)&(formal>0))
        subsets=[('BTC',s.market=='BTC'),('ETH',s.market=='ETH'),('买',s.side>0),('卖',s.side<0)]
        subsets.extend((p,s.point==i) for i,p in enumerate(POINTS) if i)
        subsets.extend((m+a,(s.market==m)&(s.side==side)) for m in ['BTC','ETH'] for a,side in [('买',1),('卖',-1)])
        for name,subset in subsets:
            groups.append({'时间段':title,'方法':'正式同向','分组':name,**score(s,aligned[subset[aligned]],True)})
        for tag,basis,indices in methods0:
            is_strict=basis==S
            src=s if is_strict else d
            base=methods[basis]
            ref=base[mask(src.at[base],periods)]
            ix=indices[mask(src.at[indices],periods)]
            assert np.isfinite((formal if is_strict else signed)[ref]).all()
            if basis==X or is_strict or tag.startswith('快验'):
                assert np.isin(ix,ref).all()
            saved=np.zeros(len(s.at),int)
            if not is_strict:
                for lo,hi in periods:
                    eligible=indices[(d.at[indices]>=lo)&(d.at[indices]<=hi)&
                                     (d.resolved[indices]<hi+int(hi==cfg['end']))]
                    saved+=gains(d,s,strict,eligible,lo)
            reach=coverage(s,official,saved)
            if is_strict:
                reach={k:(v if k in ['严格点','严格延迟P50','严格延迟P90','严格延迟均值'] else None)
                       for k,v in reach.items()}
            rows.append({'时间段':title,'方法':tag,'对照':basis,'对照条数':len(ref),
                '对照六根顺向%':pct(sum(src.move6[ref]>0),len(ref)),'相对样本量%':pct(len(ix),len(ref)),
                **score(src,ix,is_strict),**intervals_for(src,ix,src,ref,periods),**reach})
    cases=out.with_name(out.stem+'-正式逐条.csv')
    split=out.with_name(out.stem+'-正式分组.csv')
    if any(p.exists() for p in (out,cases,split)):
        raise FileExistsError('请使用新的输出文件名')
    out.parent.mkdir(parents=True,exist_ok=True)
    table(out,rows)
    table(cases,details)
    table(split,groups)
    print(folder,len(rows),'行原柱对照，快验全量分数与净空一致')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder',type=Path)
    cli.add_argument('out',type=Path)
    args=cli.parse_args()
    if not __debug__:
        raise RuntimeError('核验不能关闭断言')
    generate(args.folder,args.out)
