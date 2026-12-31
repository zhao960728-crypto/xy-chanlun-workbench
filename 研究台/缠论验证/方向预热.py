"""延长建模历史，保持原始缠论账本与快验机会不变。先通过方向复核再运行。"""
from __future__ import annotations
import argparse
import csv
import json
import os
from pathlib import Path

os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
from 方向统计 import ms, windows, mask, score, same, join, G, Q
from 方向复核 import frame, design_independent, train, W
from 统计 import table, first


def run(history, data, out):
    outputs=[]
    a,b=[json.loads((p/'design.json').read_bytes()) for p in [history,data]]
    assert a['venue']==b['venue'] and a['end']==b['start']
    assert a['direction']==b['direction']=='chan-price-1.0.1'
    d,_,_,methods=join(data,b)
    value=np.full(len(d.id),np.nan)
    for coin in ('BTC','ETH'):
        f=frame(data,coin,a['start'],b['end'],history=history)
        x=design_independent(f,False)
        raw,through,_,_=train(f,x,coin)
        use=np.flatnonzero((d.market==coin)&(d.quick>0))
        pos=np.searchsorted(f.at,d.at[use])
        assert (f.at[pos]==d.at[use]).all() and (through[pos]<f.at[pos]).all()
        assert np.all(f.c[pos]==d.close[use])
        value[use]=raw[pos]*d.side[use]
        del x,f,raw,through
    long=first(d,(value>0)&(d.margin>=.25))
    outputs=[]
    for name,intervals in windows(b).items():
        mature=mask(d.at,intervals)
        short=methods[G][mature[methods[G]]]
        for method,ix in [('快验',methods[Q]),('原起点',methods[G]),('延长预热',long)]:
            sel=ix[mature[ix]]
            outputs.append({'平台':b['venue'],'段':name,'方法':method,'与原起点同刻同版':len(np.intersect1d(short,sel)),
                **score(d,sel)})
    if out.exists():
        raise FileExistsError(out)
    table(out,outputs)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('history',type=Path)
    p.add_argument('data',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    if not __debug__:
        raise RuntimeError('核验禁止关闭断言')
    np.seterr(divide='ignore',invalid='ignore')
    run(args.history,args.data,args.output)
