"""仅用可核验的原始价量，重建连续五分钟与对照账本，不重建策略研究的其他临时文件。"""
import argparse,json
from pathlib import Path
from 复算方向 import RUNS,RANGES,REPO,DLL,run,sha
from 追加回放 import EARLY,DAY26,source,prepare
from 连续底稿 import join
from 分型底稿 import dump

HIST=REPO/'研究输出/20261227_缠论方向验证'
NOW=REPO/'研究输出/20261227_缠论分型与行情'


def load(p):
    return json.loads(p.read_bytes())


def verify(inputs,venue):
    dates=RANGES[venue]
    for a,b in zip(dates,dates[1:]):
        path=inputs/'source'/venue/f'manifest_{a}_{b}.json'
        info=load(path)
        assert info==load(HIST/'输入清单'/venue/path.name)
        for r in info['inputs']:
            assert not r['gaps'] and sha(path.parent/r['file'])==r['sha256'].lower()
            yield r['file'],r['sha256']


def rebuild(inputs,folder,stages):
    job=folder/'final-2112'
    extra=folder/'add12-final'
    src=inputs/'source'
    ref=NOW/'主结果/输入与训练'
    job.mkdir(exist_ok=True,parents=True)
    stages=tuple(dict.fromkeys(stages))
    for stage in stages:
        evidence={}
        tag=folder/('核验-'+stage+'.json')
        if tag.exists():raise FileExistsError('请使用未运行的阶段或另指定新目录')
        if stage=='extra':
            extra.mkdir(exist_ok=False,parents=True)
            output=extra/'表格'
            output.mkdir()
            proof=[]
            original=load(ref/'extra/追查.json')
            for v,name,span,prior in [('Binance','earlyB',EARLY,None),('OKX','dailyO',DAY26,'realL')]:
                meta=source(inputs/'extra-source',v,span,False,output)
                manifest=v+'_manifest_'+'_'.join(span)+'.json'
                assert meta==load(HIST/'补充复核/追加时间段'/manifest)
                prepare(job,inputs/'extra-source',extra,v,name,meta,prior,proof)
                for c in ('BTC','ETH'):
                    for key,path in [('输入',extra/name/(c+'_bars.csv')),('收盘底稿',extra/('app-'+name)/(c+'.json'))]:
                        ch=sha(path)
                        assert ch==original[v+c][key],(v,c,key,ch)
                        evidence[v+c+key]=ch
        else:
            if stage in RANGES:
                evidence.update(dict(verify(inputs,stage)))
            for name,_,end,v in RUNS:
                if v!=stage:continue
                bars=job/name
                cache=REPO/'行情数据' if v=='仓库' else src/v
                run('dotnet',DLL,'direction-bars',end,cache,bars)
                run('dotnet',DLL,'direction-board',bars,job/('app-'+name))
            if stage in RANGES:
                target=job/('long-'+stage)
                join(job,stage,target)
                first=load(ref/'stream/连续输入.json')
                for c in ('BTC','ETH'):
                    ch=sha(target/(c+'_bars.csv'))
                    assert ch==first[stage+'-'+c]['source'],(stage,c,ch)
                    evidence[stage+c+'连续输入']=ch
                full=job/('app-long-'+stage)
                run('dotnet',DLL,'direction-board',target,full)
                for c in ('BTC','ETH'):
                    h=sha(full/(c+'.json'))
                    assert h==load(ref/'既有账本.json')[stage][c]
                    evidence[stage+c+'连续账本']=h
        dump(tag,dict(重建程序=sha(Path(__file__)),阶段=stage,核对=evidence))
        print(stage,'已检验',len(evidence),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=lambda x:Path(x).resolve(),help='含 source、extra-source 的本轮缓存目录')
    p.add_argument('folder',type=lambda x:Path(x).resolve(),help='新的重建目录')
    p.add_argument('--stages',nargs='+',choices=['仓库','OKX','Binance','extra'],default=['仓库','OKX','Binance','extra'])
    rebuild(**vars(p.parse_args()))
