"""方向观察的事后评分。运行程序不会载入本脚本或任何事后底稿。"""
from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path

os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
from 统计 import read, first, rules, validate, coverage, measure, pct, clock, table, gains

W=300000
DAY=86400000
WEEK=7*DAY
G='方向观察'
Q='快验'
X='精选预判'
E='仅延伸'
S='正式确认'
MAIN=(Q,G,X,E,S)
POINTS=('全部','一类','二类','三类','类二')
REPEATS=10000


def ms(v):
    return int(datetime.fromisoformat(v).replace(tzinfo=timezone.utc).timestamp()*1000)


def stamp(t):
    return datetime.fromtimestamp(t/1000,timezone.utc).strftime('%Y-%m-%d %H:%M')


def windows(cfg):
    if cfg['mode'] in ('december','2026-12-26'):
        return {'12月补查':[(ms('2026-12-01'),ms('2026-12-26'))]}
    if cfg['mode']=='2020-09-01':
        return {'2020早期压力':[(ms('2020-04-01'),ms('2020-09-01'))]}
    if cfg['mode']=='2026-12-01':
        dates=list(map(ms,['2025-12-01','2026-06-01','2026-09-01','2026-12-01']))
        tags=['同期前段','同期中段','同期末段']
    elif cfg['mode'] in ('develop','replicate'):
        dates=list(map(ms,['2025-12-01','2026-06-01','2026-09-01']))
        tags=['仓库开发','仓库选型']
        if cfg['mode']=='replicate':
            dates.append(cfg['end'])
            tags.append('仓库已见末段')
    else:
        dates=list(map(ms,['2021-01-01','2022-01-01','2023-01-01','2024-01-01','2025-01-01','2025-08-18']))
        tags=['2021探索','2022探索','2023复核','2024迁移','2025迁移']
    out={k:[(a,b)] for k,a,b in zip(tags,dates,dates[1:]) if b<=cfg['end']}
    if '2025迁移' in out:
        out['两段迁移合并']=out['2024迁移']+out['2025迁移']
    if cfg['mode']=='replicate':
        out['同期末段']=[(ms('2026-09-01'),ms('2026-12-01'))]
    return out


def mask(t,intervals,tail=48,last=None):
    flag=np.zeros(len(t),dtype=bool)
    for lo,hi in intervals:
        end=(t<=hi-tail*W) if tail else ((t<=hi) if hi==last else (t<hi))
        flag|=(t>=lo)&end
    return flag


def price_labels(root,d):
    d.mov={n:np.full(len(d.id),np.nan) for n in (1,3,6,12,24)}
    d.later={n:np.full(len(d.id),np.nan) for n in (1,2,3)}
    d.entry=np.full(len(d.id),np.nan)
    d.finish6=np.full(len(d.id),np.nan)
    for m in ('BTC','ETH'):
        a=np.loadtxt(root/f'{m}_5_prices.csv',skiprows=1,delimiter=',',usecols=(0,1,4))
        t,o,c=a.T
        assert np.all(np.diff(t)==W)
        j=np.flatnonzero(d.market==m)
        i=np.searchsorted(t,d.at[j])
        assert np.all(t[i]==d.at[j]) and np.all(c[i]==d.close[j])
        ok=i+1<len(t)
        d.entry[j[ok]]=o[i[ok]+1]
        complete=i+6<len(t)
        d.finish6[j[complete]]=c[i[complete]+6]
        for target,delay,n in ([(d.mov[k],0,k) for k in d.mov]+[(d.later[k],k,6) for k in d.later]):
            valid=i+n+delay<len(t)
            z=j[valid]
            x=i[valid]+delay
            target[z]=(c[x+n]/o[x+1]-1)*d.side[z]
    np.testing.assert_allclose(d.move6,d.mov[6],atol=1.e-12)
    assert np.array_equal(d.move6>0,d.mov[6]>0)


def join(root,cfg):
    d,s=read(root,5,'watch'),read(root,5,'strict')
    strict={(s.id[i],s.follow[i],s.at[i]):i for i in range(len(s.id))}
    old=rules(d)
    validate(d,s,old['原始首报'],strict,cfg['end'])
    price_labels(root,d)
    price_labels(root,s)
    found=[]
    for m in ('BTC','ETH'):
        with (root/f'{m}_scores.csv').open(encoding='utf-8-sig') as f:
            found.extend(csv.DictReader(f))
    j=np.flatnonzero(d.quick>0)
    assert len(j)==len(found)
    index=np.full(int(d.code.max())+1,-1)
    index[d.code[old[Q]]]=old[Q]
    d.origin=np.full(len(d.id),-1)
    d.origin[j]=index[d.code[j]]
    q=d.origin[j]
    assert np.all(q>=0) and np.all(q<=j)
    def col(k):
        return np.array([float(v[k]) if v[k] else np.nan for v in found])
    assert np.array_equal(d.id[j],[v['id'] for v in found])
    for k,a in [('follow',d.follow[j]),('version',d.version[j]),('at',d.at[j]),
                ('quickAt',d.at[q]),('quickVersion',d.version[q]),('extension',d.selected[j])]:
        assert np.array_equal(col(k),a)
    d.margin=np.full(len(d.id),np.nan)
    d.score=d.margin.copy()
    d.margin[j]=col('clearance')
    d.score[j]=col('score')
    fitted=np.isfinite(d.score[j])
    week=((d.at[j]+3*DAY)//WEEK)*WEEK-3*DAY
    assert np.all(col('trainedThrough')[fitted]==week[fitted]-W)
    assert np.array_equal(col('samples')>0,fitted)
    price=(d.score>=0) if cfg['direction']=='chan-price-1.0' else (d.score>0)
    guard=d.margin>=.25
    ok=price & guard
    methods={k:old[k] for k in ('原始首报',X,Q)}
    methods.update({G:first(d,ok),'同刻通过':first(d,ok & (d.firstQuick>0)),
                    E:first(d,ok & (d.selected>0)),'只看余量':first(d,guard),
                    '只看分数':first(d,price),'离开至少1.5':first(d,ok & (d.move>=1.5)),
                    S:np.arange(len(s.id))})
    assert np.array_equal(j[col('released')>0],methods[G])
    assert np.all(d.at[methods[G]]>=d.at[d.origin[methods[G]]])
    return d,s,strict,methods


def rate(x):
    return pct(int(np.sum(x)),len(x))


def same(d,g):
    q=d.origin[g]
    return ((d.version[q]==d.version[g]) & (d.seen[q]==d.seen[g]) & (d.extreme[q]==d.extreme[g]) &
            (d.price[q]==d.price[g]) & (d.side[q]==d.side[g]) & (d.follow[q]==d.follow[g]))


def score(d,ix,strict=False):
    out={'提示':len(ix),'六根顺向数':int(sum(d.move6[ix]>0))}
    if not np.all(np.isfinite(d.move6[ix]) & np.isfinite(d.boundary[ix])):
        raise ValueError('成熟观察缺少方向标签')
    for n in d.mov:
        out[f'{n}根顺向%']=rate(d.mov[n][ix]>0)
    out.update({'六根走平':int(sum(d.move6[ix]==0)),
                '均值bp':measure(d.move6[ix]*1e4),'中位bp':measure(d.move6[ix]*1e4,50),
                '顺向先达%':rate(d.boundary[ix]>0),'逆向先达%':rate(d.boundary[ix]<0),
                '未触达%':rate(d.boundary[ix]==0),'距极值P50':measure(d.age[ix],50)})
    for k,v in d.later.items():
        out[f'再等{k}根顺向%']=rate(v[ix]>0)
        out[f'再等{k}根均值bp']=measure(v[ix]*1e4)
    h=np.array([],int) if strict else ix[d.match[ix]>0]
    saved=[] if strict else (d.resolved[h]-d.at[h])/W
    out.update({'结构命中':None if strict else len(h),'原极值确认%':None if strict else pct(len(h),len(ix)),
                '命中早P50':measure(saved,50),'命中早均值':measure(saved),
                '早至少3根数':None if strict else int(np.sum(saved>=3))})
    return out


def independent(d,ix,width):
    # 编号先取首发，再按时间保留同一币种中最早且无重叠的机会。不同币种同一时间可保留。
    result=[]
    for m in ['BTC','ETH']:
        prev=-1
        for k in ix[d.market[ix]==m]:
            if d.at[k]>=prev:
                prev=d.at[k]+width*W
                result.append(k)
    return np.array(result,int)


def bootstrap(d,g,q,intervals):
    firstweek=(intervals[0][0]+3*DAY)//WEEK
    weeks=(intervals[-1][1]-48*W+3*DAY)//WEEK-firstweek+1
    rng=np.random.default_rng(20261227)
    sample=rng.integers(0,weeks,(REPEATS,weeks))
    def blocks(r):
        j=((d.at[r]+3*DAY)//WEEK-firstweek).astype(int)
        def total(x):
            return np.bincount(j,weights=x,minlength=weeks)[sample].sum(1)
        count=total(np.ones(len(r)))
        assert np.all(count>0)
        return total(d.move6[r]>0)*100/count, total(d.match[r])*100/count, total(d.move6[r])*1e4/count
    a,b,c=blocks(g)
    u,v,w=blocks(q)
    out={'周数':weeks,'重抽':REPEATS}
    for k,x in [('观察顺向%',a),('快验顺向%',u),('顺向差pp',a-u),('确认差pp',b-v),('均值bp',c),('均值差bp',c-w)]:
        out[k+'下限']=measure(x,2.5)
        out[k+'上限']=measure(x,97.5)
    return out

def comparison(d,methods,g,q,intervals,title,output,last):
    # 分母一，围绕满 48 根的快验跟踪，至多再看 48 根。按原版本时钟判断。
    arrivals={d.code[i]:i for i in methods[G]}
    # 合并年度也不能在跨期后才把上段快验配到下段的观察。
    period=np.full(len(d.at),-1,dtype=int)
    for number,bounds in enumerate(intervals):
        period[mask(d.at,[bounds],tail=0,last=last)]=number
    assert np.all(period[q]>=0) and np.all(period[g]>=0)
    by_q={k:[] for k in ('同刻','同版延后','换版延后','48根未发')}
    for j in q:
        i=arrivals.get(d.code[j])
        if i is None or period[i]!=period[j] or d.at[i]>d.at[j]+48*W:
            key='48根未发'
        elif i==j:
            key='同刻'
        elif same(d,np.array([i]))[0]:
            key='同版延后'
        else:
            key='换版延后'
        by_q[key].append(j)
    assert sum(map(len,by_q.values()))==len(q)
    for name,ids in by_q.items():
        z=np.array(ids,int)
        output['原快验去向'].append({'时间段':title,'去向':name,'快验数':len(z),'占快验%':pct(len(z),len(q)),
                                  '原时刻顺向%':rate(d.move6[z]>0),'原确认%':rate(d.match[z]>0),
                                  '原时刻均值bp':measure(d.move6[z]*1e4)})

    # 分母二，观察自身满 48 根，再与原提示同段、同版、同极值的部分配对。
    valid=same(d,g) & np.isin(d.origin[g],q) & (period[d.origin[g]]==period[g])
    for name,group in [('同版合计',valid),('同刻',valid & (g==d.origin[g])),
                       ('同版延后',valid & (g!=d.origin[g])),
                       ('延伸转分型',valid & (d.selected[d.origin[g]]>0) & (d.opposite[g]>0)),
                       ('延伸仍延伸',valid & (d.selected[g]>0) & (d.selected[d.origin[g]]>0) & (g!=d.origin[g]))]:
        i=g[group]
        j=d.origin[i]
        lag=((d.at[i]-d.at[j])/W).astype(int)
        assert np.all(lag>=0)
        alive=np.isnan(d.resolved[j]) | (d.resolved[j]>d.at[i])
        assert np.all(alive) and np.all(d.seen[i]==d.seen[j])
        common=lag<6
        until=np.full(len(i),np.nan)
        # 直接取原第六根收盘，避免把平价通过收益反算成微小正值。
        until[common]=(d.finish6[j[common]]/d.entry[i[common]]-1)*d.side[i[common]]
        b=(d.move6[i]>0).astype(int)
        a=(d.move6[j]>0).astype(int)
        both=(d.match[i]>0)&(d.match[j]>0)&(d.resolved[i]==d.resolved[j])
        output['同版时点配对'].append({'时间段':title,'组别':name,'同段同版数':len(i),'满期观察总数':len(g),
            '等待P50':measure(lag,50),'等待均值':measure(lag),'原时刻六根%':rate(a),'观察六根%':rate(b),
            '顺向差pp':measure((b-a)*100),'未顺转顺':int(sum(b>a)),'顺转未顺':int(sum(b<a)),
            '次开价格改善bp':measure((1-d.entry[i]/d.entry[j])*d.side[i]*1e4),
            '原六根均值bp':measure(d.move6[j]*1e4),'观察六根均值bp':measure(d.move6[i]*1e4),
            '能赶上原截止':int(sum(common)),'同截止原顺向%':rate(a[common]),
            '同截止观察顺向%':rate(until[common]>0),'两层均命中':int(sum(both)),
            '平均少提前根数':measure(lag[both]),'原时刻确认%':rate(d.match[j]>0),
            '原截止观察确认%':rate((d.match[i]>0)&(d.resolved[i]<=d.at[j]+48*W))})


def cases(d,indices,title):
    for i in indices:
        j=d.origin[i]
        delay=int((d.at[i]-d.at[j])/W)
        equal=same(d,np.array([i]))[0]
        yield {'时间段':title,'合约':d.market[i],'点型':POINTS[d.point[i]]+('买' if d.side[i]>0 else '卖'),
            '原快验北京时间':clock(d.at[j]),'观察北京时间':clock(d.at[i]),'当前版可见':clock(d.seen[i]),
            '分支':'延伸' if d.selected[i] else '分型','延后根数':delay,
            '版本关系':'同刻' if j==i else '同版' if equal else '换版',
            '旧版':int(d.version[j]),'现版':int(d.version[i]),'极值柱开盘':clock(d.extreme[i]),
            '结构价':d.price[i],'提示收盘价':d.close[i],'次开参考价':d.entry[i],
            '余量ATR':round(d.margin[i],6),'有符号分数':round(d.score[i],8),
            '48根结果':d.status[i],'处置时间':clock(d.resolved[i]),
            '命中早几根':int((d.resolved[i]-d.at[i])/W) if d.match[i] else None,
            '第六根收盘时间':clock(d.at[i]+6*W),'六根顺向':int(d.move6[i]>0),'六根bp':round(d.move6[i]*1e4,4),
            '固定再等一根bp':round(d.later[1][i]*1e4,4),'12根先触':int(d.boundary[i]),
            '编号':d.id[i],'跟随':int(d.follow[i]),'收盘毫秒UTC':int(d.at[i])}


def report(root,out):
    cfg=json.loads((root/'design.json').read_bytes())
    if cfg['direction'] not in ('chan-price-1.0','chan-price-1.0.1') or cfg['tf']!=5:
        raise ValueError('请核对五分钟数据和参数版本')
    d,s,strict,methods=join(root,cfg)
    output={k:[] for k in ('方向总表','按周区间','同版时点配对','原快验去向','分币分型','同柱与重叠','逐条方向观察','分支')}
    for title,intervals in windows(cfg).items():
        official=mask(s.at,intervals,tail=0,last=cfg['end'])
        mature=mask(d.at,intervals)
        q=methods[Q][mature[methods[Q]]]
        g=methods[G][mature[methods[G]]]
        output['按周区间'].append({'时间段':title,'方向观察数':len(g),'快验数':len(q),
            '顺向差pp':measure([100*(np.mean(d.move6[g]>0)-np.mean(d.move6[q]>0))]),
            '确认差pp':measure([100*(np.mean(d.match[g])-np.mean(d.match[q]))]),
            **bootstrap(d,g,q,intervals)})
        comparison(d,methods,g,q,intervals,title,output,cfg['end'])
        if len(intervals)==1 and not (cfg['mode']=='replicate' and title=='同期末段'):
            output['逐条方向观察'].extend(cases(d,g,title))
        for label,all_ix in methods.items():
            formal=label==S
            src=s if formal else d
            incl=all_ix[mask(src.at[all_ix],intervals,tail=0,last=cfg['end'])]
            ix=all_ix[mask(src.at[all_ix],intervals)]
            saved=np.zeros(len(s.id),dtype=int)
            if not formal:
                for lo,hi in intervals:
                    subset=incl[(d.at[incl]>=lo)&(d.at[incl]<=hi)&(d.resolved[incl]<hi+int(hi==cfg['end']))]
                    saved+=gains(d,s,strict,subset,lo)
            common={'时间段':title,'方法':label}
            summary=score(src,ix,formal)
            row={**common,'起点UTC':stamp(intervals[0][0]),'截至UTC':stamp(intervals[-1][1]),'尾端剔除':len(incl)-len(ix),
                 **summary,'相对快验数量%':pct(len(ix),len(q)),**coverage(s,np.flatnonzero(official),saved)}
            output['方向总表'].append(row)
            if label not in MAIN:
                continue
            for what,cond in [('同币同柱一次',1),('同币六根不重叠',6),('同币十二根不重叠',12)]:
                j=independent(src,ix,cond)
                output['同柱与重叠'].append({**common,'口径':what,**score(src,j,formal)})
            groups=[(m,src.market[ix]==m,s.market==m) for m in ('BTC','ETH')]
            groups.extend([('买',src.side[ix]>0,s.side>0),('卖',src.side[ix]<0,s.side<0)])
            groups.extend([(t,src.point[ix]==key,s.point==key) for key,t in enumerate(POINTS) if key])
            for m in ('BTC','ETH'):
                for a,side in [('买',1),('卖',-1)]:
                    groups.append((m+a,(src.market[ix]==m)&(src.side[ix]==side),(s.market==m)&(s.side==side)))
            for what,keep,subset in groups:
                sell=np.flatnonzero(official&subset)
                output['分币分型'].append({**common,'分组':what,**score(src,ix[keep],formal),**coverage(s,sell,saved)})
            if label in (G,Q):
                for desc,part in [('延伸',src.selected[ix]>0),('分型',src.selected[ix]==0)]:
                    output['分支'].append({**common,'分支':desc,**score(src,ix[part])})
    out.mkdir(parents=True,exist_ok=False)
    for k,v in output.items():
        table(out/(k+'.csv'),v)
    (out/'口径.json').write_text(json.dumps({'底稿':cfg,'分段UTC毫秒':windows(cfg),'周抽样次数':REPEATS,
        '随机种子':20261227,'抽样单位':'双币配对 UTC 自然周，周一起始，跨期分开截尾',
        '观察价格':'提示后下一开盘至第六根收盘，卖取反，未成交模拟，费用与滑点为零',
        '样本':'提示剔除各段末不满48根，覆盖按正式时刻且在该段已有同极值提前提示'},ensure_ascii=False,indent=2),
        encoding='utf-8')
    print(cfg['venue'],cfg['mode'],cfg['direction'],len(output['逐条方向观察']),'条成熟观察')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    if not __debug__:
        raise ValueError('核验禁止关闭断言')
    report(args.root,args.out)
