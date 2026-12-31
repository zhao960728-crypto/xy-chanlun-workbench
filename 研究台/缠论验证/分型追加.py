"""按原收盘时钟重建早期币安、12 月 26 日 OKX 的原相位。"""
import argparse
import json
from pathlib import Path
from 分型底稿 import stream,VENUES,COINS,digest,dump
from 分型样本 import load_coin,include,summary,ms,table,TURN,EXT,FORMAL,QUICK,POINTS,TYPES,BOTH,ratio

def run(prior,job):
    job.mkdir(parents=True,exist_ok=False)
    data=[]
    index={}
    for venue in VENUES:
        report=job/venue
        report.mkdir()
        early,strict=[],[]
        alias='earlyB' if venue=='Binance' else 'dailyO'
        src=prior/alias
        (report/'prices.txt').write_text(str(src.resolve()),'utf-8')
        l,h=('2020-01-01','2020-09-01') if venue=='Binance' else ('2026-12-26','2026-12-27')
        period=[(ms(l),ms(h))]
        for coin in COINS:
            stream(src,report,coin)
            d=json.loads((report/(coin+'.ready')).read_bytes())
            assert d['lastClose']==ms(h)
            cache=prior/('app-'+alias)/(coin+'.json')
            q,s=load_coin(report,src,coin,cache)
            early.extend(q)
            strict.extend(s)
            index[venue+coin]=dict(输入=digest(src/(coin+'_bars.csv')),收盘底稿=digest(cache),**d,
                                 结果={p.name:digest(p) for p in sorted(report.glob(coin+'*'))})
        for tag in (QUICK,TURN,EXT,FORMAL):
            for group in (BOTH,)+COINS+TYPES+POINTS:
                rows=[x for x in (strict if tag==FORMAL else early) if tag in (QUICK,x.cue.branch) and group in x.cue.group]
                actual=[x.cue.key_at for x in include(strict,period) if group in x.cue.group]
                covered=[x for x in include(rows,period) if x.hit and x.link in actual]
                data.append(dict(平台=venue,开始=l,截止前=h,分组=group,阶段=tag,**summary(include(rows,period,True),tag==FORMAL),
                                 正式数=len(actual),已提前=len(covered) if tag!=FORMAL else None,
                                 覆盖率=ratio(len(covered),len(actual)) if tag!=FORMAL else None))
    table(job/'边界明细.csv',data)
    dump(job/'追查.json',index)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('prior',type=Path)
    p.add_argument('job',type=Path)
    args=p.parse_args()
    run(args.prior,args.job)
