"""T9：保持真实报出收盘不变，仅测试价位敏感性与过去训练标签的平滑。"""
from __future__ import annotations
import argparse
from pathlib import Path
from collections import defaultdict
import numpy as np
from 量价连续 import WARM,RAW,VENUES,COINS,base,minute_files,original,frame,verify_bars,load_ticks,fit_predict,dense
from 量价核算 import (Q,FORM,CUES,EXT,TURN,TYPES,END,INTERVALS,MAIN,BOTH,M,LAG,stamp,ms,ratio,zipped,write_gzip,
                  read_csv,dump,table,digest,week)
from 量价前推 import DAY,W,quarters

ENTRIES=(0,1,2,4,5)
ENDS=tuple(range(25,36))
MODES=('D2','平滑终点','T9')
CASES=tuple((x,y) for x in ENTRIES for y in ENDS)
MAINCASE=CASES.index((0,30))
LATE=CASES.index((2,32))
SAME=[CASES.index((x,x+30)) for x in ENTRIES]
SEED=59716


def labels(minutes,n):
    # 按普通收盘构造历史目标。滚动训练只提取当季开端之前成熟且隔离一日的行。
    i=5*(np.arange(WARM,n-7)+1)
    target=np.full((n-WARM,3),np.nan)
    count=len(i)
    target[:count]=0
    for j,(x,y) in enumerate(CASES):
        signed=np.sign(minutes[i+y-1,4]-minutes[i+x,1])
        target[:count,0]+=signed
        if x==0:target[:count,1]+=signed
        if j==MAINCASE:target[:count,2]=signed
    target[:count,0]/=len(CASES)
    target[:count,1]/=len(ENDS)
    return target


def fit(five,minutes,rows,v,c,s):
    t,x,k,_=dense(five,minutes)
    y=labels(minutes,len(five))
    orders=[(int(r['时刻']),int(r['方向']),int(r['记录'])) for r in rows]
    fs,stats=fit_predict(t,x,k,y,orders,v,c,s)
    result=[]
    for r in rows:
        target=fs.get((int(r['记录']),'全量价'))
        if target:
            vals,_,q,trained=target
            assert trained+LAG+DAY<q<=int(r['时刻'])
            assert abs(float(r['全量价方向'])-vals[2])<=1.1e-10
            values=[float(r['全量价方向']),vals[1],vals[0]]
        else:
            values=[None]*3;q=trained=None
            assert not r['全量价方向']
        result.append(dict(币=c,记录=r['记录'],阶段=r['阶段'],点类=r['点类'],点型=r['点型'],分支=r['分支'],
                           时刻=int(r['时刻']),季度=q,训练止=trained,**dict(zip(MODES,values))))
    return result


def grade(rows,until=END):
    groups=defaultdict(list)
    for r in rows:groups[r['阶段'],r['点类']].append(r)
    for seq in groups.values():
        seq.sort(key=lambda r:r['时刻'])
        t=np.asarray([r['时刻'] for r in seq],dtype=int)
        x=np.asarray([[r[k] for k in MODES] for r in seq],dtype=float)
        active=np.isfinite(x[:,0])
        assert np.all(np.isfinite(x)==active[:,None])
        for start,end,_ in quarters(until):
            lo=ms(str(int(stamp(start)[:4])-2)+stamp(start)[4:10])
            js=np.flatnonzero((t>=lo)&(t+DAY+LAG<start)&active)
            test=np.flatnonzero((t>=start)&(t<end))
            if not len(test):continue
            if len(js)>=60:
                assert t[js[-1]]+DAY+LAG<start
                lower,upper=np.quantile(x[js],[1/3,2/3],axis=0)
            for i in test:
                tags=['无']*3 if not active[i] or len(js)<60 else np.where(x[i]>upper,'高',np.where(x[i]<lower,'低','中'))
                seq[i].update({k+'档':z for k,z in zip(MODES,tags)})


def sensitivities(rows,minutes):
    ts=np.array([int(z['时刻']) for z in rows])
    i=(ts-int(minutes[0,0]))//M
    side=np.array([int(z['方向']) for z in rows])
    ready=i+35<=len(minutes)
    assert np.all(ready | (ts>END-LAG))
    j=i[ready]
    assert np.array_equal(minutes[j,0],ts[ready]) and np.array_equal(minutes[j+34,0]+M,ts[ready]+35*M)
    y=np.zeros((len(rows),len(CASES)),dtype=bool);v=np.zeros(len(rows))
    for k,(a,b) in enumerate(CASES):
        start=minutes[j+a,1];finish=minutes[j+b-1,4]
        move=(finish-start)*side[ready]
        y[ready,k]=move>0
        if k==MAINCASE:v[ready]=move/start*10000
    return y,v


def run(job,out,raw=RAW):
    out.mkdir(parents=True,exist_ok=False)
    allrows=[];cuts=[]
    for v in VENUES:
        for c in COINS:
            files,start=minute_files(v,c,raw)
            assert {p.name:digest(p) for p in files}==original(v)['分钟'][c]
            ticks=load_ticks(files,start)
            for s in range(5):
                g=dict(平台=v,币=c,偏移=s)
                path=base(job/'reflow',v)/str(s)/(c+'_bars.csv')
                assert digest(path)==original(v)['输入'][f'{s}/{c}_bars.csv']
                bars=frame(path);minutes=ticks[s:s+5*len(bars)]
                verify_bars(minutes,bars)
                src=[r for r in zipped(job/'relatives'/f'{v}-{s}-同类.csv.gz') if r['币']==c]
                result=fit(bars,minutes,src,v,c,s)
                grade(result)
                assert all(a['D3档']==b['D2档'] for a,b in zip(src,result,strict=True))
                if s in (0,4):
                    for stop in (ms('2024-05-19'),ms('2026-09-19')):
                        n=(stop-int(bars[0,0]))//W;stop=int(bars[n-1,0])+W
                        part=[r for r in src if int(r['时刻'])<=stop]
                        sample=fit(bars[:n],minutes[:5*n],part,v,c,s);grade(sample,stop)
                        expect=[r for r in result if r['时刻']<=stop]
                        for a,b in zip(sample,expect,strict=True):
                            for k in b:
                                if k in MODES and a[k] is not None:assert abs(b[k]-a[k])<=1.1e-10
                                else:assert a[k]==b[k]
                        cuts.append(g|dict(截止=stop,数量=len(part)))
                # 先冻结读数和分档，再对照 55 个验证价位与此前独立价格账。
                wins,points=sensitivities(src,ticks)
                bills={r['记录']:r for r in zipped(job/'samples'/f'{v}-{s}-{c}-计价.csv.gz') if r['方案'] in (Q,FORM)}
                for j,z in enumerate(result):
                    b=bills.pop(z['记录'])
                    if z['时刻']<=END-LAG:
                        assert int(b['发报'])==z['时刻'] and int(b['顺向'])==wins[j,MAINCASE] and int(b['迟两分等长'])==wins[j,LATE]
                        assert abs(points[j]-float(b['方向bp']))<1e-6
                    z.update(顺向组合=''.join('1' if a else '0' for a in wins[j]) if z['时刻']<=END-LAG else None,
                             方向bp=round(float(points[j]),10) if z['时刻']<=END-LAG else None)
                assert not bills
                path=out/f'{v}-{s}-{c}-逐次.csv.gz'
                write_gzip(path,result)
                allrows.append(g|dict(记录=len(result),有读数=sum(r['T9']!=None for r in result),文件=path.name,校验=digest(path)))
                print(v,s,c,len(result),flush=True)
            del ticks,minutes,bars
    assert sum(r['记录'] for r in allrows)==226607 and len(cuts)==16
    for file,records in [('截断',cuts),('逐次核算',allrows),('位次',[dict(序号=i+1,起分钟=x,止分钟=y) for i,(x,y) in enumerate(CASES)])]:
        table(out/(file+'.csv'),records)
    dump(out/'核验.json',dict(版本='T9',原点=226607,截断=len(cuts),程序=digest(Path(__file__)),
        文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('WINDOW_CLOCK_PASS',226607,len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--raw',type=Path,default=RAW)
    args=p.parse_args()
    run(args.job,args.out or args.job/'window9',args.raw)
