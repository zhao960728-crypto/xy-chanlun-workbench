"""按快验原行情、正式当刻行情分开做分格账。只读已冻结逐次时钟，不改变发报。"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
import argparse,csv,gzip,math
from pathlib import Path
from statistics import median
from 分型样本 import (LAG,M,COINS,OLD,NEW,COMMON,TRANSFER,BOTH,POINTS,TURN,EXT,FORMAL,QUICK,
                  STATES,spans,read_csv,frame,cue,ratio,avg,digest,dump,table)

Q,D,R,F='原快验','D1','R1','等到分型'
PLANS=(Q,D,R,F)
CELLS=tuple((p,s) for p in (BOTH,*POINTS) for s in (BOTH,'上行','震荡','下行'))


def keys(p,s):
    return ((BOTH,BOTH),(p,BOTH),(BOTH,s),(p,s))


def midpoint(x):
    return median(x) if x else None


def p90(x):
    return sorted(x)[math.ceil(.9*len(x))-1] if x else None


@dataclass(frozen=True,slots=True)
class Seen:
    id:tuple
    version:tuple
    at:int
    start:int
    point:str
    state:str
    bp:float|None
    entry:float|None
    finish:float|None
    link:tuple|None
    lead:int|None


def get_book(raw,strict):
    index={s:{} for s in PLANS}
    with gzip.open(raw,'rt',encoding='utf-8-sig',newline='') as g:
        for r in csv.DictReader(g):
            plan=r['方案']
            if plan not in PLANS or not r['发报毫秒']:continue
            key=r['编号'],int(r['跟随'])
            ident=key+(int(r['极值毫秒']),float(r['极值价']))
            at=int(r['发报毫秒'])
            t0=int(r['原毫秒'])
            assert key not in index[plan] and at>=t0 and (at-t0)//M==int(r['等待分钟'])
            assert r['点型'] in POINTS and (at==t0 or r['原分支']==EXT)
            official=lead=None
            if r['处置']=='原极值确认':
                official=ident+(int(r['处置毫秒']),)
                lead=int(r['提前分钟'])
                assert official in strict and 0<lead<=240 and at+M*lead==official[-1]
                assert strict[official].point==r['点型']
            bp,entry,finish=(float(r[k]) if r[k] else None for k in ('方向bp','次开','终点'))
            if bp is not None:
                side=1 if r['点型'].endswith('买') else -1
                assert abs(10000*side*(finish-entry)/entry-bp)<1e-8
            index[plan][key]=Seen(key,ident+(int(r['版本']),),at,t0,r['点型'],r['原行情'],
                                  bp,entry,finish,official,lead)
    return index


def summarize(book,strict,period,ranges):
    due={};used={};official=defaultdict(list)
    for a in strict.values():
        if any(lo<=a.at<hi for lo,hi in ranges):
            for k in keys(a.point,a.state):official[k].append(a)
    for plan,seq in book.items():
        cells=defaultdict(list);hits={}
        for v in seq.values():
            if any(lo<=v.at<=hi-LAG for lo,hi in ranges):
                assert v.bp is not None
                for k in keys(v.point,v.state):cells[k].append(v)
            if v.link and any(lo<=v.at<v.link[-1]<hi for lo,hi in ranges):
                assert v.link not in hits
                hits[v.link]=v
        due[plan]=cells;used[plan]=hits
    for group in CELLS:
        kind,state=group
        all_f=official[group];n=len(all_f)
        base={v.id:v for v in due[Q][group]}
        old={a.key_at for a in all_f if a.key_at in used[Q]}
        delays=[a.delay for a in all_f]
        for plan in book:
            seq=due[plan][group]
            pairs=[(base[v.id],v) for v in seq if v.id in base and base[v.id].version==v.version]
            wait=[(x,y) for x,y in pairs if x.at<y.at<x.at+30*M]
            leads=[v.lead for v in seq if v.link]
            kept={a.key_at for a in all_f if a.key_at in used[plan]}
            credit=[used[plan][k].lead for k in kept]
            won=sum(v.bp>0 for v in seq)
            yield dict(分期=period,方案=plan,点型=kind,行情=state,满期=len(seq),顺向=won,顺向率=ratio(won,len(seq)),
                均值bp=avg([v.bp for v in seq]),命中=len(leads),确认率=ratio(len(leads),len(seq)),
                命中提前中位分=midpoint(leads),平均等待分=avg([(v.at-v.start)//M for v in seq]),
                正式点=n,正式滞后中位根=midpoint(delays),正式滞后九成分位根=p90(delays),
                提前覆盖=len(kept),覆盖率=ratio(len(kept),n),全体平均早分钟=round(sum(credit)/n,6) if n else None,
                新增=len(kept-old),丢失=len(old-kept),同组同版=len(pairs),可比推迟=len(wait),
                可比原顺向=sum(x.bp>0 for x,y in wait),
                可比各自顺向=sum(y.bp>0 for x,y in wait),
                可比同截止顺向=sum((1 if x.point.endswith('买') else -1)*(x.finish-y.entry)>0 for x,y in wait))


def dim(p,s):
    return ('原行情',s) if p==BOTH else ('点型',p) if s==BOTH else ('原行情和点型',p+'·'+s)


def check(actual,expected,mapping):
    for k,k2 in mapping.items():
        a=actual[k];b=expected[k2]
        assert (a is None and b in ('',None)) or (a is not None and b not in ('',None) and abs(a-float(b))<1e-6),(k,k2,a,b,actual)


def rows(job,prior,venue,inputs):
    tag='O' if venue=='OKX' else 'B'
    src=job/'x1/phase/OKX/0' if tag=='O' else job/'stream/Binance'
    bars=src if tag=='O' else prior/'long-Binance'
    strict={}
    for coin in COINS:
        path=bars/(coin+'_bars.csv')
        formal=src/(coin+'_formal.csv')
        inputs[venue+'/'+path.name]=digest(path)
        inputs[venue+'/'+formal.name]=digest(formal)
        data=frame(path)
        for r in read_csv(formal):
            a=cue(coin,data,r,FORMAL)
            assert a.key_at not in strict
            strict[a.key_at]=a
    path=job/('g2'+tag+'-final')/'逐次.csv.gz'
    book=get_book(path,strict)
    f=job/('v1'+tag+'-a')
    for t in (path,f/'主表.csv',f/'分组.csv',f/'配对.csv'):
        inputs[venue+'/'+t.name]=digest(t)
    lookup={(v['分期'],v['方案']):v for v in read_csv(f/'主表.csv')}
    pair={(v['分期'],v['方案']):v for v in read_csv(f/'配对.csv')}
    slices={(v['分期'],v['方案'],v['维度'],v['分组']):v for v in read_csv(f/'分组.csv')}
    checked={v[0] for v in slices}
    for period,ranges in spans().items():
        for r in summarize(book,strict,period,ranges):
            key=period,r['方案'];g=r['点型'],r['行情']
            other=None
            if g==(BOTH,BOTH):
                other=lookup[key]
                check(r,other,{x:x for x in ('满期','顺向','命中','命中提前中位分','正式点','提前覆盖','覆盖率',
                    '全体平均早分钟','平均等待分','新增','丢失','均值bp')})
                if r['方案']!=Q and period in checked:
                    check(r,pair[key],dict(同组同版='同版',可比推迟='可比推迟',可比原顺向='条件原顺向',
                                           可比各自顺向='各自顺向',可比同截止顺向='同截止顺向'))
                late=(int(other['晚两分同截止顺向']),int(other['晚两分等长顺向']))
            elif period in checked:
                other=slices.get(key+dim(*g))
                if not other:
                    assert not r['满期']
                    late=(0,0)
                else:
                    check(r,other,dict(满期='满期',顺向='顺向',命中='结构确认',平均等待分='平均等待分'))
                    late=int(other['晚两分同截止']),int(other['晚两分等长'])
            else:
                late=(None,None)
            yield dict(平台=venue,**r,晚两分同截止顺向=late[0],晚两分等长顺向=late[1],
                       晚两分同截止率=ratio(late[0],r['满期']) if late[0] is not None else None,
                       晚两分等长率=ratio(late[1],r['满期']) if late[1] is not None else None)

def count(r):
    if not r or not int(r['满期']):return '—'
    return f"{r['顺向']}/{r['满期']} · {float(r['顺向率']):.1f}%"


def fmt(v,n=1):
    return '—' if v in (None,'') else f'{float(v):.{n}f}'


def rate(r,k):
    return '—' if r[k] in (None,'') else fmt(r[k],2)+'%'


def describe(job,result,venues,folder):
    data={(r['平台'],r['分期'],r['点型'],r['行情'],r['方案']):r for r in result}
    native={(r['平台'],r['分期'],r['分组'],r['行情'],r['阶段']):r for r in read_csv(job/'detail-c/主表.csv')}
    lines=['# 各类买卖点在三种行情里的表现','',
        '按买涨、卖跌的方向看发报后的 30 分钟。每行都保留对应的顺向笔数和满期数。只有一两例的格子也照列，不能用它估计下一次的方向。详细的确认、覆盖与同截止配对见[分格明细](分格明细.csv)。','',
        '五分钟表和分钟表各用自己的原快验作基线。OKX 早年公开五分钟与一分钟聚合有差异。两所、各阶段及同一行情的不同发报方案分别统计，不可直接相加。长期为 UTC 2021-01-01 至 2026-09-01 前，近期为 2026-09-01 至 2026-12-26 前。','',
        '## 先看正式确认用了多久','',
        '正式滞后按极值柱收盘到实际正式确认的五分钟根数计算。九成分位取从小到大排到 90% 的第一条。预判提前只统计命中时的中位分钟。全体平均提前以所有正式点为分母，未提前计零。以下用连续分钟重建的主结构。','',
        '| 市场 | 时期 | 正式点 | 滞后中位 / 九成分位（根） | 快验命中早 / 全体早（分） | R1 命中早 / 全体早（分） | 纯等命中早 / 全体早（分） |',
        '|---|---|---:|---:|---:|---:|---:|']
    def lead(x):
        return fmt(x['命中提前中位分'])+' / '+fmt(x['全体平均早分钟'],2)
    for v in venues:
        for period in (OLD,TRANSFER,COMMON,NEW):
            q,r,f=(data[v,period,BOTH,BOTH,t] for t in (Q,R,F))
            lines.append(f"| {v} | {period} | {q['正式点']} | {fmt(q['正式滞后中位根'])} / {q['正式滞后九成分位根']} | {lead(q)} | {lead(r)} | {lead(f)} |")
    lines+=['','## 首次快验走了哪条分支','',
        '按原生五分钟统计。分型为首次快验即符合分型分支。延伸为首次快验走反向延伸。正式在其真实确认收盘另计。前两列相加得到快验。分型覆盖按其提前的同极值正式点除以该类全部正式点，包含段末已经确认的个案。','']
    for v in venues:
        lines+=[f'### {v} 原生五分钟','',
            '| 时期 | 点型 | 分型顺向 | 延伸顺向 | 快验顺向 | 正式顺向 | 分型确认率 | 分型覆盖率 |',
            '|---|---|---:|---:|---:|---:|---:|---:|']
        for t in (OLD,NEW):
            for p in (BOTH,*POINTS):
                f,e,q,o=(native[v,t,p,BOTH,s] for s in (TURN,EXT,QUICK,FORMAL))
                for k in ('顺向','满期','命中','已提前'):
                    assert int(f[k])+int(e[k])==int(q[k])
                lines.append(f"| {t} | {p} | {count(f)} | {count(e)} | {count(q)} | {count(o)} | {rate(f,'确认率')} | {rate(f,'覆盖率')} |")
        lines+=['']
    lines+=['## 按快验当时的行情看等待','',
        '按每个市场自己的连续分钟重建，按原快验前 72 个五分钟价差的行情分组。Q 为立即快验，D1 是按点类和走势分配等待，R1 是等待分钟反转或更早出现的五分钟分型。纯等只等五分钟分型。原生分型对各方案都立即报。每项从实际发报后的下一分钟开盘计满 30 分钟。延迟测量另把起始价格往后挪 2 分钟，并把终点挪到第 32 分钟。','',
        '平均等待为 R1 每条已满期首报相对 Q 平均多等的分钟数。同截止为两法同一极值和版本、确实推迟且还没有走满 30 分钟的配对中，仍用 Q 的原截止时 R1 比 Q 多顺向几次，斜线后是该子集总数。只用于解释。方案的确认率与正式点覆盖不能从同截止子集推断。','']
    for v in venues:
        for period in (OLD,NEW):
            lines+=[f'### {v} · {period}','',
                '| 点型 | 行情 | Q | D1 | R1 | 纯等 | 晚两分等长 Q → R1 | 平均等（分） | 同截止多顺向 / 可比 |',
                '|---|---|---:|---:|---:|---:|---:|---:|---:|']
            for p,s in CELLS:
                q,d,r,f=(data[v,period,p,s,t] for t in PLANS)
                same=(f"{r['可比同截止顺向']-r['可比原顺向']:+d}/{r['可比推迟']}" if r['可比推迟'] else '—')
                lines.append(f"| {p} | {s} | {count(q)} | {count(d)} | {count(r)} | {count(f)} | {rate(q,'晚两分等长率')} → {rate(r,'晚两分等长率')} | {fmt(r['平均等待分'])} | {same} |")
            lines+=['']
    lines+=['## 哪些地方少发、丢失或补回','',
        '预判按原快验行情归组，正式覆盖按正式确认当根之前的行情归组。一个点可能跨行情。只看买卖类型或总体时可比较绝对数。各行按同一时期的实际发报筛选，价格与确认均留满 240 分钟，撤销保留。丢失和新增逐个核对正式点的编号、跟随层、极值时价和确认时刻。','',
        '| 平台 | 时期 | 点型 | Q 确认 | R1 确认 | Q 覆盖 | R1 覆盖 | R1 新增 / 丢失 | 全体平均早 Q → R1（分） |',
        '|---|---|---|---:|---:|---:|---:|---:|---:|']
    for v in venues:
        for t in (OLD,NEW):
            for p in (BOTH,*POINTS):
                q,r=(data[v,t,p,BOTH,k] for k in (Q,R))
                lines.append(f"| {v} | {t} | {p} | {rate(q,'确认率')} | {rate(r,'确认率')} | {q['提前覆盖']}/{q['正式点']} | {r['提前覆盖']}/{r['正式点']} | {r['新增']} / {r['丢失']} | {fmt(q['全体平均早分钟'],2)} → {fmt(r['全体平均早分钟'],2)} |")
    lines+=['','分格明细中空值表示无样本或未单列这项敏感性检查。明细中的分期会重叠。迁移合并分别按 2024 全年和 2025 年初至 8 月 18 日前截尾，前期为 2025-12-01 至 2026-09-01 前。所有分析均为已见历史，只观察价格，不计成本和实际成交。']
    (folder/'分型与等待分层.md').write_bytes(('\n'.join(lines)+'\n').encode('utf8'))


def build(prior,job,target,venues):
    target.mkdir(parents=True,exist_ok=False)
    inputs={'原生主表':digest(job/'detail-c/主表.csv')}
    result=[x for v in venues for x in rows(job,prior,v,inputs)]
    assert len(result)==len(venues)*len(spans())*len(PLANS)*len(CELLS)
    table(target/'分格明细.csv',result)
    describe(job,result,venues,target)
    dump(target/'分层检查.json',dict(版本='分层对照-1.0',程序=digest(Path(__file__)),输入=inputs,行=len(result),
        输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    for r in result:
        if r['点型']==r['行情']==BOTH and r['分期'] in (OLD,NEW) and r['方案'] in (Q,R):
            print(*[r[k] for k in ('平台','分期','方案','顺向率','确认率','覆盖率','正式滞后中位根','正式滞后九成分位根','可比推迟','可比原顺向','可比同截止顺向')])
    print('分层通过',len(result))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('prior','job','target'):ap.add_argument(k,type=Path)
    ap.add_argument('--venues',choices=['OKX','Binance'],nargs='+',default=['OKX','Binance'])
    build(**vars(ap.parse_args()))
