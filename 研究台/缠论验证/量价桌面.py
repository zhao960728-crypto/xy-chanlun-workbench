"""从分钟独立调用桌面内核。五个起点的全量和两个中段截断分别留存，禁止从外部传入信号或分档。"""
from __future__ import annotations
import argparse
from pathlib import Path
from 量价底稿 import VENUES,COINS,RAW,END,minute_files,digest,original,dump,DLL,launch,CODE
from 分型样本 import ms

CLOCKS={'完整':(END,'01234'),'截一':(ms('2024-05-16 03:20'),'04'),'截二':(ms('2026-09-01 00:05'),'04')}


def run(out,raw=RAW):
    out.mkdir(exist_ok=False,parents=True)
    logs={}
    for venue in VENUES:
        ref=original(venue)
        for coin in COINS:
            paths,begin=minute_files(venue,coin,raw)
            assert {f.name:digest(f) for f in paths}==ref['分钟'][coin]
            f=out/(venue+'-'+coin+'.json')
            dump(f,[str(x.resolve()) for x in paths])
            for label,(end,shifts) in CLOCKS.items():
                launch('flow-board',f.resolve(),coin,begin,end,shifts,(out/label/venue).resolve())
                for s in shifts:
                    name=f'{label}/{venue}/{s}-{coin}.csv.gz'
                    logs[name]=digest(out/name)
    dump(out/'校验.json',dict(版本='chan-flow-1.0',输出=logs,
        程序={s:digest(CODE/s) for s in ('量价桌面.py','FlowBoard.cs','MinuteBoard.cs','../内核/ChanFlow.cs',
        '../内核/ChanFlowFeatures.cs','../内核/ChanFlowFit.cs','../内核/MarketSeries.cs')}))
    print('FLOW PASS',len(logs))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    cli.add_argument('--raw',type=Path,default=RAW)
    run(**vars(cli.parse_args()))
