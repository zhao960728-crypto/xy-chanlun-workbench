"""W3。在两年已结算的错开起点上分配一根平均等待。原起点只发报、核验和计分。"""
from __future__ import annotations
import argparse
from bisect import bisect_right
from collections import defaultdict, Counter
from pathlib import Path
import json
import numpy as np
from 分型样本 import (M, LAG, END, COINS, POINTS, BOTH, TURN, EXT, FORMAL, OLD, NEW, TRANSFER, COMMON,
                    frame, cue, spans, ms, stamp, week, read_csv, digest, dump, table)
from 分层对照 import Seen, check
from 错相提前 import records
from 分型接续 import write_gzip
from 五种提示 import Q, D, R, C, VENUES

BASE = (Q, D, R, C)
MAIN = 'W3'
SMALL = '仅点型'
ALL = (*BASE, MAIN, SMALL)
ST = ('上行', '震荡', '下行')
WHEN = '2023起'
CUTS = tuple(ms(f'{y}-{m:02d}-01') for y in range(2023,2027) for m in (1,4,7,10))
PERIODS = {WHEN: [(CUTS[0], spans()[OLD][0][1])], **spans()}
ELIGIBLE = (WHEN, NEW, OLD, TRANSFER, COMMON)
PRIOR = 200
UNIT = 100
BUDGET = 5*UNIT


def events(folder, phase, limit):
    for coin in COINS:
        for r in records(folder/f'{phase}-{coin}-发报.csv.gz'):
            if r['方案'] not in BASE or not r['发报毫秒']: continue
            t = int(r['发报毫秒'])
            if t >= limit: continue
            q = int(r['原毫秒'])
            assert t >= q and q//M%5 == phase and q%M == 0 and r['币'] == coin
            assert r['首报分支'] in (TURN,EXT)
            k = r['编号'], int(r['跟随'])
            version = k + (int(r['极值毫秒']), float(r['极值价']), int(r['版本']))
            yield (t, BASE.index(r['方案']), k, q, r['点型'], r['原行情'], r['首报分支'], version)


def labels(folder, phase, limit=None):
    by_event = {}
    for coin in COINS:
        for row in records(folder/f'{phase}-{coin}-计价.csv.gz'):
            if row['方案'] not in BASE: continue
            t = int(row['发报毫秒'])
            if limit is not None and t+LAG >= limit: continue
            k = (row['编号'],int(row['跟随'])), BASE.index(row['方案'])
            assert k not in by_event
            by_event[k] = row
    return by_event


def detail(folder, limit):
    # 每一行表示一个原始编号。最迟可用的结算刻不晚于原报后 480 分。
    # 各方案列分别为价格三项之和、命中、丢失原正式、实际发出、等待分钟。
    rows = []
    first = ms('2021-01-01')
    for phase in range(1,5):
        quotes = labels(folder,phase,limit)
        obs = {(k,j): (t,q,p,s,b,ver) for t,j,k,q,p,s,b,ver in events(folder,phase,limit)}
        for (k,j),(t,q,p,s,b,ver) in obs.items():
            if j or q+2*LAG >= limit or q<first: continue
            assert t == q and s in ST
            cell = 3*POINTS.index(p)+ST.index(s) if b==EXT else -1
            fields = []
            for m in range(len(BASE)):
                line = obs.get((k,m))
                if not line or line[0]>q+LAG:
                    assert b==EXT and m
                    fields.extend((0,0,int(original is not None),0,240))
                    continue
                u,q0,p0,s0,b0,version = line
                assert (q,p,s,b)==(q0,p0,s0,b0)
                row=quotes[k,m]
                assert int(row['发报毫秒']) == u and q<=u<=q+LAG and u+LAG<limit
                link=None
                if row['处置']=='原极值确认':
                    link=version[:-1]+(int(row['处置毫秒']),)
                    assert u<link[-1]<=u+LAG
                if not m: original=link
                score=int(float(row['方向bp'])>0)+int(row['迟两分等长'])+int(row['迟两分同止'])
                fields.extend((score,int(bool(link)),int(original is not None and link!=original),1,(u-q)//M))
            if b==TURN: assert fields==fields[:5]*len(BASE)
            rows.append([q,phase,cell,*fields])
    return np.asarray(sorted(rows),dtype=np.int64)


def domain(cut):
    return ms(str(int(stamp(cut)[:4])-2)+stamp(cut)[4:10])


def train_set(arr,cut):
    # 对每个季度独立截断，恰好到期仍不可见。
    ok=(arr[:,0]>=domain(cut)) & (arr[:,0]+2*LAG<cut)
    a=arr[ok]
    assert len(a)>1000 and set(a[:,1])=={1,2,3,4}
    return a


def schedule(a,wide):
    overall=a[a[:,2]>=0]
    blocks=24 if wide else 8
    cell_ids=overall[:,2] if wide else overall[:,2]//3
    pooled=overall[:,3:].reshape(-1,len(BASE),5).sum(axis=0)
    prior=(pooled[:,0]-pooled[0,0])/len(overall)
    at=np.full(BUDGET+1,-np.inf)
    at[0]=0.
    stages=[];options=[]
    for i in range(blocks):
        group=overall[cell_ids==i]
        n=len(group)
        h=group[:,3:].reshape(n,len(BASE),5).sum(axis=0)
        assert h[0,3]==n and h[0,4]==0
        # 所有分值为各原号相对 Q 的三次顺向标志净增量，未发按零。
        score=n*((h[:,0]-h[0,0])+PRIOR*prior)/(n+PRIOR)
        ticks=(h[:,4]*UNIT+len(a)-1)//len(a)
        permitted=(h[:,2]==0) & (h[:,1]*n>=h[:,3]*h[0,1]) & (h[:,3]>0)
        if n<100:
            fallback=BASE.index(R) if permitted[BASE.index(R)] else 0
            permitted[:]=False
            permitted[fallback]=True
            if fallback:
                # 小格先固定 R1，若整份表在预算内无解，以 Q 兜底。
                permitted[0]=True
                score[0]=-1.e8
        out=np.full_like(at,-np.inf)
        picks=np.full(BUDGET+1,-1,dtype=int)
        for j,cost in enumerate(ticks):
            if not permitted[j] or cost>BUDGET: continue
            candidate=at[:BUDGET+1-cost]+score[j]
            better=candidate>out[cost:]
            picks[cost:][better]=j
            out[cost:][better]=candidate[better]
        assert np.isfinite(out).any()
        at=out
        stages.append(picks)
        options.append((h,ticks,score,permitted,n))
    end=int(at.argmax());res=[];time=end
    for i in reversed(range(blocks)):
        h,ticks,score,ok,n=options[i]
        j=int(stages[i][time])
        assert ok[j]
        time-=int(ticks[j])
        res.append((POINTS[i//3 if wide else i],ST[i%3] if wide else BOTH,BASE[j],n,
                    int(h[j,3]),int(h[0,1]),int(h[j,1]),int(h[j,2]),int(h[j,4]),int(ticks[j]),round(float(score[j]),6)))
    assert time==0 and sum(v[8] for v in res)<=5*len(a)
    return res[::-1],end


def make_maps(folder,out):
    # 不读主起点的任何未来记录。
    source=detail(folder,END)
    maps={};logs=[];tables=[];partial=[]
    for cut in CUTS:
        a=train_set(source,cut)
        prefix=None
        if cut in (CUTS[0],CUTS[6],CUTS[-1]):
            prefix=train_set(detail(folder,cut),cut)
            assert np.array_equal(a,prefix)
            partial.append(dict(截止=stamp(cut),原号=len(a),格值=a.size,最晚原报=stamp(int(a[-1,0])),
                                最晚可能结算=stamp(int(a[-1,0])+2*LAG)))
        for mode in (MAIN,SMALL):
            assignments,ticks=schedule(a,mode==MAIN)
            if prefix is not None: assert (assignments,ticks)==schedule(prefix,mode==MAIN)
            costs=sum(line[8] for line in assignments)
            logs.append(dict(分法=mode,季度=stamp(cut),训练起=stamp(domain(cut)),
                 训练末报=stamp(int(a[-1,0])),最晚用数=stamp(int(a[-1,0])+2*LAG),
                 总数=len(a),延伸=int(np.sum(a[:,2]>=0)),平均等待=round(costs/len(a),6),
                 预算用量=ticks/UNIT,预算上限=5))
            for p,s,plan,n,issued,hit0,hit,loss,wait,cost,val in assignments:
                assert not loss
                maps[mode,cut,p,s]=plan
                tables.append(dict(分法=mode,季度=stamp(cut),点型=p,行情=s,选择=plan,延伸数=n,
                    训练发报=issued,训练原命中=hit0,训练选用命中=hit,丢失=loss,
                    训练等待总分=wait,分配用量=cost/UNIT,收缩分差=val))
    table(out/'训练季度.csv',logs)
    table(out/'时间截断.csv',partial)
    table(out/'分配表.csv',tables)
    return maps


def emit(root,policy,stop):
    choices={}; issued={p:{} for p in ALL}
    # 事件先后按首次可见的收盘分钟排列。Q 在同刻的其他动作之前处理。
    for line in sorted(events(root,0,stop)):
        t,j,k,q,p,s,b,version=line
        plan=BASE[j]
        if j==0:
            assert t==q and k not in choices
            idx=bisect_right(CUTS,t)-1
            def choose(mode):
                if b==TURN:return Q
                if idx<0 or s not in ST:return R
                return policy[mode,CUTS[idx],p,s if mode==MAIN else BOTH]
            choices[k]={mode:choose(mode) for mode in (MAIN,SMALL)}
        first=issued[Q].get(k)
        assert not j or (first and first[3:7]==line[3:7])
        assert k not in issued[plan]
        issued[plan][k]=line
        for mode,action in choices[k].items():
            if plan==action:
                assert k not in issued[mode]
                issued[mode][k]=line
    return issued,choices


def settle(venue,job,out,policy):
    root=job/('w1'+venue[0])
    feed,choices=emit(root,policy,END+1)
    cuts=[]
    for stop in (CUTS[1], CUTS[6]+2*M, ms('2026-09-01'), END-91*M):
        prefix,sel=emit(root,{k:v for k,v in policy.items() if k[1]<stop},stop)
        assert sel=={k:v for k,v in choices.items() if feed[Q][k][0]<stop}
        for plan in ALL:
            assert prefix[plan]=={k:v for k,v in feed[plan].items() if v[0]<stop}
        cuts.append(dict(截止前=stamp(stop),选择数=len(sel),发报数=sum(map(len,prefix.values()))))
    table(out/'发报截断.csv',cuts)
    started=[]
    for k,tick in feed[Q].items():
        q=tick[0]
        for mode in (MAIN,SMALL):
            row=feed[mode].get(k)
            started.append(dict(编号=k[0],跟随=k[1],原毫秒=q,点型=tick[4],原行情=tick[5],分支=tick[6],
                分法=mode,当时选择=choices[k][mode],发报毫秒=row[0] if row else None,
                等待分钟=(row[0]-q)//M if row else None))
    # 记录分派后，才载入原起点的价格与正式处置。
    write_gzip(out/'实际分配.csv.gz',started)
    src=job/('x1/phase' if venue=='OKX' else 'phase')/venue/'0'
    strict={}
    for coin in COINS:
        five=frame(src/(coin+'_bars.csv'))
        for r in read_csv(src/(coin+'_formal.csv')):
            a=cue(coin,five,r,FORMAL)
            assert a.key_at not in strict
            strict[a.key_at]=a
    quotes=labels(root,0)
    book={p:{} for p in ALL};late={}
    for plan,byk in feed.items():
        for key,(t,j,k,q,p,s,branch,ver) in byk.items():
            assert key==k and t>=q
            r=quotes[k,j]
            assert t==int(r['发报毫秒'])
            link=lead=None
            if r['处置']=='原极值确认':
                link=ver[:-1]+(int(r['处置毫秒']),)
                lead=(link[-1]-t)//M
                assert link in strict and 0<lead<=240 and strict[link].point==p
            entry,finish,bp=(float(r[name]) if r[name] else None for name in ('次开','终点','方向bp'))
            if bp is not None:
                assert abs((1 if p.endswith('买') else -1)*10000*(finish-entry)/entry-bp)<1e-8
            book[plan][k]=Seen(k,ver,t,q,p,s,bp,entry,finish,link,lead)
            if t+32*M<=END:
                late[plan,k]=int(r['迟两分同止']),int(r['迟两分等长'])
    return book,strict,late,choices


def grade(venue,job,out,book,strict,late,choices):
    from 分层对照 import keys, summarize
    from 分型样本 import ratio
    fixed={(r['分期'],r['方案'],r['点型'],r['行情']):r for r in read_csv(job/'compare5/分格明细.csv')
           if r['平台']==venue and r['方案'] in BASE}
    rows=[];groups=[];wk=defaultdict(lambda:[0]*5)
    for period,ranges in PERIODS.items():
        extras=defaultdict(lambda:[0]*3)
        counts=Counter()
        for k,b in book[Q].items():
            if any(x<=b.at<=y-LAG for x,y in ranges):
                for mode in (MAIN,SMALL):
                    counts[mode,b.point,b.state,choices[k][mode],k in book[mode]]+=1
        for (mode,p,s,action,sent),n in sorted(counts.items()):
            groups.append(dict(平台=venue,分期=period,分法=mode,点型=p,行情=s,选择=action,有发报=int(sent),原号=n))
        for plan,items in book.items():
            for k,v in items.items():
                if any(a<=v.at<=b-LAG for a,b in ranges):
                    u,z=late[plan,k]
                    w=wk[period,plan,week(v.at)]
                    for j,x in enumerate((1,int(v.bp>0),u,z,int(bool(v.link)))): w[j]+=x
                    for group in keys(v.point,v.state):
                        e=extras[(plan,*group)]
                        e[0]+=1;e[1]+=u;e[2]+=z
        for r in summarize(book,strict,period,ranges):
            plan,p,s=r['方案'],r['点型'],r['行情']
            n,u,z=extras[plan,p,s]
            assert n==r['满期']
            row=dict(平台=venue,**r,晚两分同截止顺向=u,晚两分等长顺向=z,
                晚两分同截止率=ratio(u,n),晚两分等长率=ratio(z,n))
            if plan in BASE and period!=WHEN:
                orig=fixed.pop((period,plan,p,s))
                check(row,orig,{k:k for k in row if k not in ('平台','分期','方案','点型','行情')})
            rows.append(row)
    assert not fixed
    full={(r['分期'],r['方案']):r for r in rows if r['点型']==r['行情']==BOTH}
    table(out/'原号选择.csv',groups)
    table(out/'分格.csv',rows)
    table(out/'主表.csv',list(full.values()))
    table(out/'同周.csv',[dict(平台=venue,分期=t,方案=p,周=w,满期=n,顺向=a,迟两分同止=u,迟两分等长=z,命中=h)
                       for (t,p,w),(n,a,u,z,h) in sorted(wk.items())])
    return full,wk


def compare(venue,full,wk):
    result=[]
    for period in ELIGIBLE:
        days=sorted({w for (t,p,w) in wk if t==period})
        rng=np.random.default_rng(20261227)
        n=len(days)
        reps=rng.multinomial(n,np.ones(n)/n,size=10000).astype(float)
        selected={};late={};early={}
        for plan in ALL:
            a=np.asarray([wk[period,plan,d] for d in days])
            assert a[:,0].sum()==full[period,plan]['满期'] and a[:,1].sum()==full[period,plan]['顺向']
            sample=reps@a
            assert sample[:,0].min()>0
            selected[plan]=100*sample[:,1]/sample[:,0]
            late[plan]=100*sample[:,3]/sample[:,0]
            early[plan]=full[period,plan]['平均等待分']
        order=sorted(BASE,key=early.get)
        for x in (MAIN,SMALL):
            waiting=early[x]
            tests=[(p,p,0.) for p in BASE]+([(SMALL,SMALL,0.)] if x==MAIN else [])
            if early[order[0]]<=waiting<=early[order[-1]]:
                i=next(i for i in range(1,len(order)) if early[order[i]]>=waiting)
                a,b=order[i-1:i+1]
                tests.append((a,b,(waiting-early[a])/(early[b]-early[a])))
            for a,b,r in tests:
                def diff(field):
                    return round(full[period,x][field]-(1-r)*full[period,a][field]-r*full[period,b][field],6)
                def ci(curve):
                    dx=curve[x]-(1-r)*curve[a]-r*curve[b]
                    return [round(float(u),6) for u in np.quantile(dx,[.025,.975])]
                lo,hi=ci(selected)
                lo2,hi2=ci(late)
                result.append(dict(平台=venue,分期=period,方案=x,对照='等时' if a!=b else a,
                    对照甲=a,对照乙=b,乙权重=round(r,8),周数=n,顺向率差=diff('顺向率'),下限=lo,上限=hi,
                    迟两分等长差=diff('晚两分等长率'),迟两分下限=lo2,迟两分上限=hi2,
                    确认率差=diff('确认率'),全体早分差=diff('全体平均早分钟'),覆盖率差=diff('覆盖率')))
    return result


def run(job,target):
    target.mkdir(exist_ok=False,parents=True)
    summary=[];pairs=[];inputs={}
    for venue in VENUES:
        root=job/('w1'+venue[0])
        checkfile=root/'时钟检查.json'
        cfg=json.loads(checkfile.read_bytes())
        assert cfg['版本']=='W1' and cfg['平台']==venue
        assert all(digest(root/f)==v for f,v in cfg['输出'].items())
        inputs[venue]=digest(checkfile)
        files=job/('x1/phase' if venue=='OKX' else 'phase')/venue
        for coin in COINS:
            for suffix in ('_bars.csv','_formal.csv'):
                basename='0/'+coin+suffix
                assert digest(files/basename)==cfg['输入'][basename]
        folder=target/venue
        folder.mkdir()
        print('训练',venue,flush=True)
        policy=make_maps(root,folder)
        print('逐号',venue,flush=True)
        full,wk=grade(venue,job,folder,*settle(venue,job,folder,policy))
        summary.extend(full.values())
        pairs.extend(compare(venue,full,wk))
    table(target/'主表.csv',summary)
    table(target/'对照.csv',pairs)
    inputs['原表']=digest(job/'compare5/分格明细.csv')
    dump(target/'复核.json',dict(版本=MAIN,输入=inputs,训练偏移=[1,2,3,4],计分偏移=0,季度数=len(CUTS),
                              训练年数=2,每条预算分=5,预算精度分=.01,先验条数=PRIOR,小格条数=100,
                              主观察=WHEN,训练截断每所=3,实报截断每所=4,周重抽=10000,种子=20261227,
                              程序={s:digest(Path(__file__).parent/(s+'.py')) for s in
                              ('一根等待','错相提前','分型样本','分型接续','分层对照','五种提示')},
                              输出={f.relative_to(target).as_posix():digest(f) for f in sorted(target.rglob('*')) if f.is_file()}))
    print('W3_PASS',len(summary),len(pairs))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for k in ('job','target'):cli.add_argument(k,type=Path)
    run(**vars(cli.parse_args()))
