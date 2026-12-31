"""固定过去完整 52 周，复核原快验、正式确认同一收盘的方向估计。"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np

from 方向复核 import W,WK,weekstart,ohlcv_frame,design_independent
from 方向统计 import ms,stamp
from 连续检验 import calendar,include,relative
from 统计 import measure,pct,table


SIZE=WK//W
H=26
NAMES=('原时刻','只查净空','全年同向','两段同向','两段分歧','两段未同向')


def fit(covs):
    assert len(covs) in (H,H*2)
    penalty=.005*len(covs)*SIZE
    return np.linalg.solve(sum(p[0] for p in covs)+penalty*np.eye(75),sum(p[1] for p in covs))


def score(b,notices):
    return score_at(b,[r for r in notices if r['quick'] or r['formal']])


def score_at(b,notices):
    """仅接收截至结束收盘的原始行情和上层信号，不读未来状态账本。"""
    start,end=int(b[0,0]),int(b[-1,0]+W)
    f=ohlcv_frame(b,start,end)
    x=design_independent(f,False)
    first=weekstart(int(f.at[306])+WK-W)
    labels=np.sign(f.c[6:]-f.o[1:-5])
    rows=[r for r in notices if first+52*WK<=r['at']<=end]
    at=np.array([r['at'] for r in rows])
    ix=np.searchsorted(f.at,at)
    assert np.all(np.diff(at)>=0) and np.array_equal(f.at[ix],at)
    assert np.array_equal(f.c[ix],[r['close'] for r in rows])
    coefs=[]
    res={}
    for t in range(first,end+1,WK):
        if len(coefs)>=H*2:
            left,right=np.searchsorted(at,[t,t+WK])
            if right>left:
                q=ix[left:right]
                assert f.at[q[0]]>=t and f.at[q[-1]]<t+WK
                assert coefs[-1][2]==t-W and coefs[-H-1][2]==t-H*WK-W
                cols=[fit(coefs[-2*H:]),fit(coefs[-2*H:-H]),fit(coefs[-H:])]
                values=x[q]@np.stack(cols,axis=1)
                for r,vec in zip(rows[left:right],values):
                    assert r.get('ready',True) and r['at']>coefs[-1][2] and np.isfinite(vec).all()
                    res[r['key']]=tuple(map(float,vec*r['side']))
        if t+WK-W>end:
            break
        i,j=np.searchsorted(f.at[6:],[t,t+WK])
        assert i>=300 and j-i==SIZE and f.at[j-1+6]==t+WK-W
        block=x[i:j]
        coefs.append((block.T@block,block.T@labels[i:j],int(f.at[j-1+6])))
    assert len(res)==len(rows)
    return res


def flags(r,estimates):
    whole,early,late=estimates
    side=tuple(s>0 for s in (early,late))
    tags=[NAMES[0]]
    if r['formal'] or r['clearance']>=.25:
        if not r['formal']:
            tags.append(NAMES[1])
        if whole>0:
            tags.append(NAMES[2])
        tags.append(NAMES[3 if all(side) else 4 if any(side) else 5])
    return tags


def compare_notice(sub,coin,rows,estimates):
    count=positive=0
    err=0.
    for r in rows:
        q=r.get('split')
        ready=r['formal'] and r['key'] in estimates
        assert ready==(q is not None)
        if not ready:
            continue
        a,b,c=estimates[r['key']]
        z=(q['annual'],q['earlier'],q['later'])
        err=max(err,max(abs(x-y) for x,y in zip(z,(a,b,c))))
        assert q['both']==(b>0 and c>0) and (z[0]>0)==(a>0)
        assert r['trained']==weekstart(r['at'])-W and r['at']==r['seen']
        count+=1
        positive+=q['both']
    assert err<1e-9
    return dict(来源=sub,合约=coin,全部正式=sum(r['formal'] for r in rows),
                预热充分=count,双段同向=positive,最大分差=err,分类差异=0)


def produce(work,sub,coin,cut,verify,checks):
    data=work/sub
    spec=json.loads((data/'design.json').read_bytes())
    name=data/(coin+'_bars.csv')
    book=json.loads((work/('app-'+sub)/(coin+'.json')).read_bytes())
    assert spec['direction']==book['version']=='chan-price-1.0.1' and book['first']==spec['start']+W
    notices=book.pop('notices')
    b=np.loadtxt(name,delimiter=',',skiprows=1)
    assert b[0,0]==spec['start'] and b[-1,0]+W==spec['end']
    estimates=score(b,notices)
    assert book['splitVersion']=='chan-split-1.0'
    checks.append(compare_notice(sub,coin,notices,estimates))
    if cut is None:
        return
    classes={r['key']:flags(r,estimates[r['key']]) for r in notices if r['key'] in estimates}
    # 另开只读句柄，用 max_rows 真正截断 OHLCV。局部周只用于预测，不入训练。
    limit=(cut-spec['start'])//W
    prefix=np.loadtxt(name,delimiter=',',skiprows=1,max_rows=limit)
    prior=[r for r in notices if r['at']<=cut]
    old=score(prefix,prior)
    wanted={r['key'] for r in prior if r['key'] in estimates}
    assert len(old)>0 and set(old)==wanted
    err=max(abs(a-bb) for k in old for a,bb in zip(old[k],estimates[k]))
    assert err<1e-9 and all(classes[r['key']]==flags(r,old[r['key']]) for r in prior if r['key'] in old)
    verify.append(dict(来源=sub,合约=coin,截止=stamp(cut),截断柱数=len(prefix),匹配条数=len(old),最大差值=err,分类差异=0))
    p={r['key']:r for r in book['paths']}
    o={r['key']:r for r in book['outcomes']}
    events=[]
    for r in notices:
        k=r['key']
        if k not in estimates:
            continue
        i=(r['at']-spec['start'])//W-1
        path=p.get(k)
        move=None
        if path is not None:
            assert path['at']==r['at']+6*W and path['entry']==b[i+1,1] and path['finish']==b[i+6,4]
            move=(path['finish']/path['entry']-1)*r['side']
            assert math.isclose(move,path['move'],abs_tol=1e-12) and (move>0)==(path['move']>0)
        else:
            assert i+6>=len(b)
        outcome=o.get(k)
        hit=bool(outcome and outcome['status']=='原极值确认')
        due=outcome['at'] if hit else None
        if hit:
            assert 0<due-r['at']<=48*W
        ident=(r['id'],r['follow'],r['price'],r['extreme'])
        key=ident+(r['at'],r['version'],r['formal'])
        match=ident+(r['at'] if r['formal'] else due,)
        events.append(dict(key=key,match=match,body=r,market=coin,at=r['at'],move=move,clock=due,
                           hit=hit,lead=(due-r['at'])//W if hit else None,tags=classes[k],scores=estimates[k]))
    print(sub,coin,len(events),'首报，前缀通过',len(old),flush=True)
    return events


def group_names(item):
    r=item['body']
    return ('全部',item['market'],'买' if r['side']==1 else '卖',
            '类二' if r['follow'] else ['','一类','二类','三类'][r['kind']])


def compare(venue,coin,full,recent,changes):
    for formal in (False,True):
        def active(e):
            return {x['key']:x for x in e if x['at']>=ms('2026-09-01') and x['body']['formal']==formal}
        a,b=active(full),active(recent)
        assert a.keys()==b.keys() and a
        for k in a:
            assert a[k]['hit']==b[k]['hit'] and a[k]['move']==b[k]['move']
        for i,what in enumerate(['全年','前半年','后半年']):
            dif=[abs(a[k]['scores'][i]-b[k]['scores'][i]) for k in a]
            mismatch=sum((a[k]['scores'][i]>0)!=(b[k]['scores'][i]>0) for k in a)
            changes.append(dict(平台=venue,合约=coin,阶段='正式' if formal else '快验',模型=what,共同原时刻=len(a),
                                最大分差=max(dif),符号变化=mismatch,
                                两段同向入选变化=sum((NAMES[3] in a[k]['tags'])!=(NAMES[3] in b[k]['tags']) for k in a)))


def summarize(venue,events,result,parts):
    for title,ranges in calendar().items():
        if title=='2021探索':
            continue
        # 2022 年起两所均可取满此前一年的已完成标签。
        now=include(events,ranges,False)
        for e in now:
            e['groups']=group_names(e)
        for group in ('全部','BTC','ETH','买','卖','一类','二类','三类','类二'):
            rows=[e for e in now if group in e['groups']]
            strict={e['match'] for e in rows if e['body']['formal']}
            for formal in [False,True]:
                candidates=[e for e in rows if e['body']['formal']==formal]
                base=include(candidates,ranges,True)
                assert base and all(e['move'] is not None for e in base)
                expected=len(base) if formal else sum(NAMES[1] in e['tags'] for e in base)
                assert sum(sum(t in e['tags'] for t in NAMES[3:]) for e in base)==expected
                for tag in NAMES:
                    if formal and tag==NAMES[1]:
                        continue
                    if group!='全部' and tag not in (NAMES[0],NAMES[3]):
                        continue
                    used=[e for e in base if tag in e['tags']]
                    n=len(used)
                    hit=[e for e in used if e['hit']]
                    prices=[e['move'] for e in used]
                    cover={e['match']:e['lead'] for e in candidates if tag in e['tags'] and e['hit'] and
                           e['match'] in strict and any(a<=e['at']<e['clock']<b for a,b in ranges)}
                    price=sum(v>0 for v in prices)
                    delta=100*(price/n-sum(e['move']>0 for e in base)/len(base)) if n else None
                    data=dict(平台=venue,时间段=title,阶段='正式' if formal else '快验',分组=group,筛选=tag,提示=n,
                              保留率=pct(n,len(base)),六根顺向数=price,六根顺向率=pct(price,n),
                              顺向差pp=round(delta,4) if n else None,均值bp=measure([v*1e4 for v in prices]),
                              结构命中=None if formal else len(hit),确认率=None if formal else pct(len(hit),n),
                              命中早中位=measure([e['lead'] for e in hit],50),正式总数=len(strict),
                              覆盖=None if formal else len(cover),覆盖率=None if formal else pct(len(cover),len(strict)),
                              全体平均提前=None if formal or not strict else round(sum(cover.values())/len(strict),4))
                    if group=='全部':
                        ci={k:None for k in ['周数','有效重抽','方向下限','方向上限','结构下限','结构上限']}
                        if tag in (NAMES[2],NAMES[3]) and n:
                            ci.update(relative(used,base,ranges))
                            if formal:
                                ci['结构下限']=ci['结构上限']=None
                        result.append({**data,**ci})
                    else:
                        parts.append(data)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('work',type=Path,help='主复算产生的底稿目录')
    cli.add_argument('out',type=Path,help='新的补充统计目录')
    args=cli.parse_args()
    if not __debug__:
        raise RuntimeError('请启用 Python 断言')
    args.out.mkdir(exist_ok=False,parents=True)
    results,parts,changes,verify,checks=[],[],[],[],[]
    for venue,segment in [('OKX','decO'),('Binance','decB')]:
        events=[]
        for coin in ('BTC','ETH'):
            full=produce(args.work,'long-'+venue,coin,ms('2025-01-01'),verify,checks)
            recent=produce(args.work,segment,coin,ms('2026-10-03'),verify,checks)
            compare(venue,coin,full,recent,changes)
            events.extend(full)
        summarize(venue,events,results,parts)
        print(venue,'完成',flush=True)
    for sub in ('realO','realB','realL','peerB','stressO'):
        for coin in ('BTC','ETH'):
            produce(args.work,sub,coin,None,verify,checks)
        print(sub,'正式点全量对照通过',flush=True)
    for name,rows in [('同柱方向',results),('分组',parts),('历史起点',changes),('物理截断',verify),
                      ('盘面分数核对',checks)]:
        table(args.out/(name+'.csv'),rows)


if __name__=='__main__':
    main()
