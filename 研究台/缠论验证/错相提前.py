"""W2。用已满期的错开起点学习在 R1 时发报的边际价值，原起点只作历史计分。"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import argparse,csv,gzip,json,hashlib
import numpy as np
from 分型样本 import (M,LAG,END,OLD,NEW,TRANSFER,COMMON,POINTS,COINS,FORMAL,BOTH,EXT,week,spans,frame,
                    cue,ratio,read_csv,stamp,digest,dump,table)
from 分钟估计 import files,load_ticks,WEEK,DAY
from 分型接续 import write_gzip
from 分层对照 import Seen,summarize,keys,check
from 五种提示 import VENUES,C,R,Q

ALWAYS='先到即报'
GROUP='只分组'
W2='W2'
RULES=(ALWAYS,GROUP,W2)
METHODS=(Q,R,C,*RULES)
NEED=480*M
WINDOW=104*WEEK
STATES=('上行','震荡','下行')
BASIC=1+8+3+24+1
COST=.001
SEED=20261227


def monday(k):
    return k*WEEK-3*DAY


def records(path):
    with gzip.open(path,'rt',encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)


@dataclass(frozen=True,slots=True)
class Event:
    coin:str
    shift:int
    lever:tuple
    point:str
    regime:str
    branch:str
    qtime:int
    t:int
    ver:tuple
    plan:str
    reason:str

    @property
    def tag(self):
        return self.shift,*self.lever

    @property
    def sign(self):
        return 1 if self.point.endswith('买') else -1


def notices(folder,shift,coin,stop):
    feed=[]
    for r in records(folder/f'{shift}-{coin}-发报.csv.gz'):
        plan=r['方案']
        if not r['发报毫秒'] or plan not in (Q,R,C):continue
        t=int(r['发报毫秒'])
        if t>stop:continue
        q=int(r['原毫秒'])
        assert q<=t and q//M%5==shift and r['币']==coin and int(r['偏移分钟'])==shift
        v=int(r['极值毫秒']),float(r['极值价']),int(r['版本'])
        key=r['编号'],int(r['跟随'])
        feed.append(Event(coin,shift,key,r['点型'],r['原行情'],r['首报分支'],q,t,v,plan,r['动作']))
    return sorted(feed,key=lambda a:(a.t,(Q,C,R).index(a.plan),a.lever))


def walk(feed):
    # 一旦 C 到达，后面的 R 不再产生选择。没有 C 也要保留早到的 R。
    known={p:{} for p in (Q,R,C)};decisions=[]
    for a in feed:
        k=a.tag
        assert k not in known[a.plan]
        known[a.plan][k]=a
        q=known[Q][k]
        assert q.t==a.qtime and q.point==a.point and q.regime==a.regime and q.branch==a.branch
        if a.plan==R and k not in known[C]:
            if a.reason=='分钟反转' and a.ver==q.ver and q.branch==EXT:
                decisions.append(a)
    return known,decisions



def vector(e,prices,start):
    i=(e.t-start)//M
    q=(e.qtime-start)//M
    assert i>60 and 0<q<=i
    cell=POINTS.index(e.point)
    features=np.zeros(BASIC)
    features[[0,1+cell]]=1.
    # 起点预热不足时不编码行情与交互，仍计入当时已见的点型和价格。
    if e.regime in STATES:
        state=STATES.index(e.regime)
        features[[9+state,12+3*cell+state]]=1.
    else:assert e.regime=='未预热'
    features[-1]=float(e.coin=='ETH')
    elapsed=(e.t-e.qtime)//M
    x=[elapsed/10,min(elapsed,5)/5,(elapsed%5)/4.]
    aligned=[]
    side=e.sign
    for coin in (e.coin,COINS[1-COINS.index(e.coin)]):
        ticks=prices[coin]
        assert i<=len(ticks)
        h=ticks[i-61:i]
        # h 只包含 R1 发报收盘及更早的分钟。
        close=h[:,2]
        spot=close[-1]
        step=np.diff(close)
        scale=max(float(np.sqrt((step@step)/60)),float(spot)*1e-6)
        vec=[side*(spot-close[-1-n])/(scale*n**.5) for n in (1,3,5,15,30,60)]
        vec.append(side*(spot-ticks[q-1,2])/(scale*max(1,elapsed)**.5))
        for n in (1,5,15,60):
            high,low=h[-n:,0].max(),h[-n:,1].min()
            width=high-low
            vec+=[side*(2*spot-high-low)/max(width,scale*1.e-5),width/(scale*n**.5)]
        aligned.append(vec)
        x+=vec
        if coin==e.coin:
            x+=[side*(spot-e.ver[1])/(scale*5.),scale*10000/spot]
    x+=[aligned[0][j]-aligned[1][j] for j in range(7)]
    x+=[aligned[0][j]*aligned[1][j] for j in (0,2,4)]
    out=np.r_[features,np.clip(x,-4.,4.)]
    assert np.isfinite(out).all()
    return out


def settlements(folder,shift,coin,stop):
    # 只允许上个截止前已经确认或已过期的价和处置进入历史样本。
    seen={}
    for r in records(folder/f'{shift}-{coin}-计价.csv.gz'):
        p=r['方案']
        if p not in (Q,R,C):continue
        t=int(r['发报毫秒'])
        if t+LAG>=stop:continue
        settled=int(r['处置毫秒']) if r['处置毫秒'] else None
        assert settled is None or t<settled<=t+LAG
        win=r['处置']=='原极值确认'
        lead=(settled-t)//M if win else 0
        a=float(r['方向bp'])>0
        u,v=int(r['迟两分同止']),int(r['迟两分等长'])
        tag=shift,r['编号'],int(r['跟随'])
        assert (p,tag) not in seen
        seen[p,tag]=(t,(int(a)+u+v)/3+win+COST*min(lead,60))
    return seen


def train_rows(shifts,prices,start,folder,stop,log):
    result=[]
    for shift in shifts:
        assert shift in (1,2,3,4)
        for coin in COINS:
            logs=notices(folder,shift,coin,stop-1)
            known,triggers=walk(logs)
            pool=[e for e in triggers if e.t+NEED<stop]
            design=[vector(e,prices,start) for e in pool]
            scores=settlements(folder,shift,coin,stop)
            available=0
            for e,x in zip(pool,design,strict=True):
                later=known[C].get(e.tag)
                t,r=scores[R,e.tag]
                assert t==e.t
                y=0.
                if later and later.t<=e.t+LAG:
                    assert later.t>t and later.t+LAG<stop
                    at,y=scores[C,e.tag]
                    assert at==later.t
                    available+=1
                result.append((t,e.tag,x,r-y))
            log.append(dict(起点=shift,币=coin,机会=len(triggers),已结算=len(pool),到时有越界=available))
    result.sort(key=lambda r:(r[0],r[1]))
    assert result and all(t+NEED<stop for t,*_ in result)
    return np.array([e[0] for e in result]),np.array([e[2] for e in result]),np.array([e[3] for e in result])


def coefficients(x,y):
    penalty=.1*len(y)*np.eye(x.shape[1]);penalty[0,0]=0.
    return np.linalg.solve(x.T@x+penalty,x.T@y)


def fit(train,k):
    t,x,y=train
    boundary=monday(k)
    a,b=np.searchsorted(t,[boundary-WINDOW,boundary-NEED])
    weeks=len(np.unique((t[a:b]+3*DAY)//WEEK))
    info=dict(周一=stamp(boundary),起始毫秒=boundary-WINDOW,周界毫秒=boundary,机会=int(b-a),有效周=weeks,
              最晚入样毫秒=int(t[b-1]) if b>a else None,最晚允许计价毫秒=int(t[b-1]+NEED) if b>a else None)
    if b>a:assert t[b-1]+NEED<boundary and t[a]>=boundary-WINDOW
    if b<len(t):assert t[b]+NEED>=boundary
    if b-a<1000 or weeks<52:return info,None
    part=x[a:b].copy()
    coef=coefficients(part,y[a:b])
    small=coefficients(part[:,:BASIC].copy(),y[a:b])
    return info,(coef,small)


def dispatch(pool,weights,prices,start):
    selection={p:set() for p in RULES}
    rows=[]
    for e in pool:
        model=weights[week(e.t)]
        selection[ALWAYS].add(e.tag)
        vec=vector(e,prices,start)
        score=simple=None
        if model is not None:
            score=float(vec@model[0]);simple=float(vec[:BASIC]@model[1])
            if score>0:selection[W2].add(e.tag)
            if simple>0:selection[GROUP].add(e.tag)
        rows.append(dict(编号=e.lever[0],跟随=e.lever[1],币=e.coin,原毫秒=e.qtime,机会毫秒=e.t,周界=monday(week(e.t)),
            点型=e.point,原行情=e.regime,变动估计=score,分组估计=simple,立即=int(e.tag in selection[W2]),
            分组立即=int(e.tag in selection[GROUP]),特征指纹=hashlib.sha256(vec.astype('<f8').tobytes()).hexdigest()))
    return selection,rows

def replay_zero(folder,prices,start,stop):
    pool=[];feed={p:{} for p in (Q,R,C)}
    for coin in COINS:
        known,options=walk(notices(folder,0,coin,stop))
        pool+=options
        for p in known:feed[p].update(known[p])
    pool.sort(key=lambda e:(e.t,e.lever))
    return feed,pool


def simulate(folder,prices,start,target):
    tally=[]
    estimated=train_rows(range(1,5),prices,start,folder,END,tally)
    table(target/'训练池.csv',tally)
    feed,pool=replay_zero(folder,prices,start,END)
    weights={};log=[];model={}
    for k in range(week(start),week(END-1)+1):
        d,coef=fit(estimated,k)
        weights[k]=coef
        if coef:model[str(monday(k))]=[x.tolist() for x in coef]
        log.append(d)
    table(target/'每周边界.csv',log)
    dump(target/'系数.json',model)
    chosen,rows=dispatch(pool,weights,prices,start)
    write_gzip(target/'原起点决策.csv.gz',rows)
    # 决策表没有使用原起点计价表。用不同周界的物理价格前缀、当时才可见的时钟验证。
    proof=[]
    tests=np.linspace(len(pool)//5,len(pool)-1,6).astype(int)
    for test in tests:
        e=pool[test]
        w=week(e.t);cut=monday(w)
        n=(e.t-start)//M
        price_cut={coin:a[:n] for coin,a in prices.items()}
        _,prefix=replay_zero(folder,price_cut,start,e.t)
        assert [x for x in pool if x.t<=e.t]==prefix
        given=weights[w]
        train=estimated
        b=int(np.searchsorted(train[0],cut-NEED))
        if test in tests[[1,4]]:
            train=train_rows(range(1,5),{c:a[:(cut-start)//M] for c,a in prices.items()},start,folder,cut,[])
            assert all(np.array_equal(z,x[:b]) for x,z in zip(estimated,train,strict=True))
        else:
            train=tuple(x[:b].copy() for x in estimated)
        info,check_model=fit(train,w)
        if given:assert all(np.array_equal(a,d) for a,d in zip(given,check_model,strict=True))
        else:assert check_model is None
        live=[x for x in prefix if x.t>=cut]
        _,details=dispatch(live,{w:check_model},price_cut,start)
        assert details==[r for r in rows if cut<=r['机会毫秒']<=e.t]
        # 未来价格设为无效；不得改变此刻的判断。
        shifted={k:np.concatenate((v[max(0,(min(x.qtime for x in live)-start)//M-64):],np.full((60,3),np.nan))) for k,v in price_cut.items()}
        earlier=max(start,min(x.qtime for x in live)-64*M)
        assert dispatch(live,{w:check_model},shifted,earlier)[1]==details
        proof.append(dict(截至=stamp(e.t),周界=stamp(cut),末次可计价=info['最晚允许计价毫秒'],决策机会=len(prefix),当周核对=len(details),
            训练池全重建=int(test in tests[[1,4]]),未来扰动差异=0))
    table(target/'时间截断.csv',proof)
    print('冻结原起点',len(pool),{k:len(v) for k,v in chosen.items()},'周界',len(weights),flush=True)
    return feed,chosen


def connect(folder,src,feed,chosen):
    # 先按唯一的原编号、跟随和冻结决策选择最终发报，连未发的一起保存。
    deployed={p:dict(v) for p,v in feed.items()}
    for p in RULES:
        chosen_at=chosen[p]
        deployed[p]={}
        for tag in feed[Q]:
            event=feed[R].get(tag) if tag in chosen_at else feed[C].get(tag)
            if event:
                assert event.t>=feed[Q][tag].t and (tag not in feed[C] or event.t<=feed[C][tag].t)
                deployed[p][tag]=event
    strict={};prices={}
    for coin in COINS:
        five=frame(src/(coin+'_bars.csv'))
        for r in read_csv(src/(coin+'_formal.csv')):
            c=cue(coin,five,r,FORMAL)
            assert c.key_at not in strict
            strict[c.key_at]=c
        for row in records(folder/f'0-{coin}-计价.csv.gz'):
            if row['方案'] not in feed:continue
            key=row['编号'],int(row['跟随'])
            k=row['方案'],(0,*key)
            assert k not in prices
            prices[k]=row
    book={p:{} for p in METHODS};late={};index=[]
    for p in METHODS:
        for tag,q in deployed[Q].items():
            item=deployed[p].get(tag)
            index.append(dict(编号=q.lever[0],跟随=q.lever[1],原毫秒=q.t,方案=p,
                实际来源=item.plan if item else '未发',发报毫秒=item.t if item else None))
            if not item:continue
            row=prices[item.plan,tag]
            assert int(row['发报毫秒'])==item.t and item.tag==tag and item.lever not in book[p]
            entry,finish,bp=(float(row[k]) if row[k] else None for k in ('次开','终点','方向bp'))
            if bp is not None:assert abs(item.sign*10000*(finish-entry)/entry-bp)<1e-8
            version=item.lever+item.ver
            link=lead=None
            if row['处置']=='原极值确认':
                link=version[:-1]+(int(row['处置毫秒']),)
                assert link in strict and item.t<link[-1]<=item.t+LAG
                lead=(link[-1]-item.t)//M
            book[p][item.lever]=Seen(item.lever,version,item.t,q.t,q.point,q.regime,bp,entry,finish,link,lead)
            if item.t+32*M<=END:
                late[p,item.lever]=int(row['迟两分同止']),int(row['迟两分等长'])
    return book,strict,late,index


def aggregates(venue,strict,book,late):
    weekly=defaultdict(lambda:[0]*5)
    rows=[];pair=[]
    for period,ranges in spans().items():
        due={};counts=defaultdict(lambda:[0]*3);hits={}
        for p in METHODS:
            due[p]={};hits[p]=set()
            for v in book[p].values():
                if v.link and any(lo<=v.at<v.link[-1]<hi for lo,hi in ranges):
                    hits[p].add(v.link)
                if not any(lo<=v.at<=hi-LAG for lo,hi in ranges):continue
                due[p][v.id]=v
                u,z=late[p,v.id]
                a=weekly[period,p,week(v.at)]
                for j,t in enumerate((1,int(v.bp>0),u,z,int(bool(v.link)))):a[j]+=t
                for kind,state in keys(v.point,v.state):
                    g=counts[p,kind,state]
                    g[0]+=1;g[1]+=u;g[2]+=z
        for r in summarize(book,strict,period,ranges):
            p,kind,state=r['方案'],r['点型'],r['行情']
            n,u,z=counts[p,kind,state]
            assert n==r['满期']
            rows.append(dict(平台=venue,**r,晚两分同截止顺向=u,晚两分等长顺向=z,
                             晚两分同截止率=ratio(u,n),晚两分等长率=ratio(z,n)))
        for p in RULES:
            d=[(x,due[C][k]) for k,x in due[p].items() if k in due[C] and x.at<due[C][k].at]
            z=[(x,y) for x,y in d if x.version==y.version and y.at<x.at+30*M]
            pair.append(dict(平台=venue,分期=period,方案=p,相对越界早=len(d),仅本方案=len(due[p].keys()-due[C].keys()),
                 仅越界=len(due[C].keys()-due[p].keys()),提前可比=len(z),同版早分钟=sum((y.at-x.at)//M for x,y in z),
                 本方案顺向=sum(x.bp>0 for x,y in z),越界顺向=sum(y.bp>0 for x,y in z),
                 越界同截止顺向=sum((x.finish-y.entry)*(1 if x.point.endswith('买') else -1)>0 for x,y in z),
                 相对越界补回=len(hits[p]-hits[C]),相对越界丢失=len(hits[C]-hits[p])))
    return rows,pair,weekly

def run(venue,cache,job,target):
    folder=job/('w1'+venue[0])
    src=job/('x1/phase' if venue=='OKX' else 'phase')/venue/'0'
    cfg=json.loads((folder/'时钟检查.json').read_bytes())
    assert all(digest(folder/k)==v for k,v in cfg['输出'].items())
    start=json.loads((job/('g2'+venue[0]+'-a')/'拟合.json').read_bytes())['起点']
    prices={}
    for coin in COINS:
        direct=files(cache,venue,coin)
        assert {p.name:digest(p) for p in direct}==cfg['分钟'][coin]
        prices[coin]=load_ticks(direct,start)[:,2:5].copy()
    target.mkdir(exist_ok=False,parents=True)
    feed,chosen=simulate(folder,prices,start,target)
    del prices
    book,strict,late,index=connect(folder,src,feed,chosen)
    write_gzip(target/'逐号分派.csv.gz',index)
    rows,pair,weekly=aggregates(venue,strict,book,late)
    baseline={(r['分期'],r['方案'],r['点型'],r['行情']):r for r in read_csv(folder/'0-分格.csv') if r['方案'] in (Q,R,C)}
    for r in rows:
        if r['方案'] in (Q,R,C):
            orig=baseline.pop((r['分期'],r['方案'],r['点型'],r['行情']))
            check(r,orig,{k:k for k in r if k not in ('平台','分期','方案','点型','行情')})
    assert not baseline
    full=[r for r in rows if r['点型']==r['行情']==BOTH]
    table(target/'分格.csv',rows)
    table(target/'配对.csv',pair)
    table(target/'主表.csv',full)
    table(target/'同周.csv',[dict(平台=venue,分期=t,方案=p,周=w,满期=n,顺向=a,迟两分同止=b,迟两分等长=c,命中=h)
        for (t,p,w),(n,a,b,c,h) in sorted(weekly.items())])
    dump(target/'检查.json',dict(版本=W2,平台=venue,输入=digest(folder/'时钟检查.json'),方向口径='次分开至30分收，迟两分同止与等长',
        训练偏移=[1,2,3,4],计分偏移=0,期限周=104,留尾分钟=480,最少有效周=52,最少训练数=1000,惩罚=.1,分钟权重=COST,
        程序=digest(Path(__file__)),输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    for r in full:
        if r['分期'] in (OLD,NEW):
            print(*[r[k] for k in ('平台','分期','方案','满期','顺向','顺向率','确认率','提前覆盖','全体平均早分钟','丢失')])
    print('W2_PASS',venue,len(rows))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('venue',choices=VENUES)
    for k in ('cache','job','target'):cli.add_argument(k,type=Path)
    run(**vars(cli.parse_args()))
