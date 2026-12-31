"""按实际发报与正式收盘之间的分钟差，核对多种提前要求下的正式点覆盖。"""
from __future__ import annotations
import argparse,json,math
from collections import defaultdict
from pathlib import Path
from statistics import median
from 分型样本 import (M,LAG,BOTH,TURN,EXT,FORMAL,COINS,read_csv,spans,frame,
                 cue,digest,dump,table,ratio)
from 分层对照 import CELLS,keys
from 错相提前 import records
from 五种提示 import Q,FIVE,VENUES

BENCH=(5,10,15,20,30)
PLANS=(*FIVE,TURN,EXT)


def load(job,venue,inputs):
    src=job/('x1/phase' if venue=='OKX' else 'phase')/venue/'0'
    ledger=job/('w1'+venue[0])
    proof=ledger/'时钟检查.json'
    cfg=json.loads(proof.read_bytes())
    inputs[proof.relative_to(job).as_posix()]=digest(proof)
    formal={};links={p:{} for p in PLANS};waits=[]
    for coin in COINS:
        for suffix in ('_bars.csv','_formal.csv'):
            path=src/(coin+suffix)
            assert digest(path)==cfg['输入']['0/'+path.name]
        for suffix in ('-发报.csv.gz','-计价.csv.gz'):
            path=ledger/('0-'+coin+suffix)
            assert digest(path)==cfg['输出'][path.name]
        five=frame(src/(coin+'_bars.csv'))
        for row in read_csv(src/(coin+'_formal.csv')):
            a=cue(coin,five,row,FORMAL)
            assert a.key_at not in formal
            formal[a.key_at]=a
        active={}
        for r in records(ledger/f'0-{coin}-发报.csv.gz'):
            if not r['发报毫秒']:continue
            k=(r['方案'],r['编号'],int(r['跟随']))
            assert k not in active and k[0] in FIVE
            active[k]=r
        for outcome in records(ledger/f'0-{coin}-计价.csv.gz'):
            p=outcome['方案']
            k=p,outcome['编号'],int(outcome['跟随'])
            r=active.pop(k)
            t=int(r['发报毫秒'])
            assert int(outcome['发报毫秒'])==t and t>=int(r['原毫秒'])
            methods=[p]
            if p==Q:methods.append(r['首报分支'])
            for plan in methods:
                waits.append((plan,t,r['点型'],r['原行情'],(t-int(r['原毫秒']))//M))
            if outcome['处置']!='原极值确认':continue
            end=int(outcome['处置毫秒'])
            key=(*k[1:],int(r['极值毫秒']),float(r['极值价']),end)
            assert 0<end-t<=LAG and (end-t)%M==0
            assert key in formal and formal[key].point==r['点型']
            for plan in methods:
                assert key not in links[plan]
                links[plan][key]=t
        assert not active
    return formal,links,waits


def quantiles(values):
    if not values:return (None,None,None)
    ordered=sorted(values)
    at=lambda d:ordered[math.ceil(d*len(ordered))-1]
    return at(.1),median(ordered),at(.9)


def aggregate(job,venue,reference,inputs):
    formal,links,waits=load(job,venue,inputs)
    for term,ranges in spans().items():
        reached=defaultdict(list);issued=defaultdict(list)
        for a in formal.values():
            opening=next((lo for lo,hi in ranges if lo<=a.at<hi),None)
            if opening is None:continue
            for p in PLANS:
                when=links[p].get(a.key_at)
                lead=(a.at-when)//M if when is not None and when>=opening else 0
                assert 0<=lead<=240
                for g in keys(a.point,a.state):reached[p,*g].append(lead)
        for p,t,pt,reg,wait in waits:
            if any(lo<=t<=hi-LAG for lo,hi in ranges):
                for g in keys(pt,reg):issued[p,*g].append(wait)
        for pt,reg in CELLS:
            for plan in PLANS:
                vals=reached[plan,pt,reg]
                delays=issued[plan,pt,reg]
                n=len(vals);positive=[m for m in vals if m>0]
                q10,q50,q90=quantiles(positive)
                _,w50,w90=quantiles(delays)
                counts=[sum(m>=d for m in vals) for d in BENCH]
                if plan in FIVE:
                    r=reference.pop((venue,term,plan,pt,reg))
                    assert [n,len(positive),len(delays)]==[int(r[f]) for f in ('正式点','提前覆盖','满期')]
                    if n:assert abs(sum(vals)/n-float(r['全体平均早分钟']))<1e-6
                    if delays:assert abs(sum(delays)/len(delays)-float(r['平均等待分']))<1e-6
                row=dict(平台=venue,分期=term,点型=pt,行情=reg,方案=plan,正式点=n,已提前=len(positive),
                    未提前=n-len(positive),已覆盖提前一成分位=q10,已覆盖提前中位=q50,已覆盖提前九成分位=q90,
                    满期=len(delays),满期等待中位=w50,满期等待九成分位=w90,
                    满期等至少30分=sum(m>=30 for m in delays))
                for d,m in zip(BENCH,counts,strict=True):
                    row[f'至少早{d}分']=m
                    row[f'至少早{d}分率']=ratio(m,n)
                yield row


def run(job,target):
    target.mkdir(parents=True,exist_ok=False)
    src=job/'compare5/分格明细.csv'
    inputs={src.relative_to(job).as_posix():digest(src)}
    ref={(r['平台'],r['分期'],r['方案'],r['点型'],r['行情']):r for r in read_csv(src)}
    count=len(ref)
    data=[r for venue in VENUES for r in aggregate(job,venue,ref,inputs)]
    assert not ref and len(data)==len(PLANS)*len(CELLS)*len(spans())*2
    table(target/'提前时长.csv',data)
    table(target/'总体.csv',[r for r in data if r['行情']==r['点型']==BOTH])
    dump(target/'时长核对.json',dict(版本='L1',档位=BENCH,总行=len(data),五方案原表核对=count,输入=inputs,
        程序=digest(Path(__file__)),输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    print('LEADS_PASS',len(data),count,flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('job','target'):parser.add_argument(arg,type=Path)
    run(**vars(parser.parse_args()))
