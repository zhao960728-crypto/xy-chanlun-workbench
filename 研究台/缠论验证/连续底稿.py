"""把已验过的同市场五分钟段连接起来，供 direction-board 从第一根重新计算全部结构。"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

PARTS={'OKX':['stressO','realO','decO'],'Binance':['realB','decB']}


def join(work,venue,dst):
    spec=[(work/folder,json.loads((work/folder/'design.json').read_bytes())) for folder in PARTS[venue]]
    assert all(r['direction']=='chan-price-1.0.1' and r['venue']==venue and r['tf']==5 for _,r in spec)
    assert all(prev['end']==now['start'] for (_,prev),(_,now) in zip(spec,spec[1:]))
    dst.mkdir(parents=True,exist_ok=False)
    inputs=[]
    for market in ('BTC','ETH'):
        name=market+'_bars.csv'
        target=dst/name
        with target.open('xb') as out:
            header=b'open_ms,open,high,low,close,base_volume'
            out.write(header+b'\n')
            for folder,cfg in spec:
                digest=hashlib.sha256()
                t=cfg['start']
                with (folder/name).open('rb') as fp:
                    line=next(fp)
                    assert line.strip()==header
                    digest.update(line)
                    for line in fp:
                        assert int(line.split(b',',1)[0])==t
                        t+=300000
                        out.write(line)
                        digest.update(line)
                assert t==cfg['end']
                inputs.append(dict(market=market,part=folder.name,sha256=digest.hexdigest(),
                                   start=cfg['start'],end=t,count=(t-cfg['start'])//300000))
    data=dict(venue=venue,mode='continuous',start=spec[0][1]['start'],end=spec[-1][1]['end'],inputs=inputs,
              tf=5,direction='chan-price-1.0.1',version='chan-1.0',horizon=48)
    (dst/'design.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    print(venue,sum(r['count'] for r in inputs),'连续聚合柱')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work',type=Path)
    parser.add_argument('venue',choices=PARTS)
    parser.add_argument('dst',type=Path)
    args=parser.parse_args()
    if not __debug__:
        raise RuntimeError('请启用断言')
    join(args.work,args.venue,args.dst)
