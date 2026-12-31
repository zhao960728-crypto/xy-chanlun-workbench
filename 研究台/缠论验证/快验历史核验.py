"""独立用整数价、已满 48 根首报和日历星期比对盘面两段 26 周。"""
import argparse
import csv
import json
import hashlib
from datetime import datetime,timezone,timedelta
from pathlib import Path
import numpy as np
from collections import defaultdict

W=300000
WEEK=7*86400000
SPAN=26*WEEK
LAG=48*W


def start(at):
    d=datetime.fromtimestamp(at/1000,timezone.utc)
    return int((d.replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=d.weekday())).timestamp())*1000


def run(prior,root):
    for name in ['OKX','Binance']:
        for coin in ['BTC','ETH']:
            raw=np.loadtxt(prior/('long-'+name)/(coin+'_bars.csv'),delimiter=',',skiprows=1,usecols=(0,1,4))
            p=np.rint(raw[:,1:]*100).astype(np.int64)
            assert np.array_equal(p/100,raw[:,1:]) and np.all(np.diff(raw[:,0])==W)
            f=root/name/(coin+'.json')
            content=f.read_bytes()
            assert content==(prior/('app-long-'+name)/f.name).read_bytes()
            log=json.loads(content)
            ctx=json.loads(f.with_name(coin+'_context.json').read_bytes())
            a=[v for v in log['notices'] if v['quick']]
            assert len(a)==len(ctx['prior']) and ctx['priorVersion']=='chan-prior-1.0'
            info={v['key']:v for v in ctx['rows']}
            outcomes={v['key']:v for v in log['outcomes']}
            assert len(info)==len(log['notices'])
            first=int(raw[0,0])
            counters=defaultdict(int)
            times=[];monday=[];types=[];extension=[];states=[];right=[];hit=[]
            for v in a:
                t=v['at']
                j=(t-first)//W-1
                assert raw[j,0]+W==t
                bg=info[v['key']]
                if j<73:
                    assert bg['z'] is None
                    zone='未预热'
                else:
                    c=p[j-73:j,1]
                    change=int(c[-1]-c[0])
                    size=int(np.square(np.diff(c)).sum())
                    zone='震荡' if not size or change**2<size else '上行' if change>0 else '下行'
                assert zone==bg['regime']
                times.append(t)
                monday.append(start(t))
                extension.append(v['extension'])
                states.append(zone)
                types.append(v['name'])
                if j+48<len(p):
                    right.append(int((p[j+6,1]-p[j+1,0])*v['side']>0))
                    o=outcomes.get(v['key'],{})
                    hit.append(int(o.get('status')=='原极值确认'))
                    if o:
                        assert t<o['at']<=t+48*W
                else:
                    right.append(-1)
                    hit.append(-1)
            clock=np.array(times)
            weeks=np.array(monday)
            shape=np.array(extension)
            signal=np.array(types)
            regime=np.array(states)
            yes=np.array(right)
            ok=np.array(hit)
            assert np.all(np.diff(clock)>=0)

            for i,(v,bg) in enumerate(zip(a,ctx['prior'])):
                assert v['key']==bg['key'] and bg['at']==v['at'] and monday[i]==bg['weekStart']<=v['at']
                counters['逐时点']+=1
                for key,end in [('earlier',monday[i]-SPAN),('later',monday[i])]:
                    lo=end-SPAN
                    if lo<first+74*W:
                        assert bg[key] is None
                        counters['不足一段']+=1
                        continue
                    x,y=np.searchsorted(clock,[lo,end-LAG],side='left')
                    counters['边界恰满剔除']+=int(y<len(clock) and clock[y]+LAG==end)
                    assert y<=i and (y==x or (weeks[x]>=lo and clock[y-1]+LAG<end))
                    sel=np.flatnonzero(shape[x:y]==shape[i])+x
                    for tag in ('branch','point','regime'):
                        if tag=='point':
                            sel=sel[signal[sel]==signal[i]]
                        elif tag=='regime':
                            sel=sel[regime[sel]==regime[i]]
                        gold=dict(total=len(sel),confirmed=int(ok[sel].sum()),favorable=int(yes[sel].sum()),
                                  weeks=len(np.unique(weeks[sel])))
                        assert gold==bg[key][tag],(name,coin,v['key'],tag,gold,bg[key][tag])
                        counters['分层']+=1
                    counters['满期段']+=1
            print(name,coin,dict(counters),hashlib.sha256(content).hexdigest()[:16],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('prior',type=Path)
    p.add_argument('root',type=Path)
    args=p.parse_args()
    if not __debug__:
        raise RuntimeError('请启用断言')
    run(args.prior,args.root)
