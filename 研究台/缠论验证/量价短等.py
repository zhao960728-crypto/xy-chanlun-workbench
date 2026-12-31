"""D2 延后 1/2 个实际收盘分钟。以短等为独立时钟，触价封锁，重新达标才允许重报。"""
from __future__ import annotations
import argparse
from collections import Counter
from pathlib import Path
from 量价样本 import (M,W,LAG,END,VENUES,COINS,Q,FORM,CUES,EXT,TURN,State,price,outcomes,cue,Route,
               base,minute_files,original,load_ticks,frame,read_csv,bill,ms,zipped,write_gzip,digest,dump,table,RAW)

ONE='等一分'
TWO='等两分'


def clocks(folder,bars,tick,sym):
    start=int(tick[0,0]);final=int(tick[-1,0])+M
    assert int(bars[-1,0])+W<=final<int(bars[-1,0])+2*W
    open_items={};emitted={};origins={}
    for row in read_csv(folder/(sym+'.csv')):
        t=int(row['at'])
        if t>final:break
        k=row['id'],int(row['follow'])
        if row['firstQuick']=='1':
            assert k not in origins
            b=cue(sym,bars,row,EXT if row['selected']=='1' else TURN)
            origins[k]=b
            j=(t-start)//M
            # 此处只读先后收盘的两根分钟。触及极值后停止分钟提示，必须由完整主钟核验。
            for delay,p in ((1,ONE),(2,TWO)):
                if j+delay>len(tick):break
                u=tick[j+delay-1]
                assert int(u[0])+M==t+delay*M
                if b.side*(float(u[3 if b.side>0 else 2])-b.price)<=0:
                    open_items[k]=Route.launch(b,row)
                    break
                emitted[k,p]=State(delay,b,t+delay*M,'已收分钟',None)
        elif k in open_items:
            rt=open_items[k]
            if t>rt.base.at+LAG:
                del open_items[k]
                continue
            rt.see(row)
            if rt.active or row['quick']=='1':
                c=cue(sym,bars,row,rt.base.branch)
                for p in (ONE,TWO):
                    if (k,p) not in emitted:
                        emitted[k,p]=State((t-rt.base.at)//M,c,t,'恢复有效' if rt.active else '重新达标',None)
                del open_items[k]
    return origins,emitted


def compare(folder,five,tick,coin,signals,stop):
    n=(stop-int(tick[0,0]))//M
    end=int(tick[n-1,0])+M
    seq=clocks(folder,five[:n//5],tick[:n],coin)
    assert seq[0]=={k:v for k,v in signals[0].items() if v.at<=end}
    assert seq[1]=={k:v for k,v in signals[1].items() if v.when<=end}
    return dict(截止=end,首报=len(seq[0]),延后=len(seq[1]))


def rows(folder,signals,coin,tick,source):
    originals,later=signals
    stop=int(tick[-1,0])+M
    records=outcomes(folder,coin,stop)
    keys={(r['编号'],int(r['跟随'])):r for r in zipped(source) if r['阶段']==CUES}
    assert originals.keys()==keys.keys()
    for key,e in originals.items():
        row=keys[key]
        assert e.at==int(row['时刻']) and e.version==int(row['版本']) and e.extreme==int(row['极值时'])
        q=bill(e.at,e.side,tick)
        for p in (ONE,TWO):
            z=later.get((key,p))
            if z is None:continue
            b=z.origin
            lag=(z.when-e.at)//M
            assert 0<lag<=240
            x=price(z,tick,records,e.at).mark
            actual=bill(z.when,b.side,tick)
            same=(int(b.side*(q['终点']-actual['次开'])>0) if lag<30 else 0) if actual else None
            yield dict(记录=row['记录'],方案=p,发报=z.when,主钟=b.at,版本=b.version,极值时=b.extreme,
                       极值价=b.price,动作=z.action,处置=x.outcome,处置时=x.resolution,提前=x.lead,多等=lag,同止=same,**actual)


def run(job,samples,out,raw=RAW,offsets=range(5),venues=VENUES):
    out.mkdir(exist_ok=False,parents=True)
    cuts=[];verify=[];outputs={}
    for venue in venues:
        spec=original(venue)
        for coin in COINS:
            seq,start=minute_files(venue,coin,raw)
            assert {p.name:digest(p) for p in seq}==spec['分钟'][coin]
            rawtick=load_ticks(seq,start)
            for offset in offsets:
                folder=base(job,venue)/str(offset)
                for suffix in ('_bars.csv','.csv','_outcomes.csv'):
                    name=coin+suffix
                    assert digest(folder/name)==spec['输入'][str(offset)+'/'+name]
                bars=frame(folder/(coin+'_bars.csv'))
                tick=rawtick[offset:offset+5*len(bars)]
                signals=clocks(folder,bars,tick,coin)
                label=dict(平台=venue,币=coin,偏移=offset)
                if offset in (0,4):
                    for bound in (ms('2023-01-01'),ms('2026-09-01')):
                        k=next(x for x in signals[0].values() if x.at>bound)
                        for lag in (0,1,2):
                            cuts.append({**label,**compare(folder,bars,tick,coin,signals,k.at+lag*M)})
                tag=f'{venue}-{offset}-{coin}'
                results=list(rows(folder,signals,coin,tick,samples/(tag+'-特征.csv.gz')))
                assert len(results)==len(signals[1])
                f=out/(tag+'.csv.gz')
                write_gzip(f,results)
                outputs[f.name]=digest(f)
                cnt=Counter(d['动作'] for d in results)
                verify.append(dict(**label,原快验=len(signals[0]),等分记录=len(results),触价后复核=cnt['恢复有效'],
                                   重达标=cnt['重新达标'],未发=2*len(signals[0])-len(results)))
                print(tag,len(results),cnt,flush=True)
                del tick,bars,results,signals
            del rawtick
    table(out/'短等截断.csv',cuts)
    table(out/'短等核对.csv',verify)
    dump(out/'短等验收.json',dict(版本='D2',截断=len(cuts),程序=digest(Path(__file__)),发报=outputs))
    print('PASS',len(cuts),len(verify))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('job','samples','out'):cli.add_argument(name,type=Path)
    cli.add_argument('--raw',type=Path,default=RAW)
    cli.add_argument('--offsets',nargs='+',type=int,choices=range(5),default=list(range(5)))
    cli.add_argument('--venues',nargs='+',choices=VENUES,default=VENUES)
    run(**vars(cli.parse_args()))
