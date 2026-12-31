"""W4。越界前是否值得在预定的五分钟主收盘先提示。"""
from __future__ import annotations
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import json, argparse
import numpy as np
from 分型样本 import (M,W,END,BOTH,TURN,EXT,LAG,OLD,NEW,COMMON,TRANSFER,COINS,FORMAL,
                 cue,frame,read_csv,spans,stamp,ms,week,ratio,digest,dump,table)
from 分型协同 import current
from 分型接续 import write_gzip
from 分钟估计 import files,load_ticks
from 继续等待 import State,price,outcomes
from 分层对照 import Seen,keys,summarize,check
from 错相时钟 import verify_bars
from 错相提前 import records
from 五种提示 import VENUES,Q,C

CAPS={n:f'上限{n}分' for n in range(5,31,5)}
MAIN=CAPS[15]
MOVE='延续或15分'
ALL=(Q,C,*CAPS.values(),MOVE)
REPORT=(OLD,NEW,TRANSFER,COMMON)


def arrivals(source,coin,phase,folder,five,through):
    # W1 的两个首报时钟已经从逐根行情冻结。用主时刻和编号取出对应的当时状态，
    # 盘中越界只在实际发出分钟进入合并队列。这里不读取任何方向或结果字段。
    slots=defaultdict(list)
    for item in records(source/f'{phase}-{coin}-发报.csv.gz'):
        p=item['方案']
        if p not in (Q,C) or not item['发报毫秒']:continue
        t=int(item['发报毫秒'])
        if t>through:continue
        k=item['编号'],int(item['跟随'])
        base=int(item['主收盘毫秒'])
        assert base<=t<base+W
        slots[k,base].append(item)
    result=[];paths={}
    last=0
    for i,r in enumerate(read_csv(folder/(coin+'.csv'))):
        at=int(r['at'])
        if at>through:break
        assert i==int(r['seq']) and at>=last
        last=at
        k=r['id'],int(r['follow'])
        for item in slots.pop((k,at),()):
            c=cue(coin,five,r,item['首报分支'])
            t=int(item['发报毫秒'])
            assert c.version==int(item['版本']) and c.price==float(item['极值价']) and c.extreme==int(item['极值毫秒'])
            assert c.point==item['点型']
            p=item['方案']
            if p==Q:
                assert at==t==int(item['原毫秒']) and c.state==item['原行情'] and r['firstQuick']=='1'
                assert c.branch==(EXT if r['selected']=='1' else TURN)
            result.append((t,0 if p==Q else 1,k,p,c,item['动作']))
        if r['firstQuick']=='1':
            if r['selected']=='1':
                paths[k]=(current(r),at,at,Decimal(r['close']),Decimal(r['atr']))
            continue
        if k not in paths: continue
        token,started,prev,close,atr=paths.pop(k)
        if current(r)!=token or prev+W!=at or r['eligible']!='1':continue
        lag=(at-started)//M
        assert lag in CAPS
        c=cue(coin,five,r,EXT)
        result.append((at,2,k,CAPS[lag],c,'到达上限'))
        if lag==15 or (lag<15 and c.side*(Decimal(r['close'])-close)>=atr):
            result.append((at,3,k,MOVE,c,'到达上限' if lag==15 else '延续一倍'))
        if lag<30:paths[k]=(token,started,at,close,atr)
    assert not slots
    return result


def emit(stream,through):
    # 五分钟收盘先处理 Q 和越界独立首报，定时信号只能抢在未来越界之前。
    log={p:{} for p in ALL}
    for t,rank,k,p,c,why in sorted(stream,key=lambda z:z[:3]):
        if t>through:break
        begin=t if p==Q else log[Q][k].when
        event=State((t-begin)//M,c,t,why,None)
        if p==C:
            assert k not in log[C]
            for plan in ALL[1:]:
                log[plan].setdefault(k,event)
        else:
            if p==Q:assert k not in log[Q]
            log[p].setdefault(k,event)
    for plan in ALL[2:]:
        assert log[C].keys()<=log[plan].keys()<=log[Q].keys()
        assert all(log[plan][k].when<=e.when for k,e in log[C].items())
    return log


def process(venue,phase,coin,job,folder,five,raw,strict,book,late,cuts,out):
    source=job/('w1'+venue[0])
    stop=int(raw[-1,0])+M
    stream=arrivals(source,coin,phase,folder,five,stop)
    log=emit(stream,stop)
    # 选一条确实由 15 分钟上限触发的记录，只送到该分钟或前一分钟。
    end=next(e.when for e in log[MAIN].values() if e.action=='到达上限' and e.when>ms('2024-01-01'))
    short=arrivals(source,coin,phase,folder,five[:(end-int(raw[0,0]))//W],end)
    for until in (end-M,end):
        before=emit(short,until)
        for plan in ALL:
            assert before[plan]=={k:e for k,e in log[plan].items() if e.when<=until}
        cuts.append(dict(平台=venue,偏移分钟=phase,币=coin,截止=stamp(until),已报=sum(map(len,before.values()))))
    del stream,short
    audit=[]
    for key,q in log[Q].items():
        items=dict(编号=key[0],跟随=key[1],原毫秒=q.when,原分支=q.origin.branch,点型=q.origin.point,原行情=q.origin.state)
        for plan in ALL[1:]:
            e=log[plan].get(key)
            items[plan]=e.when if e else None
            if plan in (MAIN,MOVE):items[plan+'动作']=e.action if e else '未发'
            if q.origin.branch==TURN:
                assert e.when==q.when
        audit.append(items)
    write_gzip(out/f'{phase}-{coin}-时钟.csv.gz',audit)
    # 到这里决策已锁定，才联接处置和价格。
    for r in read_csv(folder/(coin+'_formal.csv')):
        v=cue(coin,five,r,FORMAL)
        assert v.key_at not in strict
        strict[v.key_at]=v
    answer=outcomes(folder,coin,stop)
    checks={(r['方案'],(r['编号'],int(r['跟随']))):r for r in records(source/f'{phase}-{coin}-计价.csv.gz')
            if r['方案'] in (Q,C)}
    for p,signals in log.items():
        for k,event in signals.items():
            q=log[Q][k]
            x=price(event,raw,answer,q.when)
            v=x.mark
            assert v.cue.point==q.origin.point and v.at>=q.when
            if v.hit:assert v.link in strict and 0<v.lead<=240
            assert k not in book[p]
            b=book[p][k]=Seen(k,v.cue.identity+(v.cue.version,),v.at,q.when,v.cue.point,q.origin.state,
                v.bp,v.entry,v.finish,v.link if v.hit else None,v.lead if v.hit else None)
            if b.at+32*M<=stop:late[p,k]=int(x.fixed),int(x.rolling)
            if p in (Q,C):
                r=checks.pop((p,k))
                assert int(r['发报毫秒'])==v.at and r['处置']==v.outcome
                assert (int(r['处置毫秒']) if r['处置毫秒'] else None)==v.resolution
                assert (float(r['方向bp']) if r['方向bp'] else None)==b.bp
                assert (float(r['次开']) if r['次开'] else None)==b.entry
                assert (float(r['终点']) if r['终点'] else None)==b.finish
                if (p,k) in late:assert late[p,k]==(int(r['迟两分同止']),int(r['迟两分等长']))
    assert not checks
    return len(log[Q])+len(log[C])


def by_period(venue,phase,strict,book,late,weekly,other):
    for period,ranges in spans().items():
        sums=defaultdict(lambda:[0]*3);due={};kept={}
        for p,items in book.items():
            due[p]={};kept[p]=set()
            for k,v in items.items():
                if v.link and any(a<=v.at<v.link[-1]<b for a,b in ranges):kept[p].add(v.link)
                if not any(a<=v.at<=b-LAG for a,b in ranges):continue
                due[p][k]=v
                u,z=late[p,k]
                for g in keys(v.point,v.state):
                    state=sums[(p,*g)]
                    state[0]+=1;state[1]+=u;state[2]+=z
                if period in REPORT:
                    w=weekly[phase,period,p,week(v.at)]
                    for j,t in enumerate((1,int(v.bp>0),u,z,int(bool(v.link)))):w[j]+=t
        for r in summarize(book,strict,period,ranges):
            p=r['方案'];kind,state=r['点型'],r['行情']
            n,u,z=sums[p,kind,state]
            assert n==r['满期']
            yield dict(平台=venue,偏移分钟=phase,**r,晚两分同截止顺向=u,晚两分等长顺向=z,
                       晚两分同截止率=ratio(u,n),晚两分等长率=ratio(z,n))
        for p in ALL[2:]:
            pairs=[(a,due[C][k]) for k,a in due[p].items() if k in due[C] and a.at<due[C][k].at]
            fixed=[(a,b) for a,b in pairs if a.version==b.version and b.at-a.at<30*M]
            other.append(dict(平台=venue,偏移分钟=phase,分期=period,方案=p,
                相对越界新增=len(kept[p]-kept[C]),相对越界丢失=len(kept[C]-kept[p]),
                越界均满且提早=len(pairs),早报顺向=sum(a.bp>0 for a,b in pairs),
                越界顺向=sum(b.bp>0 for a,b in pairs),同版差不足30分=len(fixed),
                同版早报顺向=sum(a.bp>0 for a,b in fixed),
                同版越界同截止顺向=sum((a.finish-b.entry)*(1 if a.point.endswith('买') else -1)>0 for a,b in fixed),
                仅早报满期=len(set(due[p])-set(due[C])),仅越界满期=len(set(due[C])-set(due[p])),
                超过15分=sum((v.at-v.start)>15*M for v in due[p].values())))


def intervals(venue,weekly):
    for period in REPORT:
        weeks=sorted({w for s,t,p,w in weekly if t==period})
        n=len(weeks)
        reps=np.random.default_rng(20261227).multinomial(n,np.ones(n)/n,size=10000)
        weights=np.vstack([np.ones(n),reps])
        out={}
        for plan in (Q,C,MAIN,MOVE):
            for i in range(5):
                counts=np.array([weekly[i,period,plan,w] for w in weeks])
                samples=weights@counts
                assert samples[:,0].min()>0
                out[i,plan]=100*samples[:,1:]/samples[:,0:1]
        for plan in (MAIN,MOVE):
            for ref in (Q,C):
                for label,ids in [('原起点',[0]),('错开等权',[1,2,3,4])]:
                    mat=np.mean([out[i,plan]-out[i,ref] for i in ids],axis=0)
                    lohi=np.quantile(mat[1:],[.025,.975],axis=0)
                    for j,name in enumerate(('顺向','迟两分同止','迟两分等长','确认')):
                        yield dict(平台=venue,分期=period,方案=plan,对照=ref,起点=label,指标=name,周数=n,
                           差值pp=round(float(mat[0,j]),6),下限pp=round(float(lohi[0,j]),6),上限pp=round(float(lohi[1,j]),6))


def run(venue,cache,job,target):
    target.mkdir(parents=True,exist_ok=False)
    src=job/('x1/phase' if venue=='OKX' else 'phase')/venue
    f=job/('w1'+venue[0])
    proof=f/'时钟检查.json'
    cfg=json.loads(proof.read_bytes())
    assert all(digest(f/name)==v for name,v in cfg['输出'].items())
    extra={'分格明细.csv':job/'compare5/分格明细.csv','五种起点.csv':job/'x1/复核/五种起点.csv',
           '分桶重算.csv':job/'detail-c/分桶重算.csv'}
    assert all(digest(extra.get(name,src/name))==v for name,v in cfg['输入'].items())
    start=json.loads((job/('g2'+venue[0]+'-a')/'拟合.json').read_bytes())['起点']
    values={}
    for coin in COINS:
        rawfiles=files(cache,venue,coin)
        assert {p.name:digest(p) for p in rawfiles}==cfg['分钟'][coin]
        values[coin]=load_ticks(rawfiles,start)
    allrows=[];pairs=[];cuts=[];total=0;weekly=defaultdict(lambda:[0]*5)
    for phase in range(5):
        folder=src/str(phase)
        strict={};book={p:{} for p in ALL};late={}
        for coin in COINS:
            five=frame(folder/(coin+'_bars.csv'))
            raw=values[coin][phase:phase+5*len(five)]
            verify_bars(raw,five)
            total+=process(venue,phase,coin,job,folder,five,raw,strict,book,late,cuts,target)
        rows=list(by_period(venue,phase,strict,book,late,weekly,pairs))
        truth={(x['分期'],x['方案'],x['点型'],x['行情']):x for x in read_csv(f/f'{phase}-分格.csv') if x['方案'] in (Q,C)}
        for r in rows:
            if r['方案'] in (Q,C):
                x=truth.pop((r['分期'],r['方案'],r['点型'],r['行情']))
                check(r,x,{k:k for k in r if k not in ('平台','分期','方案','点型','行情')})
        assert not truth
        table(target/f'{phase}-分格.csv',rows)
        allrows.extend(r for r in rows if r['点型']==r['行情']==BOTH)
        print(venue,phase,len(rows),len(book[Q]),'OK',flush=True)
    table(target/'主表.csv',allrows)
    table(target/'配对.csv',pairs)
    table(target/'截断.csv',cuts)
    table(target/'同周.csv',[dict(偏移分钟=i,分期=t,方案=p,周=w,满期=n,顺向=a,迟两分同止=u,迟两分等长=z,命中=h)
                              for (i,t,p,w),(n,a,u,z,h) in sorted(weekly.items())])
    table(target/'区间.csv',list(intervals(venue,weekly)))
    dump(target/'检查.json',dict(平台=venue,版本='W4',主上限分钟=15,固定对照=list(CAPS),周重抽=10000,
        逐条核对=total,截断=len(cuts),输入=digest(proof),
        程序={s:digest(Path(__file__).parent/(s+'.py')) for s in
              ('越界限时','错相时钟','错相提前','分层对照','继续等待','分型样本','分型协同','分钟估计')},
        输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    print('W4_PASS',venue,total,len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('venue',choices=VENUES)
    for k in ('cache','job','target'):cli.add_argument(k,type=Path)
    run(**vars(cli.parse_args()))
