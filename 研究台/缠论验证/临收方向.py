"""D8。第一条安全临收可见时判断，拒绝只恢复原快验，绝不改写它。"""
from __future__ import annotations
import argparse,json
from pathlib import Path
import numpy as np
from 量价连续 import (base,frame,original,load_ticks,minute_files,verify_bars,RAW,W,M,DAY,LAG,END,COINS,VENUES,
                       zipped,write_gzip,digest,table,dump,ms,stamp,predict)
Q='原快验'
S='余量'
D='D8'
N='余量其余'
P='五分正'
PLANS=(Q,S,D,N,P)
ADD='分型补报'


def read(folder,v,s,c,key):
    return zipped(folder/f'{v}-{s}-{c}-{key}.csv.gz')


def seq(folder,v,s,c):
    # 只读取当时冻结的首报，无任何价格处理、处置或正式点。
    last=-1
    for r in read(folder,v,s,c,'首报'):
        e=int(r['方案位'])
        t=int(r['时间'])
        assert t>=last
        last=t
        new=r['动作']==ADD
        assert new==(int(r['主收盘'])+4*M==t)
        if (e&4 if new else e&1):
            assert new!=bool(e&1)
            yield r


def inputs(folder,v,s,c):
    k=0
    for r in seq(folder,v,s,c):
        if r['动作']!=ADD:continue
        yield dict(币=c,记录=k,时刻=r['时间'],阶段='临收',方向=1 if r['点型'].endswith('买') else -1,
                   点型=r['点型'],分支=ADD,序号=r['序号'],编号=r['编号'],版本=r['版本'],跟随=r['跟随'],收盘=r['收盘'])
        k+=1


def project(job,folder,v,s,c,ticks,out,cuts):
    # 临收 t+4 的末分钟恰好是相位 s+4 的完整五分柱收盘。较高周期按该相位对齐。
    offset=(s+4)%5
    path=base(job/'reflow',v)/str(offset)/(c+'_bars.csv')
    assert digest(path)==original(v)['输入'][f'{offset}/{c}_bars.csv']
    bars=frame(path)
    minute=ticks[offset:offset+5*len(bars)]
    verify_bars(minute,bars)
    rows=list(inputs(folder,v,s,c))
    for r in rows:
        t=int(r['时刻'])
        i=(t-int(bars[0,0]))//W-1
        assert 0<=i<len(bars) and int(bars[i,0])+W==t and float(r['收盘'])==bars[i,4]
    pred,stat=predict(bars,minute,rows,v,c,offset)
    for limit in ([ms('2024-05-07'),ms('2026-10-19')] if s in (0,4) else []):
        take=[r for r in rows if int(r['时刻'])<=limit]
        # 直接在该阶段最后一条临收时点截断，下一分钟不可见。
        stop=int(take[-1]['时刻']);n=(stop-int(bars[0,0]))//W
        assert int(minute[5*n-1,0])+M==stop
        reduced,_=predict(bars[:n],minute[:n*5],take,v,c,offset)
        diff=0.
        for a,b in zip(reduced,pred[:len(take)],strict=True):
            for k in a:
                if k.endswith(('一分','两分','方向')) and a[k] is not None:
                    diff=max(diff,abs(a[k]-b[k]))
                    assert np.sign(a[k])==np.sign(b[k])
                else:assert a[k]==b[k]
        assert diff<=1.1e-10
        cuts.append(dict(平台=v,币=c,主偏移=s,量价偏移=offset,截断=stop,数量=len(take),误差=diff))
    scores={}
    for r,z in zip(rows,pred,strict=True):
        assert int(r['记录'])==int(z['记录']) and r['时刻']==z['时刻']
        val=z['全量价方向'];five=z['五分价格方向']
        when=z['全量价训练止']
        if val is not None:assert when+LAG+DAY<int(r['时刻'])
        scores[r['序号']]=dict(全量价=val,五分=five,训练止=when,量价偏移=offset)
    assert len(scores)==len(rows)
    return scores,stat


def dispatch(folder,v,s,c,scores,stop=END):
    locked=set()
    for r in seq(folder,v,s,c):
        if int(r['时间'])>stop:break
        new=r['动作']==ADD
        z=scores[r['序号']] if new else dict(全量价=None,五分=None,训练止=None,量价偏移=None)
        decisions={Q:False,S:True,D:(z['全量价'] or 0)>0,N:(z['全量价'] or 0)<=0,P:(z['五分'] or 0)>0}
        assert not new or decisions[D]!=decisions[N]
        result={}
        for p in PLANS:
            key=p,r['编号'],r['跟随']
            if new:assert key not in locked
            active=key not in locked and (not new or decisions[p])
            result[p]=int(active)
            if active:locked.add(key)
        yield {k:r[k] for k in ('币','序号','编号','跟随','版本','极值时','极值价','点型','动作','主收盘','时间','收盘')}|z|result


def run(job,folder,out,raw=RAW):
    out.mkdir(exist_ok=False,parents=True)
    counts=[];files=[];cuts=[];windows=[]
    for v in VENUES:
        for c in COINS:
            paths,start=minute_files(v,c,raw)
            assert {p.name:digest(p) for p in paths}==original(v)['分钟'][c]
            ticks=load_ticks(paths,start)
            for s in range(5):
                scores,stat=project(job,folder,v,s,c,ticks,out,cuts)
                plan=list(dispatch(folder,v,s,c,scores))
                windows.extend(dict(主偏移=s,**r) for r in stat if r['模型']!='逆冲力')
                for cut in (ms('2024-05-07'),ms('2026-10-19')):
                    past={r['序号']:scores[r['序号']] for r in plan if r['动作']==ADD and int(r['时间'])<=cut}
                    assert list(dispatch(folder,v,s,c,past,cut))==[r for r in plan if int(r['时间'])<=cut]
                path=out/f'{v}-{s}-{c}-发报.csv.gz'
                write_gzip(path,plan)
                q=sum(r[Q] for r in plan)
                assert q+len(scores)==len(plan)
                counts.append(dict(平台=v,币=c,偏移=s,快验=q,安全试算=len(scores),D8=sum(r[D] for r in plan if r['动作']==ADD),
                    五分=sum(r[P] for r in plan if r['动作']==ADD),文件=path.name,指纹=digest(path),
                    原时钟指纹=digest(folder/f'{v}-{s}-{c}-首报.csv.gz')))
                print(v,c,s,q,len(scores),counts[-1][D],flush=True)
            del ticks
    n=sum(r['快验'] for r in counts);m=sum(r['安全试算'] for r in counts)
    assert n==109996 and m==4467 and len(cuts)==16
    for name,r in [('汇总',counts),('训练',windows),('物理截断',cuts)]:
        table(out/(name+'.csv'),r)
    dump(out/'发报核对.json',dict(方案='D8',快验=n,临收=m,分数截断=len(cuts),时钟截断=40,程序=digest(Path(__file__)),
        输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('D8_CLOCK_PASS',n,m,len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path)
    p.add_argument('--folder',type=Path,help='L4 冻结时钟 clock 目录')
    p.add_argument('--raw',type=Path,default=RAW)
    p.add_argument('--out',type=Path)
    a=p.parse_args()
    run(a.job,a.folder or a.job/'lastminute/回放/clock',a.out or a.job/'nearclose',a.raw)
