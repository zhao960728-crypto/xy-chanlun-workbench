"""仅研究用途，分年留存 OKX 公开一分钟历史。显式 --fetch 才会补齐缺页，不访问账户。"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from pathlib import Path
import gzip
from 公开历史 import get,put,stamp,ms,OKX_URL,M,digest

EDGES=('2025-01-01','2024-01-01','2023-01-01','2022-01-01','2021-01-01','2020-01-01')
STOP='2025-08-18'
COINS=('BTC','ETH')


def blocks():
    for i,start in enumerate(EDGES):
        end=EDGES[i-1] if i else STOP
        for coin in COINS:
            yield coin,start,end


def inputs(cache,coin):
    return [cache/f'{c}_1m_{a}_{b}.csv' for c,a,b in reversed(list(blocks())) if coin==c]


def page(job):
    folder,coin,lo,hi,fetch=job
    path=folder/'pages'/coin/f'{lo}-{hi}.json.gz'
    if path.is_file():
        rows=json.loads(gzip.decompress(path.read_bytes()))
    else:
        if not fetch:
            raise FileNotFoundError('缺少原始页 '+str(path))
        rows=get(OKX_URL,dict(instId=coin+'-USDT-SWAP',bar='1m',limit=300,after=hi))
    if (any(len(r)!=9 or r[8]!='1' or int(r[0])!=hi-(i+1)*M for i,r in enumerate(rows))
            or not 0<(hi-lo)//M<=len(rows)<=300):
        raise ValueError(f'未收盘或时钟错误 {coin} {lo} {hi} {len(rows)}')
    if not path.exists():
        put(path,gzip.compress(json.dumps(rows,separators=(',',':')).encode('ascii'),compresslevel=2,mtime=0))
    valid=[]
    for r in reversed(rows[:(hi-lo)//M]):
        o,h,l,c,v=map(Decimal,(*r[1:5],r[6]))
        if (not all(p.is_finite() for p in (o,h,l,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h
                or v<0 or int(r[0])%M):
            raise ValueError(f'价格或基础币量异常 {coin} {r[0]}')
        valid.append((','.join([*r[:5],r[6]])+'\n').encode('ascii'))
    return b''.join(valid)


def run(folder,fetch):
    folder.mkdir(exist_ok=True,parents=True)
    reports=[]
    with ThreadPoolExecutor(4) as pool:
        for coin,start,end in blocks():
            print(coin,start,end,'UTC',flush=True)
            path=folder/f'{coin}_1m_{start}_{end}.csv'
            stop=ms(end)
            jobs=[(folder,coin,t,min(stop,t+300*M),fetch) for t in range(ms(start),stop,300*M)]
            body=bytearray(b'open_ms,open,high,low,close,base_volume\n')
            for n in range(0,len(jobs),50):
                for data in pool.map(page,jobs[n:n+50]):
                    body.extend(data)
                if n%200==0 or n+50>=len(jobs):
                    print(coin,start,min(n+50,len(jobs)),len(jobs),'至',stamp(jobs[min(n+50,len(jobs))-1][3]),flush=True)
            assert body.count(b'\n')-1==(stop-ms(start))//M
            put(path,bytes(body))
            reports.append(dict(coin=coin,begin=start,end=end,file=path.name,
                                rows=(stop-ms(start))//M,pages=len(jobs),sha256=digest(body)))
            put(path.with_suffix('.json'),json.dumps(reports[-1],indent=2).encode('ascii'))
    manifest=dict(source=OKX_URL,bar='1m',utc=True,fields='[ts,o,h,l,c,volCcy], confirm=1',
                  symbol='BTC/ETH-USDT-SWAP',inputs=reports)
    put(folder/'分钟补取.json',(json.dumps(manifest,indent=2)+'\n').encode('ascii'))
    print(len(reports),sum(r['rows'] for r in reports),'OK')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('复算需启用断言')
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('cache',type=Path)
    cmd.add_argument('--fetch',action='store_true')
    args=cmd.parse_args()
    run(args.cache,args.fetch)
