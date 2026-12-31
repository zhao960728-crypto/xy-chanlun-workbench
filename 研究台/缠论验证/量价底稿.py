"""从本地分钟独立聚合各相位，用盘面内核逐柱重算。逐文件比对历史签名，不改源数据。"""
from __future__ import annotations
import argparse,json
from pathlib import Path
from 分型底稿 import CODE,ROOT,DLL,M,W,END,VENUES,COINS,digest,dump,launch,stream
from 分钟估计 import files

SOURCE=ROOT/'研究输出/20261227_缠论分型与行情'
KNOWN=SOURCE/'主结果/错开起点'
RAW=SOURCE/'复算输入'


def minute_files(venue,coin,raw=RAW):
    from 分型样本 import ms
    source=raw/('public-okx-1m' if venue=='OKX' else 'source')
    start=ms('2020-01-01' if venue=='OKX' else '2020-09-01')
    return files(source,venue,coin),start


def base(job,venue):
    return job/('x1/phase' if venue=='OKX' else 'phase')/venue


def original(venue):
    ref=json.loads((KNOWN/venue/'时钟检查.json').read_bytes())
    assert ref['平台']==venue and ref['版本']=='W1'
    return ref


def run(target,raw=RAW):
    if not DLL.is_file():raise FileNotFoundError('请先构建缠论验证 Release')
    target=target.resolve()
    target.mkdir(exist_ok=False,parents=True)
    ledger=[]
    for venue in VENUES:
        part=base(target,venue)
        part.mkdir(parents=True)
        spec=original(venue)
        for coin in COINS:
            seq,start=minute_files(venue,coin,raw)
            assert {f.name:digest(f) for f in seq}==spec['分钟'][coin]
            path=part/(coin+'.json')
            dump(path,[str(p.resolve()) for p in seq])
            launch('minute-buckets',path,coin,part,END)
            for shift in range(5):
                home=part/str(shift)
                stream(home,home,coin)
                meta=json.loads((home/(coin+'.ready')).read_bytes())
                assert (meta['version'],meta['firstOpen'],meta['lastClose'])==('chan-1.0',start+shift*M,END-(5-shift)%5*M)
                assert meta['bars']*W==meta['lastClose']-meta['firstOpen']
                hashes={coin+suffix:digest(home/(coin+suffix))
                        for suffix in ('_bars.csv','.csv','_outcomes.csv','_formal.csv')}
                assert all(spec['输入'][str(shift)+'/'+k]==v for k,v in hashes.items())
                ledger.append(dict(平台=venue,币=coin,偏移=shift,分钟文件=len(seq),分钟=(END-start)//M,
                                   **meta,输出=hashes))
                print(venue,coin,shift,'五分钟',meta['bars'],'候选',meta['count'],'快验',meta['quick'],
                      '正式',meta['formal'],'四项哈希一致',flush=True)
    summary=dict(版本='MVS1',原始分钟=sum(r['分钟'] for r in ledger if not r['偏移']),
                 主起点五分=sum(r['bars'] for r in ledger if not r['偏移']),
                 五起点总柱=sum(r['bars'] for r in ledger),候选=sum(r['count'] for r in ledger),
                 原快验=sum(r['quick'] for r in ledger),正式=sum(r['formal'] for r in ledger))
    dump(target/'逐根核对.json',dict(**summary,还原=ledger,
        参考={v:digest(KNOWN/v/'时钟检查.json') for v in VENUES},
        程序={n:digest(CODE/n) for n in ('量价底稿.py','MinuteBuckets.cs','RegimeReplay.cs','../内核/ChanAlerts.cs')}))
    print('PASS',summary)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需要启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('target',type=Path)
    cli.add_argument('--raw',type=Path,default=RAW)
    run(**vars(cli.parse_args()))
