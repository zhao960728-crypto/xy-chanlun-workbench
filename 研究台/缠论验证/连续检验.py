"""先按可见的快验首发与过去周分数确定分层，再读方向和处置结果。全期为补充诊断。"""
from __future__ import annotations
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import median

import numpy as np
from 方向统计 import W, WEEK, DAY, ms, stamp
from 统计 import table, pct, measure

ORDER=['快验','同柱净空','同柱零界','同柱分位','方向观察','正式确认','正式同向']
BASE={'OKX':('realO','decO'),'Binance':('realB','decB')}


def week(t):
    return (t+3*DAY)//WEEK


def classify(notices):
    """不接收处置和价格标签。分币、分支使用上周及此前 25 周，周内阈值不更新。"""
    bins=defaultdict(list)
    cutoffs={}
    prior=0
    for r in notices:
        t=r['at']
        assert t>=prior
        prior=t
        if not r['ready']:
            continue
        if r['formal']:
            yield r,['正式确认']+(['正式同向'] if r['aligned'] else []),None,None
        elif r['quick'] or r['watch']:
            tags=[]
            pivot=None
            n=None
            if r['quick']:
                b=r['extension']
                w=week(t)
                assert r['trained']==w*WEEK-3*DAY-W and r['origin']==t and r['score'] is not None
                if (w,b) not in cutoffs:
                    prior_values=[v for k in range(w-26,w) for v in bins[k,b]]
                    cutoffs[w,b]=(median(prior_values) if len(prior_values)>=20 else None,len(prior_values))
                pivot,n=cutoffs[w,b]
                tags.append('快验')
                if r['clearance']>=.25:
                    tags.append('同柱净空')
                    if r['score']>0:
                        tags.append('同柱零界')
                    if pivot is not None and r['score']>pivot:
                        tags.append('同柱分位')
                bins[w,b].append(r['score'])
                assert ('同柱零界' in tags)==r['watch']
            if r['watch']:
                tags.append('方向观察')
            yield r,tags,pivot,n


def load(path):
    bins=defaultdict(list)
    for symbol in ['BTC','ETH']:
        doc=json.loads((path/(symbol+'.json')).read_bytes())
        assert doc['version']=='chan-price-1.0.1'
        classified=list(classify(doc['notices']))
        # 对逐段前缀重复选层，加入未来周不允许改变过去的分位或分层。
        for st in ['2023-01-01','2024-01-01','2025-01-01','2026-06-01','2026-09-01','2026-12-01']:
            t=ms(st)
            if doc['first']<t<doc['notices'][-1]['at']:
                assert list(classify([v for v in doc['notices'] if v['at']<t]))==[x for x in classified if x[0]['at']<t]
        paths={p['key']:p for p in doc['paths']}
        outcomes={o['key']:o for o in doc['outcomes']}
        for r,tags,pivot,n in classified:
            p=paths.get(r['key'])
            o=outcomes.get(r['key'])
            nxt=None if p is None else p['move']
            if p is not None:
                assert p['at']==r['at']+6*W and math.isclose(nxt,(p['finish']/p['entry']-1)*r['side'],abs_tol=1e-12)
            hit=o is not None and o['status']=='原极值确认'
            due=o['at'] if hit else None
            if hit:
                assert r['at']<due<=r['at']+48*W
            key=(r['id'],r['follow'],r['version'],r['at'],r['extreme'],r['price'])
            pair=(r['id'],r['follow'],r['extreme'],r['price'],r['at'] if r['formal'] else due)
            row=dict(at=r['at'],key=key,match=pair,move=nxt,hit=hit,clock=due,
                     lead=None if not hit else int((due-r['at'])/W),n=n,pivot=pivot,body=r)
            for tag in tags:
                bins[tag].append(row)
    for tag,a in bins.items():
        assert len({x['key'] for x in a})==len(a),tag
    return bins


def calendar():
    dates=['2021-01-01','2022-01-01','2023-01-01','2024-01-01','2025-01-01','2025-08-18',
           '2025-12-01','2026-06-01','2026-09-01','2026-12-01','2026-12-26']
    names=['2021探索','2022探索','2023复核','2024迁移','2025迁移','原仓库预热段','仓库同期前段','仓库同期中段','九至十一月','十二月']
    windows={t:[(ms(a),ms(b))] for t,a,b in zip(names,dates,dates[1:])}
    windows['两段迁移合并']=windows['2024迁移']+windows['2025迁移']
    windows['九月至末段']=[(ms('2026-09-01'),ms('2026-12-26'))]
    windows['近年合并']=windows['仓库同期前段']+windows['仓库同期中段']+windows['九月至末段']
    return windows


def include(a,intervals,mature):
    return [x for x in a if any(x['at']>=lo and (x['at']<=hi-48*W if mature else x['at']<hi)
                               for lo,hi in intervals)]


def relative(a,base,periods):
    n=week(periods[-1][1]-48*W)-week(periods[0][0])+1
    rng=np.random.default_rng(20261227)
    idx=rng.integers(0,n,(10000,n))
    def pack(orders):
        counts=np.zeros((n,3))
        for r in orders:
            counts[week(r['at'])-week(periods[0][0])]+=[1,r['move']>0,r['hit']]
        return counts[idx].sum(1)
    u,v=pack(a),pack(base)
    keep=(u[:,0]>0)&(v[:,0]>0)
    u=u[keep]
    v=v[keep]
    result={'周数':n,'有效重抽':int(sum(keep))}
    for j,name in [(1,'方向'),(2,'结构')]:
        d=(u[:,j]/u[:,0]-v[:,j]/v[:,0])*100
        for k,q in [('下限',2.5),('上限',97.5)]:
            result[name+k]=measure(d,q)
    return result


def analyze(work,venue,out,changes,details):
    long=load(work/('app-long-'+venue))
    old,recent=[load(work/('app-'+folder)) for folder in BASE[venue]]
    for title,periods in calendar().items():
        cold=old if periods[0][0]<ms('2025-08-18') else recent
        for label,data in [('连续',long),('分段',cold)]:
            if title=='原仓库预热段' and label=='分段':
                continue
            official=include(data['正式确认'],periods,False)
            all_events={r['match'] for r in official}
            assert len(all_events)==len(official)
            q=include(data['快验'],periods,True)
            unavailable=sum(x['pivot'] is None for x in q)
            for tag in ORDER:
                batch=include(data[tag],periods,True)
                if label=='连续' and title!='原仓库预热段':
                    other=include(cold[tag],periods,True)
                    a={x['key'] for x in batch}
                    b={x['key'] for x in other}
                    changes.append(dict(平台=venue,时间段=title,方法=tag,连续=len(a),分段=len(b),同报=len(a&b),
                                        仅连续=len(a-b),仅分段=len(b-a),交并比=pct(len(a&b),len(a|b))))
                ok=[r for r in batch if r['hit']]
                prices=[r['move'] for r in batch]
                favorable=sum(x>0 for x in prices)
                reach={r['match']:r['lead'] for r in data[tag] if r['hit'] and r['match'] in all_events
                       and any(lo<=r['at']<r['clock']<hi for lo,hi in periods)}
                formal=tag.startswith('正式')
                lag=[r['lead'] for r in ok]
                detail=relative(batch,q,periods) if tag=='同柱分位' else {}
                q_rate=sum(x['move']>0 for x in q)/len(q)
                q_hit=sum(x['hit'] for x in q)/len(q)
                advantage=round(100*(favorable/len(batch)-q_rate),4) if batch and not formal else None
                gap=round(100*(len(ok)/len(batch)-q_hit),4) if batch and not formal else None
                item=dict(平台=venue,时间段=title,起点模式=label,方法=tag,开始=stamp(periods[0][0]),截止=stamp(periods[-1][1]),
                    快验总数=len(q),分位未预热数=unavailable,分位未预热率=pct(unavailable,len(q)),
                    提示=len(batch),六根顺向数=favorable,六根顺向率=pct(favorable,len(batch)),顺向差pp=advantage,
                    均值bp=measure(np.array(prices)*1e4),结构命中=None if formal else len(ok),
                    确认率=None if formal else pct(len(ok),len(batch)),确认差pp=gap,
                    命中提前中位=measure(lag,50),命中提前均值=measure(lag),正式总数=len(official),
                    覆盖=None if formal else len(reach),覆盖率=None if formal else pct(len(reach),len(official)),
                    全体平均提前=None if formal else round(sum(reach.values())/len(official),4))
                item.update({k:detail.get(k) for k in ['周数','有效重抽','方向下限','方向上限','结构下限','结构上限']})
                out.append(item)
                if tag=='同柱分位' and title not in ['近年合并','两段迁移合并','九月至末段']:
                    keys={r['key'] for r in batch}
                    for r in q:
                        b=r['body']
                        details.append(dict(平台=venue,时间段=title,起点模式=label,快验时刻UTC=stamp(r['at']),编号=b['id'],
                            版本=b['version'],跟随=b['follow'],延伸=b['extension'],历史数=r['n'],过去中位数=r['pivot'],
                            有符号分数=b['score'],余量=b['clearance'],同柱通过=int(r['key'] in keys),
                            确认=int(r['hit']),提前=r['lead'],六根bp=round(r['move']*1e4,4)))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('work',type=Path)
    cli.add_argument('out',type=Path)
    args=cli.parse_args()
    if not __debug__:
        raise RuntimeError('请启用断言')
    out=[]; differences=[]; events=[]
    for venue in BASE:
        analyze(args.work,venue,out,differences,events)
        print(venue,'完成')
    args.out.mkdir(parents=True,exist_ok=False)
    table(args.out/'连续与分段.csv',out)
    table(args.out/'起点敏感性.csv',differences)
    table(args.out/'原柱分位明细.csv',events)
