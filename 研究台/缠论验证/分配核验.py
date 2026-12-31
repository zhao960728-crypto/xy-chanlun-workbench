"""用整数分钟和独立的逐格枚举核对 W3 分配，在原起点直接按 CSV 项重新算分。"""
from __future__ import annotations
import argparse, csv, gzip, json, hashlib, math
from datetime import datetime, timezone
from collections import defaultdict
from pathlib import Path

Q,D,R,C='原快验','D1','R1','收盘越界'
PLANS=Q,D,R,C
T=60_000
LIMIT=240*T
def ms(text):return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()*1000)
def rows(f):
    op=gzip.open if f.name.endswith('.gz') else open
    with op(f,'rt',encoding='utf-8-sig',newline='') as z:yield from csv.DictReader(z)
def sha(f):
    with f.open('rb') as h:return hashlib.file_digest(h,'sha256').hexdigest()
def key(r):
    return r['编号'],r['跟随']
def raw(folder,i,coin):
    a=defaultdict(dict)
    for x in rows(folder/f'{i}-{coin}-发报.csv.gz'):
        if x['方案'] in PLANS and x['发报毫秒']:
            a[key(x)][x['方案']]=x
    for x in rows(folder/f'{i}-{coin}-计价.csv.gz'):
        if x['方案'] in PLANS:
            z=a[key(x)][x['方案']]
            assert z['发报毫秒']==x['发报毫秒']
            z.update(x)
    return a
def match(a):
    if a['处置']=='原极值确认':
        return a['极值毫秒'],a['极值价'],a['处置毫秒']
def ledger(folder):
    result=[]
    for phase in range(1,5):
        for coin in ('BTC','ETH'):
            for book in raw(folder,phase,coin).values():
                q=book[Q]
                time=int(q['原毫秒'])
                if time<ms('2021-01-01') or time+2*LIMIT>=ms('2026-10-01'):continue
                effects=[]
                if q['首报分支']=='延伸快验':
                    for m in PLANS:
                        r=book.get(m)
                        if not r or int(r['发报毫秒'])>time+LIMIT:
                            effects.append((0,0,int(bool(match(q))),0,240))
                            continue
                        score=int(float(r['方向bp'])>0)+int(r['迟两分同止'])+int(r['迟两分等长'])
                        lost=bool(match(q)) and match(q)!=match(r)
                        effects.append((score,int(bool(match(r))),int(lost),1,(int(r['发报毫秒'])-time)//T))
                result.append((time,q['点型'],q['原行情'],effects))
    return result
def verify_training(folder,candidate):
    actual=ledger(folder)
    data=defaultdict(list)
    for r in rows(candidate/'分配表.csv'):data[r['季度'],r['分法']].append(r)
    total=0
    for run in rows(candidate/'训练季度.csv'):
        cut,mode=run['季度'],run['分法']
        start=ms(str(int(cut[:4])-2)+cut[4:])
        groups=defaultdict(lambda:[[0]*5 for _ in PLANS])
        n=0
        for at,p,s,action in actual:
            if not start<=at<ms(cut)-2*LIMIT:continue
            n+=1
            if not action:continue
            group=groups[p,s if mode=='W3' else '全部']
            for g,item in zip(group,action,strict=True):
                for j,value in enumerate(item):g[j]+=value
        assert n==int(run['总数']) and ms(run['最晚用数'])<ms(cut)
        global_score=[sum(g[i][0] for g in groups.values()) for i in range(4)]
        total_e=sum(g[0][3] for g in groups.values())
        assert total_e==int(run['延伸'])
        frontier={0:0.}
        total_used=0
        selected=0.
        for row in data[cut,mode]:
            g=groups[row['点型'],row['行情']]
            size=g[0][3]
            assert size==int(row['延伸数'])
            scores={}; fits={}
            for i,method in enumerate(PLANS):
                a,hit,lost,sent,wait=g[i]
                if lost or (not sent and i) or hit*size<sent*g[0][1]:continue
                gains=a-g[0][0]+200*(global_score[i]-global_score[0])/total_e
                scores[method]=(size*gains/(size+200),math.ceil(wait*100/n))
                fits[method]=(sent,g[0][1],hit,lost,wait)
            if size<100:
                only=R if R in scores else Q
                scores={only:scores[only]}
            m=row['选择']
            assert m in scores and fits[m]==tuple(int(row[z]) for z in ('训练发报','训练原命中','训练选用命中','丢失','训练等待总分'))
            score,cost=scores[m]
            assert abs(float(row['收缩分差'])-score)<.00000051
            total_used+=cost;selected+=score
            # 用逐个消耗值枚举所有可行组合，避免依赖主程序的矩阵状态。
            nxt={}
            for w,gain in frontier.items():
                for change,additional in scores.values():
                    if w+additional>500:continue
                    key=w+additional
                    nxt[key]=max(nxt.get(key,-1e20),gain+change)
            frontier=nxt
            total+=1
        assert abs(selected-max(frontier.values()))<1e-7 and total_used<=500
        assert total_used==round(float(run['预算用量'])*100)
    assert total==512
    return total
def verify_live(folder,candidate):
    mapping={(r['分法'],r['季度'][:10],r['点型'],r['行情']):r['选择'] for r in rows(candidate/'分配表.csv')}
    base={**raw(folder,0,'BTC'),**raw(folder,0,'ETH')}
    report=[('2023起','2023-01-01','2026-09-01'),('近期','2026-09-01','2026-12-26'),('长期','2021-01-01','2026-09-01')]
    periods=[(name,ms(lo),ms(hi)) for name,lo,hi in report]
    data=defaultdict(lambda:[0]*5)
    seen=set()
    for r in rows(candidate/'实际分配.csv.gz'):
        k=key(r);method=r['分法']
        assert (k,method) not in seen
        seen.add((k,method))
        current=base[k];q=current[Q]
        date=datetime.fromtimestamp(int(q['原毫秒'])/1000,timezone.utc)
        ym=f'{date.year:04d}-{((date.month-1)//3)*3+1:02d}-01'
        p,s=q['点型'],q['原行情'] if method=='W3' else '全部'
        choice=Q if q['首报分支']=='分型快验' else mapping.get((method,ym,p,s),R)
        assert choice==r['当时选择']
        event=current.get(choice)
        assert (event['发报毫秒'] if event else '')==r['发报毫秒']
        if not event:continue
        time=int(event['发报毫秒'])
        for name,lo,hi in periods:
            if lo<=time<=hi-LIMIT:
                n=data[method,name]
                n[0]+=1;n[1]+=int(float(event['方向bp'])>0);n[2]+=int(bool(match(event)))
                n[3]+=(time-int(q['原毫秒']))//T
            if match(event) and lo<=time<int(event['处置毫秒'])<hi:data[method,name][4]+=1
    assert len(seen)==2*len(base)
    for r in rows(candidate/'主表.csv'):
        k=r['方案'],r['分期']
        if k not in data:continue
        n,a,b,c,d=data.pop(k)
        assert (n,a,b,d)==tuple(int(r[x]) for x in ('满期','顺向','命中','提前覆盖'))
        assert abs(c/n-float(r['平均等待分']))<1e-6
    assert not data
    return len(seen)
def audit(job,candidate,repeat,out):
    filehash={}
    for f in sorted(candidate.rglob('*')):
        if not f.is_file():continue
        rel=f.relative_to(candidate)
        assert sha(f)==sha(repeat/rel)
        filehash[rel.as_posix()]=sha(f)
    assert len(filehash)==21
    vals={}
    for venue in ('OKX','Binance'):
        folder=job/('w1'+venue[0])
        vals[venue]=dict(最优分配格=verify_training(folder,candidate/venue),延时选择=verify_live(folder,candidate/venue))
        print(venue,vals[venue],flush=True)
    with out.open('x',encoding='utf-8') as z:
        json.dump(dict(核对=vals,独立程序=sha(Path(__file__)),双跑一致=filehash),z,ensure_ascii=False,indent=2)
if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for k in ('job','candidate','repeat','out'):cli.add_argument(k,type=Path)
    audit(**vars(cli.parse_args()))
