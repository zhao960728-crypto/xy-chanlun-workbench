"""H11 因果对照。每个已见半小时最多一组证据，成熟后按自然日汇入。"""
from __future__ import annotations
import math
from collections import defaultdict
from 近期窗口 import (points,Path,np,argparse,INTERVALS,END,DAY,LAG,FORM,CUES,TURN,EXT,VENUES,COINS,
                   MAINCASE,digest,write_gzip,table,dump,stamp,week)
from 取价敏感 import ms,M,TYPES,MAIN,BOTH
from 双币核算 import interval,rnd

STATES=np.arange(-3,4)*.05
PRIOR=np.array([1,3,12,68,12,3,1])/100
MODEL=('D2','H11','平常','平常跟踪')
CUTS=(ms('2024-06-25')+7*60*M,ms('2026-10-18')+19*60*M+17*M)
ALPHA=1/180
SEED=27549


def forecast(seq,cut):
    data=[r for r in seq if r['时刻']<=cut]
    visible=defaultdict(list);due=defaultdict(dict)
    for r in data:
        if not r['D2']:continue
        t=r['时刻'];block=t//(30*M)
        visible[t//DAY].append(r)
        # 等整个半小时里的最迟一分钟也已留够观察时间再隔日。不得用当天后续发报决定可用时点。
        mature=((block+1)*30*M-M+LAG+DAY)//DAY+1
        assert mature*DAY>t+LAG+DAY
        if mature*DAY<=cut:due[mature].setdefault(block,[]).append(r)
    if not visible:return [],[]
    prior=np.broadcast_to(PRIOR,(2,len(STATES))).copy()
    outputs=[];journal=[];last=None;blocks=0
    for d in range(min(visible),cut//DAY+1):
        prior=(1-ALPHA)*prior+ALPHA*PRIOR
        for group in due.get(d,{}).values():
            t=max(r['时刻'] for r in group)
            assert t+DAY+LAG<d*DAY and (last is None or last<t)
            last=t
            p=np.array([[min(.75,max(.25,.5+.5*float(r['D2']))),.5] for r in group])
            y=np.array([int(r['值']) for r in group])
            curve=p[:,:,None]+STATES[None,None,:]
            ll=np.where(y[:,None,None],np.log(curve),np.log1p(-curve)).mean(0)
            prior*=np.exp(ll)
            prior/=prior.sum(1,keepdims=True)
            blocks+=1
        drift,bare=prior@STATES
        assert abs(drift)<=.150001 and abs(bare)<=.150001
        if d not in visible:continue
        journal.append(dict(时刻=d*DAY,最晚标签=last,成熟块数=blocks,偏移量=rnd(drift*100),无D2偏移量=rnd(bare*100),
                           当日发报=len(visible[d]),**{f'{int(k)}档':rnd(w) for k,w in zip(range(-15,16,5),prior[0],strict=True)}))
        for r in visible[d]:
            p=min(.75,max(.25,.5+.5*float(r['D2'])))
            item={k:r[k] for k in ('时刻','币','记录','阶段','点类','点型','段')}
            item.update(更新日=d*DAY,最晚历史收盘=last,成熟块数=blocks,距离天=None if last is None else rnd((r['时刻']-last)/DAY),
                        D2=rnd(p),H11=rnd(p+drift),平常=.5,平常跟踪=rnd(.5+bare))
            outputs.append(item)
    return outputs,journal


def evaluate(rows,tag,draws):
    t=np.asarray([r['时刻'] for r in rows],dtype=np.int64)
    p=np.array([[r[k] for k in MODEL] for r in rows],float)
    y=np.asarray([r['顺向'] for r in rows])[:,None]
    err=(p-y)**2
    delta=err-err[:,:1]
    high=p>.55
    if draws:
        g=week(t);g-=g.min()
        z=np.zeros((g.max()+1,len(MODEL)+1))
        np.add.at(z,g,np.column_stack((np.ones(len(y)),delta)))
        count=np.random.default_rng(SEED).multinomial(len(z),np.full(len(z),1/len(z)),size=5000)
        boot=count@z
        result=np.divide(boot[:,1:],boot[:,0:1],out=np.full_like(boot[:,1:],np.nan),where=boot[:,0:1]>0)
    for j,k in enumerate(MODEL):
        marks=high[:,j]
        lower,upper=interval(result[:,j]) if draws else (None,None)
        first=int(np.argmax(marks)) if marks.any() else None
        yield tag|dict(模型=k,样本=len(t),顺向=int(y.sum()),实际率=rnd(y.mean()*100),平均预估=rnd(p[:,j].mean()*100),
            Brier=rnd(err[:,j].mean()),差额=rnd(delta[:,j].mean()),区间下=rnd(lower),区间上=rnd(upper),
            段首先报=stamp(t[0]),首报预估=rnd(100*p[0,j]),首次过55=stamp(t[first]) if first is not None else None,
            过55数=int(marks.sum()),过55顺=int(y[marks].sum()),过55率=rnd(100*y[marks].mean()) if marks.any() else None,
            段末发报=stamp(t[-1]),末报预估=rnd(100*p[-1,j]))


def run(job,out):
    out.mkdir(exist_ok=False,parents=True)
    report=[];cuts=[];journal=[];monthly=[];total=0
    for v in VENUES:
        for s in range(5):
            events=points(job,v,s)
            values={(x['币'],x['记录']):x['值'] for x in events}
            data=[]
            for which in (TURN,EXT,FORM):
                subset=[r for r in events if r['段']==which]
                stream,steps=forecast(subset,END)
                assert len(stream)==sum(bool(x['D2']) for x in subset)
                for stop in CUTS:
                    # 物理移除截断之后的发报，把尚未成熟的真实方向改成不可读值。
                    partial=[r if r['时刻']+LAG+DAY<stop else dict(r,值='不可见') for r in subset if r['时刻']<=stop]
                    clipped,_=forecast(partial,stop)
                    assert [r for r in stream if r['时刻']<=stop]==clipped
                    cuts.append(dict(平台=v,偏移=s,分支=which,截止=stop,核对=len(clipped)))
                data.extend(stream)
                if s==0:journal.extend(dict(平台=v,分支=which,日期=stamp(x['时刻'])[:10])|x for x in steps)
            data.sort(key=lambda r:(r['时刻'],r['币'],int(r['记录'])))
            for r in data:r['顺向']=values[r['币'],r['记录']]
            write_gzip(out/f'{v}-{s}-日更.csv.gz',data)
            total+=len(data)
            for period,(a,b) in INTERVALS.items():
                ready=[r for r in data if a<=r['时刻']<=b-LAG]
                for branch in (TURN,EXT,CUES,FORM):
                    main=[r for r in ready if (r['阶段'] if branch==CUES else r['段'])==branch]
                    groups={BOTH:main}
                    if period in MAIN and s==0:
                        for c in COINS:groups[c]=[r for r in main if r['币']==c]
                        for f in TYPES:groups[f]=[r for r in main if r['点类']==f]
                    for k,selected in groups.items():
                        if not selected:continue
                        tag=dict(平台=v,偏移=s,分期=period,分支=branch,分组=k)
                        report.extend(evaluate(selected,tag,s==0 and period in MAIN and k==BOTH))
            if s==0:
                for which in (TURN,EXT,FORM):
                    months=defaultdict(list)
                    for r in data:
                        if r['段']==which and r['时刻']>=INTERVALS['长期'][0]:
                            months[stamp(r['时刻'])[:7]].append(r)
                    for name,group in months.items():
                        # 月表按连续流归类，不给月末重复留窗。
                        d=np.array([[r['D2'],r['H11'],r['平常跟踪'],r['顺向']] for r in group])
                        monthly.append(dict(平台=v,分支=which,归属月=name,可评=len(group),顺向=int(d[:,3].sum()),
                            实际率=rnd(100*d[:,3].mean()),D2预估=rnd(100*d[:,0].mean()),跟踪预估=rnd(100*d[:,1].mean()),
                            不用量价跟踪=rnd(100*d[:,2].mean()),首日报补偿=rnd(100*(d[0,1]-d[0,0])),
                            末日报补偿=rnd(100*(d[-1,1]-d[-1,0]))))
            print(v,s,len(data),flush=True)
    assert len(cuts)==60 and total>216000
    from 量价核算 import read_csv
    ref={(r['平台'],r['偏移'],r['分期'],r['阶段'],r['分组']):r for r in read_csv(job/'windowperf/误差比较.csv')
             if r['模型']=='D2' and r['分期'] in MAIN}
    match=0
    for x in report:
        if x['模型']!='D2' or x['分期'] not in MAIN or x['分组']!=BOTH:continue
        key=x['分支']
        r=ref[x['平台'],str(x['偏移']),x['分期'],FORM if key==FORM else CUES,key if key in (TURN,EXT) else BOTH]
        assert int(r['有读数'])==x['样本'] and abs(float(r['Brier'])-x['Brier'])<1.1e-9
        match+=1
    assert match==120
    for name,data in (('日更误差',report),('主钟',[r for r in report if r['分组']==BOTH and r['偏移']==0 and r['分期'] in MAIN]),
        ('截断',cuts),('逐月',monthly)):table(out/(name+'.csv'),data)
    write_gzip(out/'主钟更新日.csv.gz',journal)
    dump(out/'核验.json',dict(版本='H11',样本=total,校验=match,截断=len(cuts),自然周抽样=5000,种子=SEED,
            代码=digest(Path(__file__)),文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('H11_DAILY_PASS',total,len(report),len(cuts),match)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',type=Path)
    a=p.parse_args()
    run(a.job,a.out or a.job/'track11')
