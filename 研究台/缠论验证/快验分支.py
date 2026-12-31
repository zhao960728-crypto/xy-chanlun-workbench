"""快验当根的两种首报及固定 13 周弱势筛选，仅作补充验证。"""
from __future__ import annotations
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from 方向统计 import W, WEEK, ms, stamp
from 方向复核 import weekstart
from 统计 import table, pct, measure
from 连续检验 import calendar, include, relative

NAMES=('分型初现','反向延伸')
TESTS=('全体快验','当根保留','近期偏弱','反向延伸','分型初现')
LAG=48*W
HISTORY=13*WEEK


def read(work, sub):
    """每个独立时钟只放当天可读的字段。收盘快验、四小时成熟标签、正式点分开。"""
    inputs, labels, resolved, strict = [], [], {}, []
    source=work/sub
    spec=json.loads((source/'design.json').read_bytes())
    for coin in ['BTC','ETH']:
        doc=json.loads((work/('app-'+sub)/(coin+'.json')).read_bytes())
        assert doc['version']=='chan-price-1.0.1' and doc['first']==spec['start']+W
        books={p['key']:p for p in doc['paths']}
        outcome={p['key']:p for p in doc['outcomes']}
        needed=set()
        quick=[p for p in doc['notices'] if p['quick']]
        for p in quick:
            needed.update([p['at']-W,p['at'],p['at']+5*W])
        prices={}
        with (source/(coin+'_bars.csv')).open(encoding='utf-8-sig') as f:
            prev=spec['start']-W
            for row in csv.reader(f):
                if row[0]=='open_ms':
                    continue
                at=int(row[0])
                assert at==prev+W
                if at in needed:
                    prices[at]=(float(row[1]),float(row[4]))
                prev=at
        assert prev+W==spec['end']
        for p in doc['notices']:
            if not p['formal'] and not p['quick']:
                continue
            at=p['at']
            ident=(p['id'],p['follow'],p['price'],p['extreme'])
            if p['formal']:
                strict.append(dict(at=at,match=ident+(at,)))
                continue
            assert p['origin']==at and p['seen']<=at and type(p['extension']) is bool
            assert p['close']==prices[at-W][1]
            key=ident+(at,p['version'])
            inputs.append(dict(at=at,key=key,branch=int(p['extension']),coin=coin,side=p['side'],
                               kind=4 if p['follow'] else p['kind']))
            o=outcome.get(p['key'])
            hit=o is not None and o['status']=='原极值确认'
            due=o['at'] if hit else None
            if hit:
                assert 0<due-at<=LAG
            move=None
            if at+6*W<=spec['end']:
                a,b=prices[at][0],prices[at+5*W][1]
                move=(b-a)*p['side']/a
                path=books[p['key']]
                assert path['at']==at+6*W and (path['entry'],path['finish'])==(a,b)
                assert abs(path['move']-move)<1e-12 and (path['move']>0)==(move>0)
            if at+LAG<=spec['end']:
                labels.append((at+LAG,int(p['extension']),int(move>0)))
            resolved[key]=dict(move=move,hit=hit,clock=due,lead=(due-at)//W if hit else None,
                               match=ident+(due,))
    assert len(inputs)==len(resolved)
    assert len({r['key'][:2] for r in inputs})==len(inputs)
    assert len({r['match'] for r in strict})==len(strict)
    return (spec['start'],spec['end']), sorted(inputs,key=lambda r:r['at']),sorted(labels),resolved,strict


def predict(bounds, inputs, labels):
    """只读严格早于周界的成熟结果。周内不切换分支。"""
    begin,end=bounds
    first=weekstart(begin+W+LAG+WEEK-W)+HISTORY
    raw=sorted(r['at'] for r in inputs)
    row=0
    entries=0
    n=Counter()
    wins=Counter()
    first_label=0
    states=[]
    alerts=[]
    for start in range(first,end+1,WEEK):
        while entries<len(labels) and labels[entries][0]<start:
            _,b,g=labels[entries]
            n[b]+=1
            wins[b]+=g
            entries+=1
        while first_label<entries and labels[first_label][0]<start-HISTORY:
            _,b,g=labels[first_label]
            n[b]-=1
            wins[b]-=g
            first_label+=1
        assert sum(n.values())==entries-first_label
        if first_label<entries:
            assert start-HISTORY<=labels[first_label][0]<=labels[entries-1][0]<start
        weak=[n[b]>=30 and 2*wins[b]+n[b]**.5<n[b] for b in range(2)]
        for b in range(2):
            states.append(dict(周界=stamp(start),分支=NAMES[b],起始成熟=stamp(start-HISTORY),
                               最迟可用=stamp(start-W),历史样本=n[b],历史顺向=wins[b],
                               历史顺向率=pct(wins[b],n[b]),近期偏弱=int(weak[b])))
        while row<len(raw) and raw[row]<start+WEEK:
            r=inputs[row]
            if start<=raw[row]<=end:
                assert r['at']==raw[row]
                b=r['branch']
                alerts.append(dict(**r,week=start,weak=weak[b],past=n[b],wins=wins[b]))
            row+=1
    return alerts, states


def check_prefix(venue, sub, raw, cuts):
    bounds, inputs, labels, _, _=raw
    alerts, states=predict(bounds,inputs,labels)
    for day in ['2023-01-01','2024-01-01','2025-08-18','2026-06-01','2026-09-01','2026-12-01','2026-12-24']:
        cut=ms(day)
        if not bounds[0]+HISTORY+2*WEEK<cut<bounds[1]:
            continue
        # 真正截断触发与标签两条输入流，去掉预测时刻尚未成熟的行。
        for clock in [cut-W,cut]:
            trigger=[r for r in inputs if r['at']<=clock]
            past=[r for r in labels if r[0]<=clock]
            trial,hist=predict((bounds[0],clock),trigger,past)
            assert trial==[r for r in alerts if r['at']<=clock] and hist==states[:len(hist)]
            cuts.append(dict(平台=venue,来源=sub,截止=stamp(clock),快验条数=len(trigger),成熟标签=len(past),
                             有效首报=len(trial),判断差异=0))
    return alerts,states


def analyze(venue, data, output, subgroups):
    bounds, inputs, labels, resolved, strict=data
    snapshots,_=predict(bounds,inputs,labels)
    events=[dict(**r,**resolved[r['key']]) for r in snapshots]
    for title, intervals in calendar().items():
        full=include(events,intervals,False)
        base=include(full,intervals,True)
        real={r['match'] for r in include(strict,intervals,False)}
        assert base and all(r['move'] is not None for r in base)
        for r in full:
            r['groups']=('全部',r['coin'],'买' if r['side']>0 else '卖',
                         ('','一类','二类','三类','类二')[r['kind']])
        for group in ('全部','BTC','ETH','买','卖','一类','二类','三类','类二'):
            base_g=[r for r in base if group in r['groups']]
            if not base_g:
                continue
            first=sum(r['move']>0 for r in base_g)/len(base_g)
            ok=sum(r['hit'] for r in base_g)/len(base_g)
            take=[lambda r:True,lambda r:not r['weak'],lambda r:r['weak'],
                  lambda r:r['branch']==1,lambda r:r['branch']==0]
            n=[]
            for label,filt in zip(TESTS,take):
                rows=[r for r in base_g if filt(r)]
                size=len(rows)
                n.append(size)
                wins=sum(r['move']>0 for r in rows)
                hits=[r for r in rows if r['hit']]
                out=dict(平台=venue,分期=title,分组=group,口径=label,快验=len(base_g),样本=size,保留率=pct(size,len(base_g)),
                         顺向=wins,顺向率=pct(wins,size),顺向差pp=round((wins/size-first)*100,4) if size else None,
                         均值bp=measure([r['move']*1e4 for r in rows]),命中=len(hits),命中率=pct(len(hits),size),
                         命中差pp=round((len(hits)/size-ok)*100,4) if size else None,
                         命中提前中位=measure([r['lead'] for r in hits],50))
                if group=='全部':
                    cover={r['match']:r['lead'] for r in full if filt(r) and r['hit'] and r['match'] in real and
                           any(a<=r['at']<r['clock']<b for a,b in intervals)}
                    ci=relative(rows,base,intervals) if size and label!='全体快验' else {}
                    entries={k:ci.get(k) for k in ['周数','有效重抽','方向下限','方向上限','结构下限','结构上限']}
                    out.update(正式点=len(real),提前覆盖=len(cover),覆盖率=pct(len(cover),len(real)),
                               全体平均提前=round(sum(cover.values())/len(real),4),**entries)
                    output.append(out)
                else:
                    subgroups.append(out)
            assert n[0]==n[1]+n[2]==n[3]+n[4]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    if not __debug__:
        raise RuntimeError('请启用 Python 断言')
    args.out.mkdir(exist_ok=False,parents=True)
    output,subgroups,cuts,states,overlaps,detail=[],[],[],[],[],[]
    for venue,part in [('OKX','decO'),('Binance','decB')]:
        data=read(args.work,'long-'+venue)
        alerts,model=check_prefix(venue,'long-'+venue,data,cuts)
        states.extend(dict(平台=venue,**r) for r in model)
        compare=read(args.work,part)
        recent,_=check_prefix(venue,part,compare,cuts)
        for day in ['2025-12-01','2026-09-01']:
            a={r['key']:r for r in alerts if ms(day)<=r['at']<ms('2026-12-26')}
            b={r['key']:r for r in recent if ms(day)<=r['at']<ms('2026-12-26')}
            both=set(a)&set(b)
            overlaps.append(dict(平台=venue,起点=day,连续=len(a),分段=len(b),共同=len(both),
                                 分支变化=sum(a[k]['branch']!=b[k]['branch'] for k in both),
                                 历史计数变化=sum((a[k]['past'],a[k]['wins'])!=(b[k]['past'],b[k]['wins']) for k in both),
                                 偏弱判定变化=sum(a[k]['weak']!=b[k]['weak'] for k in both)))
        for r in alerts:
            key=r['key']
            after=data[3][key]
            detail.append(dict(平台=venue,币种=r['coin'],编号=key[0],跟随=key[1],版本=key[-1],时间=stamp(r['at']),
                               分支=NAMES[r['branch']],周界=stamp(r['week']),过去样本=r['past'],过去顺向=r['wins'],
                               近期偏弱=int(r['weak']),事后六根基点=None if after['move'] is None else after['move']*1e4,
                               事后命中=int(after['hit']),事后提前=after['lead']))
        analyze(venue,data,output,subgroups)
    for name,rows in [('分期总表',output),('分组',subgroups),('截断',cuts),('周界',states),
                      ('起点',overlaps),('逐条',detail)]:
        table(args.out/(name+'.csv'),rows)
        print(name,len(rows))
    print('QUICK_BRANCH_OK')


if __name__=='__main__':
    main()
