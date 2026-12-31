"""从上次连续五分钟底稿及独立分钟缓存，重新用桌面内核产生分型研究逐根材料。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

CODE=Path(__file__).resolve().parent
ROOT=CODE.parents[1]
DLL=CODE/'bin/Release/net8.0/XYResearch.ChanChecks.dll'
VENUES=('OKX','Binance')
COINS=('BTC','ETH')
M=60_000
W=5*M
END=1798243200000  # 2026-12-26 00:00 UTC


def digest(f):
    with f.open('rb') as fp:
        return hashlib.file_digest(fp, 'sha256').hexdigest()


def dump(f, data):
    with f.open('x',encoding='utf-8',newline='\n') as fp:
        json.dump(data,fp,ensure_ascii=False,indent=2)
        fp.write('\n')


def launch(*parts):
    subprocess.run(['dotnet',str(DLL),*map(str,parts)],check=True)


def stream(source, output, coin, end=None):
    params=[] if end is None else [end]
    launch('regime-stream',source/(coin+'_bars.csv'),output,*params)


def minutes(cache, venue, coin):
    if venue=='OKX':
        fs=sorted(f for f in (ROOT/'行情数据/OKX'/(coin+'-USDT-SWAP')/'1m').glob('*.csv')
                  if '2025-08-18'<=f.stem<'2026-12-26')
    else:
        edges=['2020-09-01','2024-01-01','2025-01-01','2025-08-18','2026-12-01','2026-12-26']
        fs=[cache/'Binance'/f'{coin}_1m_{a}_{b}.csv' for a,b in zip(edges,edges[1:])]
    if not fs or not all(f.is_file() for f in fs):
        raise FileNotFoundError('缺少分钟缓存 '+venue+' '+coin)
    return fs


def run(prior,cache,job,stages):
    if not DLL.is_file():
        raise FileNotFoundError('请先构建缠论验证 Release')
    if 'native' in stages:
        target=job/'stream'
        target.mkdir(exist_ok=False,parents=True)
        report={}
        for venue in VENUES:
            for coin in COINS:
                source=prior/('long-'+venue)
                stream(source,target/venue,coin)
                data=json.loads((target/venue/(coin+'.ready')).read_bytes())
                assert data['lastClose']==END and data['version']=='chan-1.0'
                report[venue+'-'+coin]=dict(**data,source=digest(source/(coin+'_bars.csv')),
                    outputs={f.name:digest(f) for f in sorted((target/venue).glob(coin+'*'))})
        dump(target/'连续输入.json',report)
    if 'phase' in stages:
        target=job/'phase'
        target.mkdir(exist_ok=False,parents=True)
        report={}
        for venue in VENUES:
            for coin in COINS:
                files=minutes(cache,venue,coin)
                path=target/(venue+'-'+coin+'-files.json')
                dump(path,[str(f) for f in files])
                launch('minute-buckets',path,coin,target/venue,END)
                sources={f.name:digest(f) for f in files}
                record={}
                for offset in range(5):
                    data=target/venue/str(offset)
                    stream(data,data,coin)
                    meta=json.loads((data/(coin+'.ready')).read_bytes())
                    assert meta['lastClose']==END-(5-offset)%5*M and meta['firstOpen']%W==offset*M
                    record[offset]=dict(**meta,outputs={f.name:digest(f) for f in sorted(data.glob(coin+'*'))})
                report[venue+'-'+coin]=dict(inputs=sources,offsets=record)
        dump(target/'分钟输入.json',report)


if __name__=='__main__':
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('prior',type=Path,help='上轮含 long-OKX、long-Binance 的完整复算目录')
    cmd.add_argument('cache',type=Path,help='上轮含 Binance 的公开行情缓存根目录')
    cmd.add_argument('job',type=Path,help='独立研究输出根目录，stream 或 phase 须不存在')
    cmd.add_argument('--stages',nargs='+',choices=('native','phase'),default=['native','phase'])
    args=cmd.parse_args()
    if not __debug__:
        raise RuntimeError('复算需启用断言')
    run(args.prior.resolve(),args.cache.resolve(),args.job.resolve(),args.stages)
