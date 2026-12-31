"""在反向分型初现的五分钟收盘，独立检验能否提前预告后续方向。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np

from 固定历史 import score_at
from 连续检验 import calendar,relative
from 方向统计 import W,ms,stamp,join,score,mask,first,gains,coverage,Q,S,pct,table


def predict(data,form,ix):
    # 只传递已经发报的收盘数据。以分钟级事后处置或报价作为输入都会违反决策时钟。
    a=np.full((len(data.at),3),np.nan)
    b=np.full((len(form.at),3),np.nan)
    def collect(sub,src,out):
        for i in sub:
            observations.append(dict(at=int(src.at[i]),side=int(src.side[i]),
                                     close=float(src.close[i]),key=(out,int(i))))
    for m in ('BTC','ETH'):
        observations=[]
        collect(ix[data.market[ix]==m],data,0)
        collect(np.flatnonzero(form.market==m),form,1)
        observations.sort(key=lambda r:r['at'])
        yield m,observations,a,b


def rates(src,ix):
    return [dict(at=int(src.at[j]),move=src.move6[j],hit=bool(hasattr(src,'match') and src.match[j])) for j in ix]


def run(work,sub,totals,details,groups,check):
    main=work/sub
    cfg=json.loads((main/'design.json').read_bytes())
    d,s,strict,methods=join(main,cfg)
    first_o=first(d,(d.eligible>0)&(d.opposite>0))
    initial=first(d,(d.quick>0)|((d.eligible>0)&(d.opposite>0)))
    q=methods[Q]
    assert np.array_equal(q,np.flatnonzero(d.firstQuick>0))
    hist=sub in ('realO','realB')
    dates=calendar()
    scopes=['2024迁移','2025迁移','两段迁移合并'] if hist else ['九至十一月','十二月','九月至末段']
    cut=ms('2025-01-01' if hist else '2026-10-03')
    for m,opps,a,b in predict(d,s,first_o):
        path=main/(m+'_bars.csv')
        bars=np.loadtxt(path,delimiter=',',skiprows=1)
        scores=score_at(bars,opps)
        for (k,i),values in scores.items():
            (a if k==0 else b)[i]=values
        last=(cut-cfg['start'])//W
        prior=score_at(np.loadtxt(path,delimiter=',',skiprows=1,max_rows=last),
                       [v for v in opps if v['at']<=cut])
        comp={u:v for u,v in scores.items() if (s if u[0] else d).at[u[1]]<=cut}
        assert prior.keys()==comp.keys() and prior
        delta=max(abs(x-y) for u in prior for x,y in zip(prior[u],comp[u]))
        assert delta<1e-9 and all((x>0)==(y>0) for u in prior for x,y in zip(prior[u],comp[u]))
        check.append(dict(底稿=sub,合约=m,截断收盘=stamp(cut),已预热时点=len(prior),最大分差=delta))
        print(sub,m,len(scores),'分型和正式分数，截断',len(prior),flush=True)
    any_both=(b[:,1]>0)&(b[:,2]>0)
    both=first_o[(a[first_o,1]>0)&(a[first_o,2]>0)]
    annual=first_o[a[first_o,0]>0]
    # 10 的补充拆分，固定在第一个分型可见收盘，不允许延迟后重新入选。
    kept=(d.quick>0)&(d.margin>=.25)
    earlier={d.code[i]:d.at[i] for i in q}
    # 先定本次提示，后核对真实的处置及正式时刻。截止前不得按正式版本相同与否剔除提示。
    study={'快验':(d,q),'快验与分型取早':(d,initial),'分型首报':(d,first_o),
           '分型全年同向':(d,annual),'分型双段同向':(d,both),
           '正式确认':(s,methods[S]),'正式双段同向':(s,np.flatnonzero(any_both)),
           '分型通过原条件':(d,first_o[kept[first_o]]),'分型未过原条件':(d,first_o[~kept[first_o]]),
           '分型双段通过原条件':(d,both[kept[both]]),'分型双段未过原条件':(d,both[~kept[both]])}
    for title in scopes:
        intervals=dates[title]
        within=mask(d.at,intervals)
        orig=q[within[q]]
        covers=mask(s.at,intervals,0,cfg['end'])
        ready=mask(s.at,intervals)
        assert np.isfinite(b[covers]).all() and np.isfinite(a[first_o[within[first_o]]]).all()
        for name,(src,ix) in study.items():
            formal=src is s
            ids=ix[(ready if formal else within)[ix]]
            base=methods[S][ready] if formal else orig
            saved=np.zeros(len(s.at),int)
            if not formal:
                for lo,hi in intervals:
                    part=ix[(src.at[ix]>=lo)&(src.at[ix]<hi)&(src.resolved[ix]<hi+int(hi==cfg['end']))]
                    saved+=gains(d,s,strict,part,lo)
            ci=relative(rates(src,ids),rates(src,base),intervals)
            if formal:
                ci['结构下限']=ci['结构上限']=None
            row=dict(平台=cfg['venue'],时间段=title,方法=name,**score(src,ids,formal),
                     **coverage(s,np.flatnonzero(covers),saved),**ci)
            row['对照']=S if formal else Q
            row['保留率']=pct(len(ids),len(base))
            row['顺向差pp']=round(100*((src.move6[ids]>0).mean()-(src.move6[base]>0).mean()),4) if len(ids) else None
            row['此前快验数']=None if formal else sum(earlier.get(d.code[i],d.at[i])<d.at[i] for i in ids)
            row['当根首次快验数']=None if formal else int(np.count_nonzero(d.firstQuick[ids]))
            if formal:
                for k in ['提前覆盖','未提前','严格点覆盖%','早至少3根%','早至少6根%','含回退延迟P50',
                          '含回退延迟P90','含回退延迟均值','全体平均提前']:
                    row[k]=None
            totals.append(row)
            for group,keep in [('买',src.side[ids]==1),('卖',src.side[ids]==-1),('BTC',src.market[ids]=='BTC'),
                               ('ETH',src.market[ids]=='ETH')]+[(g,src.point[ids]==j) for j,g in enumerate(('一类','二类','三类','类二'),1)]:
                groups.append(dict(平台=cfg['venue'],时间段=title,方法=name,分组=group,**score(src,ids[keep],formal)))
        if title==scopes[-1]:
            for i in first_o[within[first_o]]:
                hit=d.match[i]==1
                j=strict[d.id[i],d.follow[i],d.resolved[i]] if hit else None
                if hit:
                    assert s.extreme[j]==d.extreme[i] and s.price[j]==d.price[i] and s.at[j]>d.at[i]
                details.append(dict(平台=cfg['venue'],时间段=title,币种=d.market[i],编号=d.id[i],跟随=int(d.follow[i]),
                    版号=int(d.version[i]),首报UTC=stamp(d.at[i]),极值柱UTC=stamp(d.extreme[i]),现价=d.close[i],
                    全年=a[i,0],前段=a[i,1],后段=a[i,2],双段同向=int(a[i,1]>0 and a[i,2]>0),
                    结构结果=d.status[i],正式UTC=stamp(s.at[j]) if hit else '',提前根数=int((s.at[j]-d.at[i])/W) if hit else None,
                    正式时双段同向=int(any_both[j]) if hit else None,
                    分型六根bp=round(d.move6[i]*1e4,5),正式六根bp=round(s.move6[j]*1e4,5) if hit and ready[j] else None,
                    通过原条件=int(kept[i]),此前已发快验=int(earlier.get(d.code[i],d.at[i])<d.at[i]),
                    当根首次快验=int(d.firstQuick[i])))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('work',type=Path)
    cli.add_argument('out',type=Path)
    args=cli.parse_args()
    if not __debug__:
        raise RuntimeError('请启用 Python 断言')
    args.out.mkdir(parents=True,exist_ok=False)
    outputs=[[],[],[],[]]
    for sub in ['decO','decB','realO','realB']:
        run(args.work,sub,*outputs)
    for k,v in zip(['总表','逐条预报','分组','截断核对'],outputs):
        table(args.out/(k+'.csv'),v)
