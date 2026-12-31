"""D3 的同批价格路径。仅在发报与分档冻结后核对，未满原 48 根者不入统计。"""
from __future__ import annotations
from pathlib import Path
from collections import defaultdict
import argparse,json
import numpy as np
from 量价底稿 import base,COINS,W,digest,dump
from 量价样本 import frame
from 量价核算 import VENUES,LAG,INTERVALS,MAIN,CUES,FORM,Q,HIT,EXT,TURN,TYPES,week,ratio,zipped,read_csv,table

SEED=213060
TAGS={'上档':'高','中档':'中','下档':'低','未分档':'无'}


def ledger(job,venue,shift,coin):
    src=job/'samples'
    hist=job/'flowfull'
    files=json.loads((hist/'校验.json').read_bytes())['输出']
    name=f'完整/{venue}/{shift}-{coin}.csv.gz'
    assert digest(hist/name)==files[name]
    prices=frame(base(job/'reflow',venue)/str(shift)/(coin+'_bars.csv'))
    ref=next(r for r in read_csv(src/'全量核对.csv') if r['平台']==venue and r['币']==coin and int(r['偏移'])==shift)
    def data(field):
        f=src/f'{venue}-{shift}-{coin}-{field}.csv.gz'
        assert digest(f)==ref[field]
        return zipped(f)
    records={(int(r['时刻']),r['编号'],int(r['跟随']),int(r['阶段']==FORM)):r for r in data('特征')}
    billing={r['记录']:r for r in data('计价') if r['方案'] in (Q,FORM)}
    items=[]
    for d in zipped(hist/name):
        t=int(d['at'])
        r=records.pop((t,d['id'],int(d['follow']),int(d['formal'])))
        b=billing.pop(r['记录'])
        i=(t-int(prices[0,0]))//W-1
        assert prices[i,0]+W==t==int(b['发报']) and float(r['收盘'])==prices[i,4]
        assert r['版本']==d['version']==b['版本'] and r['极值时']==d['extreme']==b['极值时']
        assert float(r['极值价'])==float(d['price'])==float(b['极值价'])
        assert r['方向']==d['side'] and (r['阶段']==FORM)==(b['方案']==FORM)
        if i+6<len(prices):
            assert float(b['次开'])==prices[i+1,1] and float(b['终点'])==prices[i+6,4]
            assert int(b['顺向'])==int((prices[i+6,4]-prices[i+1,1])*int(r['方向'])>0)
        items.append((i,r,d,b))
    assert not records and not billing
    return prices,items


def paths(job,venue,shift):
    meta=[]
    legs=[]
    total=0
    for coin in COINS:
        bars,rows=ledger(job,venue,shift,coin)
        total+=len(rows)
        for i,r,d,b in rows:
            if i+12>=len(bars):continue
            first=bars[i+1,1]
            sign=int(d['side'])
            move=(bars[i+1:i+13,4]-first)*sign/first*1e4
            after=(bars[i+6,4]-bars[i+2,1])*sign/first*1e4
            meta.append((int(d['at']),r['阶段'],r['点类'],r['分支'],TAGS[d['peer']]))
            legs.append(np.r_[move,after])
        del bars,rows
    t=np.fromiter((v[0] for v in meta),dtype=np.int64)
    return t,*[np.array(s) for s in list(zip(*meta))[1:]],np.array(legs),total


def matrix(t,m,high,low,seed):
    hits=m>0
    short=(m[:,5]-m[:,0])[:,None]>0
    labels=np.column_stack((hits,short))
    def sums(mask):return np.column_stack((mask,labels*mask[:,None])).astype('float64')
    signals=np.column_stack((sums(high),sums(low)))
    w=week(t);g=w-w.min()
    a=np.zeros((g.max()+1,signals.shape[1]))
    np.add.at(a,g,signals)
    def effect(x):
        h,l=np.hsplit(x,2)
        good=(h[:,0]>0)&(l[:,0]>0)
        return (h[good,1:]/h[good,:1]-l[good,1:]/l[good,:1])*100
    full=effect(signals.sum(0,keepdims=True))
    if len(full)==0:return []
    result=[(v,None,None) for v in full[0]]
    if seed is not None:
        b=np.random.default_rng(seed).multinomial(len(a),np.ones(len(a))/len(a),size=5000)@a
        u=effect(b)
        if len(u)>=4750:
            l,h=np.quantile(u,[.025,.975],axis=0)
            result=list(zip(full[0],l,h))
    return result


def report(job,out):
    out.mkdir(exist_ok=False,parents=True)
    target={}
    for r in read_csv(job/'relatives'/'分档对照.csv'):
        if r['模型']!='D3' or r['分组'] not in ('全部',*TYPES,EXT,TURN) or r['分期'] not in MAIN:continue
        key=(r['平台'],int(r['偏移']),r['分期'],r['阶段'],r['分组'],r['档'])
        target[key]=(int(r['分档数']),int(r['顺向']))
    cells=len(target)
    data=[];gaps=[];parts=[];n=0
    def rnd(x):return round(float(x),6) if x is not None else None
    for venue in VENUES:
        for shift in range(5):
            when,stages,kinds,branches,rank,vals,total=paths(job,venue,shift)
            n+=total
            for period in MAIN:
                lo,hi=INTERVALS[period]
                mask=(when>=lo)&(when<=hi-LAG)
                for stage in (CUES,FORM):
                    panel=mask&(stages==stage)
                    for group in (('全部',*TYPES,EXT,TURN) if stage==CUES else ('全部',*TYPES)):
                        idx=panel if group=='全部' else panel&((kinds==group)|(branches==group))
                        t=when[idx];v=vals[idx];bands=rank[idx]
                        basefields=dict(平台=venue,偏移=shift,分期=period,阶段=stage,分组=group)
                        h=bands=='高';l=bands=='低'
                        # 各点型同段的抽样位置按时间重采。无需假定两所或相位相互独立。
                        series=matrix(t,v,h,l,None if shift else SEED)
                        for j,(gap,lb,ub) in enumerate(series):
                            gaps.append(dict(**basefields,起算='次开' if j<12 else ('五分后开' if j==12 else '五分收'),
                                分钟=(j+1)*5 if j<12 else 30,上数=int(h.sum()),下数=int(l.sum()),高减低=rnd(gap),
                                周下界=rnd(lb),周上界=rnd(ub)))
                        for name in ('全部','高','中','低','无'):
                            m=v if name=='全部' else v[bands==name]
                            if not len(m):continue
                            key=venue,shift,period,stage,group,name
                            num=len(m)
                            res=m>0
                            if name!='全部':assert target.pop(key)==(num,int(res[:,5].sum())),key
                            anchor=dict(**basefields,档=name,样本=num)
                            for j in range(12):
                                good=int(res[:,j].sum())
                                data.append(dict(**anchor,分钟=5*(j+1),顺向=good,顺向率=ratio(good,num),
                                    方向均值bp=rnd(m[:,j].mean()),方向中位bp=rnd(np.median(m[:,j]))))
                            first=res[:,0];six=res[:,5]
                            later=m[:,5]-m[:,0]
                            assert abs(m[:,5].mean()-m[:,0].mean()-later.mean())<1e-9
                            parts.append(dict(**anchor,五分顺=int(first.sum()),三十分顺=int(six.sum()),
                                先顺仍顺=int((first&six).sum()),先顺后未顺=int((first&~six).sum()),
                                先未顺后顺=int((~first&six).sum()),两次均未顺=int((~first&~six).sum()),
                                首五分率=ratio(first.sum(),num),三十分率=ratio(six.sum(),num),
                                首收至三十分率=ratio((later>0).sum(),num),五分后开至三十分率=ratio(res[:,12].sum(),num),
                                五分bp=rnd(m[:,0].mean()),后段bp=rnd(later.mean()),全段bp=rnd(m[:,5].mean())))
            print(venue,shift,total,flush=True)
    assert not target and n==226607,(list(target)[:5],n)
    for tag,items in (('逐根路径',data),('上减下',gaps),('首尾拆解',parts)):
        table(out/(tag+'.csv'),items)
        table(out/(tag+'主钟.csv'),[r for r in items if not r['偏移'] and r['分组']=='全部' and
                                  (tag!='逐根路径' or r['分钟'] in (5,30,60))])
    dump(out/'核验.json',dict(读数=n,分档复核=cells,周重抽=5000,种子=SEED,程序=digest(Path(__file__)),
        文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('PASS',n,cells,len(data),len(gaps),len(parts),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('job',type=Path)
    cli.add_argument('--out',type=Path)
    args=cli.parse_args()
    report(args.job,args.out or args.job/'pathstudy')
