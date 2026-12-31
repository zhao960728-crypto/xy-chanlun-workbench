"""分钟原料单独重放桌面临收分支，复算全量和切断在临收本分钟的两组片段。"""
from __future__ import annotations
import argparse
from pathlib import Path
from 量价底稿 import VENUES,COINS,RAW,END,minute_files,digest,original,dump,DLL,launch,CODE
from 量价样本 import ms,zipped,table


def run(out,raw=RAW,flow=False):
    out.mkdir(exist_ok=False,parents=True)
    logs={};cuts=[]
    for v in VENUES:
        for coin in COINS:
            paths,begin=minute_files(v,coin,raw)
            assert {f.name:digest(f) for f in paths}==original(v)['分钟'][coin]
            f=out/(v+'-'+coin+'.json')
            dump(f,[str(p.resolve()) for p in paths])
            for stage,focus,when in [('完整',0,None),('截一',0,'2024-05-20'),('截二',4,'2026-09-01')]:
                if not when:
                    end=END;shifts='01234'
                else:
                    # 完整段中挑首条临收发报作为截断位置。复跑只传给内核时间和分钟清单。
                    end=next(int(r['at']) for r in zipped(out/'完整'/v/f'{focus}-{coin}.csv.gz')
                        if int(r['at'])>=ms(when) and r['trial']=='1' and r['quick']=='0')
                    shifts='04'
                launch('close-flow-board' if flow else 'close-board',f.resolve(),coin,begin,end,shifts,(out/stage/v).resolve())
                for s in shifts:
                    name=f'{stage}/{v}/{s}-{coin}.csv.gz'
                    logs[name]=digest(out/name)
                    if flow:
                        other=name.removesuffix('.csv.gz')+'-flow.csv.gz'
                        logs[other]=digest(out/other)
                    cuts.append(dict(平台=v,币=coin,偏移=s,分段=stage,截止=end,选中=int(s==str(focus) and bool(when)),文件=name))
    table(out/'时段.csv',cuts)
    source=['临收桌面.py','CloseBoard.cs','MinuteBoard.cs','../内核/ChanCloseTrial.cs',
        '../内核/ChanAlerts.cs','../内核/基础/SignalLedger.cs']
    if flow:source+=['../内核/ChanCloseFlow.cs','../内核/ChanFlowFit.cs','../内核/ChanFlowFeatures.cs']
    dump(out/'核验.json',dict(版本='chan-close-flow-1.0' if flow else 'chan-close-1.0',文件=logs,入口=digest(DLL),
        程序={s:digest(CODE/s) for s in source}))
    print('NATIVE_CLOSE_PASS',len(logs))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--raw',type=Path,default=RAW)
    p.add_argument('--flow',action='store_true',help='同时复算临收量价同向方案')
    run(**vars(p.parse_args()))
