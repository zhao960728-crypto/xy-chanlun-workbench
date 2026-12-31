"""五种发报时间的同口径比较。每条都来自已发布的第一条记录，保留未能确认或换版的首报。"""
from __future__ import annotations
import argparse,json
from collections import Counter,defaultdict
from pathlib import Path
from 分型样本 import (
    M,LAG,OLD,NEW,DEC,COMMON,TRANSFER,FORMAL,POINTS,BOTH,COINS,
    cue,frame,ratio,spans,read_csv,table,digest,dump)
from 分层对照 import Q,D,R,F,Seen,CELLS,keys,get_book,summarize,rows,check,count,fmt,rate

C='收盘越界'
FIVE=(Q,D,R,C,F)
NAME={'quick':Q,'tier':D,'minute':R,'edge':C,'turn':F}
VENUES=('OKX','Binance')


def read_board(job,prior,venue,inputs):
    tag=venue[0]
    src=job/'x1/phase/OKX/0' if tag=='O' else job/'stream/Binance'
    bars=src if tag=='O' else prior/'long-Binance'
    strict={}
    for coin in COINS:
        data=frame(bars/(coin+'_bars.csv'))
        for row in read_csv(src/(coin+'_formal.csv')):
            a=cue(coin,data,row,FORMAL)
            assert a.key_at not in strict
            strict[a.key_at]=a
    book=get_book(job/('g2'+tag+'-final')/'逐次.csv.gz',strict)
    book[C]={}
    late={}
    found=Counter()
    for coin in COINS:
        root=job/('wing1'+tag)
        f=root/(coin+'.json')
        report=json.loads((root/'分钟盘面验收.json').read_bytes())
        assert report['交易所']==venue and report['输出'][coin]==digest(f)
        inputs[venue+'/盘面/'+f.name]=digest(f)
        obj=json.loads(f.read_bytes())
        for k in ('minute','edge'):
            clock=obj[k]
            delay={a['key']:a for a in clock['delayed']}
            paths={a['key']:a for a in clock['paths']}
            resolve={a['key']:a for a in clock['outcomes']}
            for r in (obj['origin'] if k=='minute' else [])+clock['notices']:
                key=r['id'],r['follow']
                i,t=r['key'],r['at']
                plan=NAME[r['plan']]
                q=book[Q][key]
                ident=key+(r['extreme'],r['price'])
                ver=ident+(r['version'],)
                sign=1 if q.point.endswith('买') else -1
                if plan==C:
                    assert key not in book[C] and r['side']==sign and r['earlyAt']==q.at
                    assert r['name']==q.point and r['earlyRegime']==q.state
                    o=resolve.get(i);a=paths.get(i)
                    hit=lead=entry=finish=bp=None
                    if o and o['status']=='原极值确认':
                        hit=ident+(o['at'],)
                        lead=(hit[-1]-t)//M
                        assert hit in strict and strict[hit].point==q.point and 0<lead<=240 and hit[-1]==t+lead*M
                    if a:
                        entry,finish=a['entry'],a['finish']
                        assert a['at']==t+30*M
                        bp=sign*10000*(finish-entry)/entry
                        assert abs(bp-a['move']*10000)<1e-8
                    book[C][key]=Seen(key,ver,t,q.at,q.point,q.state,bp,entry,finish,hit,lead)
                v=book[plan][key]
                assert v.at==t and v.version==ver
                found[plan]+=1
                if i in delay:
                    d=delay.pop(i)
                    assert d['at']==t+32*M and d['same']==v.finish and (plan,key) not in late
                    late[plan,key]=(sign*(d['same']-d['entry'])>0,sign*(d['finish']-d['entry'])>0)
            assert not delay
    assert all(found[p]==len(book[p]) for p in FIVE)
    return {p:book[p] for p in FIVE},strict,late


def compare(job,prior,venue,inputs):
    # 原四方案还要和最初五分钟、分钟账本的现有汇总逐项对齐。
    orig={(a['分期'],a['方案'],a['点型'],a['行情']):a for a in rows(job,prior,venue,inputs)}
    book,strict,late=read_board(job,prior,venue,inputs)
    u=job/('u1'+venue[0])
    for f in ('方案.csv','分组.csv','配对.csv'):
        inputs[venue+'/右翼/'+f]=digest(u/f)
    totals={r['分期']:r for r in read_csv(u/'方案.csv') if r['方案']==C}
    groups={(r['分期'],r['维度'],r['分组']):r for r in read_csv(u/'分组.csv') if r['方案']==C}
    for period,ranges in spans().items():
        counts=defaultdict(Counter)
        for p,seq in book.items():
            for v in seq.values():
                if any(lo<=v.at<=hi-LAG for lo,hi in ranges):
                    fixed,roll=late[p,v.id]
                    for kind,state in keys(v.point,v.state):
                        c=counts[p,kind,state]
                        c['n']+=1;c['fixed']+=fixed;c['roll']+=roll
        for r in summarize(book,strict,period,ranges):
            p,kind,state=r['方案'],r['点型'],r['行情']
            c=counts[p,kind,state]
            n=c['n']
            assert n==r['满期']
            out=dict(平台=venue,**r,晚两分同截止顺向=c['fixed'],晚两分等长顺向=c['roll'],
                     晚两分同截止率=ratio(c['fixed'],n),晚两分等长率=ratio(c['roll'],n))
            if p!=C:
                previous=orig.pop((period,p,kind,state))
                assert all(out[k]==old or old is None and k.startswith('晚两分') for k,old in previous.items()),(out,previous)
            else:
                if kind==state==BOTH:
                    ref=totals[period]
                    check(out,ref,{k:k for k in ('正式点','提前覆盖','新增','丢失','全体平均早分钟','平均等待分')})
                else:
                    group=('行情',state) if kind==BOTH else ('点型',kind) if state==BOTH else ('行情与点型',state+'·'+kind)
                    ref=groups.get((period,*group))
                if ref:
                    check(out,ref,{k:k for k in ('满期','顺向','均值bp','命中','命中提前中位分')})
                    check(out,ref,dict(晚两分同截止顺向='迟两分同止',晚两分等长顺向='迟两分等长'))
                else:assert not n
            yield out
    assert not orig


def describe(folder,job,data):
    idx={(r['平台'],r['分期'],r['点型'],r['行情'],r['方案']):r for r in data}
    lines=['# 五种提示时点的同口径对照','',
        '用 BTC、ETH 永续的连续分钟线重建五分钟主结构。下表按各方案实际发报计时，买涨、卖跌才算顺向，撤销仍保留。满期数要求区间内还留有 240 分钟。确认率为原极值最终确认数除以满期数。覆盖率以区间内全部正式点为分母，提前分钟把没有提前的正式点计为零。','',
        '原快验包括分型和延伸。D1 按点型和行情分档等待，R1 等分钟反转，收盘越界等已收的一分钟收盘越过五分钟标准柱边界，等到分型只认整根五分钟的分型。后四种对首次已是分型的提示都立即发。晚两分表示从发报后第 3 分钟开盘取价，仍在第 30 分钟收盘或改在第 32 分钟收盘。','',
        '[分格明细](分格明细.csv)含 14 个有重叠的分期。小样本格只说明发生了什么，不据此选择下一次发报规则。下表所有时间为 UTC。长期从 2021 年初至 2026-09-01 前，近期从 2026-09-01 至 12-26 前。','',
        '## 全部提示与延迟取价','',
        '| 市场 | 分期 | 提示 | 顺向 / 满期 | 方向均值 bp | 同截止晚两分 | 等长晚两分 | 确认率 | 提前覆盖 / 正式 | 比快验新增 / 丢失 | 全体早（分） |',
        '|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for v in VENUES:
        for period in (OLD,TRANSFER,COMMON,NEW,DEC):
            for p in FIVE:
                r=idx[v,period,BOTH,BOTH,p]
                lines.append(f"| {v} | {period} | {p} | {count(r)} | {fmt(r['均值bp'],2)} | {rate(r,'晚两分同截止率')} | {rate(r,'晚两分等长率')} | {rate(r,'确认率')} | {r['提前覆盖']}/{r['正式点']} | {r['新增']} / {r['丢失']} | {fmt(r['全体平均早分钟'],2)} |")
    lines+=['','## 收盘越界的周重抽区间','',
        '发报方案各按自己的全部满期分母计。按周整体重抽，两个币在同一周内一起取。区间描述历史波动，没有为尝试过的多种规则做选择校正。','',
        '| 市场 | 分期 | 对照 | 同号同版 | 顺向率差（百分点） | 95% 区间（百分点） |',
        '|---|---|---|---:|---:|---:|']
    for v in VENUES:
        for r in read_csv(job/('u1'+v[0])/'配对.csv'):
            if r['方案']!=C or r['分期'] not in (OLD,NEW,COMMON,DEC,TRANSFER):continue
            lines.append(f"| {v} | {r['分期']} | {r['对照']} | {r['同版']} | {fmt(r['早报差pp'],2)} | {fmt(r['下限pp'],2)} 至 {fmt(r['上限pp'],2)} |")
    lines+=['','## 八种买卖点与三种行情','',
        '价格与确认按原快验前的行情归组。覆盖及提前按正式点发生前的行情归组，期间可能换档。同截止净增仅比较两法确实推迟、版本及原极值相同、且仍在原截止前的提示，分母是可比数。该子集用于解释等待改变了多少入场价格。','']
    for v in VENUES:
        for period in (OLD,NEW):
            lines+=[f'### {v} · {period}','','| 点型 | 行情 | 原快验 | D1 | R1 | 收盘越界 | 等到分型 | 越界同截止净增 / 可比 | 越界确认率 | 越界全体早（分） |',
                '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
            for kind,state in CELLS:
                rows=[idx[v,period,kind,state,p] for p in FIVE]
                c=rows[3]
                gain=f"{c['可比同截止顺向']-c['可比原顺向']:+d}/{c['可比推迟']}" if c['可比推迟'] else '—'
                lines.append(f"| {kind} | {state} | "+' | '.join(count(x) for x in rows)+f" | {gain} | {rate(c,'确认率')} | {fmt(c['全体平均早分钟'],2)} |")
            lines+=['']
    lines+=['均为已见历史的事后研究，未扣费用、滑点和资金费。无成交或收益含义。']
    (folder/'五种提示与行情.md').write_bytes(('\n'.join(lines)+'\n').encode())


def run(prior,job,target):
    inputs={}
    data=[r for v in VENUES for r in compare(job,prior,v,inputs)]
    assert len(data)==len(CELLS)*len(spans())*len(VENUES)*len(FIVE)
    target.mkdir(parents=True,exist_ok=False)
    table(target/'分格明细.csv',data)
    describe(target,job,data)
    dump(target/'对照检查.json',dict(版本='五种提示-1.0',输入=inputs,行=len(data),
        程序={s:digest(Path(__file__).with_name(s+'.py')) for s in ('五种提示','分层对照','分型样本')},
        输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    print('双来源分层通过',len(data))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('prior','job','target'):ap.add_argument(k,type=Path)
    run(**vars(ap.parse_args()))
