"""W1 的跨起点、跨平台同周重抽。保持平台及分桶间依赖，以各自比率等权。"""
from __future__ import annotations
import argparse,json
from pathlib import Path
import numpy as np
from 分型样本 import (M,LAG,OLD,NEW,TRANSFER,COMMON,DEC,week,spans,digest,table,read_csv,dump)
from 五种提示 import VENUES,FIVE,Q,D,R,C,F

PAIRS=((C,Q),(C,F),(C,R),(R,Q),(D,Q),(F,Q))
FIELDS=('满期','顺向','命中','正式点','提前覆盖','顺向率','晚两分同截止率','晚两分等长率','确认率',
        '覆盖率','全体平均早分钟','平均等待分','均值bp','新增','丢失','可比推迟','可比原顺向','可比同截止顺向')
SELECT=('顺向率','晚两分同截止率','晚两分等长率','确认率')
TARGETS=(OLD,NEW,TRANSFER,COMMON)


def rnd(x):
    return round(float(x),6)


def groups(job):
    scores={};sub={};weekdays={};inputs={}
    for v in VENUES:
        path=job/('w1'+v[0])
        proof=path/'时钟检查.json'
        cfg=json.loads(proof.read_bytes())
        assert cfg['平台']==v and cfg['版本']=='W1' and cfg['截断']==20
        assert all(digest(path/f)==h for f,h in cfg['输出'].items())
        inputs[v]=digest(proof)
        for r in read_csv(path/'主表.csv'):
            k=v,int(r['偏移分钟']),r['分期'],r['方案']
            assert k not in scores and r['平台']==v
            scores[k]={j:float(r[j]) for j in FIELDS}
        for r in read_csv(path/'同周.csv'):
            k=v,int(r['偏移分钟']),r['分期'],r['方案'],int(r['周'])
            assert k not in weekdays
            weekdays[k]=[int(r[f]) for f in ('满期','顺向','迟两分同止','迟两分等长','命中')]
        for s in range(5):
            for r in read_csv(path/(str(s)+'-分格.csv')):
                k=v,s,r['分期'],r['方案'],r['点型'],r['行情']
                assert k not in sub
                sub[k]=r
    return scores,sub,weekdays,inputs


def overall(scores):
    rows=[]
    for t in spans():
        for venue in (*VENUES,'双所等权'):
            vs=VENUES if venue=='双所等权' else (venue,)
            for section,ids in (('原起点',[0]),('错开等权',range(1,5))):
                local={}
                for p in FIVE:
                    pieces=[scores[v,i,t,p] for v in vs for i in ids]
                    local[p]={field:rnd(np.mean([r[field] for r in pieces])) for field in FIELDS}
                for p in FIVE:
                    a=local[p]
                    rows.append(dict(平台=venue,分期=t,起点=section,方案=p,**{('平均'+k if k in ('满期','顺向','命中','正式点','提前覆盖','新增','丢失','可比推迟','可比原顺向','可比同截止顺向') else k):v for k,v in a.items()},
                        对原顺向差pp=rnd(a['顺向率']-local[Q]['顺向率']),对原确认差pp=rnd(a['确认率']-local[Q]['确认率']),
                        对原覆盖差pp=rnd(a['覆盖率']-local[Q]['覆盖率']),对原全体提前差分=rnd(a['全体平均早分钟']-local[Q]['全体平均早分钟']),
                        对纯等顺向差pp=rnd(a['顺向率']-local[F]['顺向率']),对纯等全体提前差分=rnd(a['全体平均早分钟']-local[F]['全体平均早分钟'])))
    return rows


def bands(sub):
    for k,r in sub.items():
        v,s,t,p,kind,state=k
        if s or p!=Q:continue
        for alt in (D,R,C,F):
            rows=[(sub[v,j,t,alt,kind,state],sub[v,j,t,Q,kind,state]) for j in range(5)]
            vals=[]
            for field in ('顺向率','确认率','覆盖率','全体平均早分钟','晚两分等长率'):
                dif=[float(a[field])-float(b[field]) if a[field] and b[field] else None for a,b in rows]
                vals.append([field,rnd(dif[0]) if dif[0] is not None else None,
                             rnd(np.mean(dif[1:])) if None not in dif[1:] else None])
            yield dict(平台=v,分期=t,方案=alt,点型=kind,行情=state,原分母=rows[0][0]['满期'],
                错开最小分母=min(int(x['满期']) for a in rows[1:] for x in a),
                错开最大分母=max(int(x['满期']) for a in rows[1:] for x in a),
                **{u+f+'差':(first if u=='原' else other) for f,first,other in vals for u in ('原','错开')})


def resample(data,rng):
    n=len(data)
    x=data.reshape(n,-1)
    def calc(raw):
        a=raw.reshape(-1,*data.shape[1:])
        assert np.all(a[...,0]>0)
        # 维度为 重抽次数、平台、偏移、方案、指标
        return a[...,1:]*100/a[...,:1]
    estimates=calc(x.sum(axis=0))
    parts=[]
    for _ in range(20):
        ids=rng.integers(n,size=(500,n))
        counts=np.zeros((500,n),dtype=np.float64)
        np.add.at(counts,(np.arange(500)[:,None],ids),1)
        parts.append(calc(counts@x))
    return estimates[0],np.concatenate(parts)


def intervals(weeks,scores):
    for t in TARGETS:
        ranges=spans()[t]
        start=week(ranges[0][0]);end=week(ranges[-1][1]-LAG)
        n=end-start+1
        a=np.zeros((n,2,5,len(FIVE),5))
        for (v,s,period,p,w),row in weeks.items():
            if period==t:
                assert start<=w<=end
                a[w-start,VENUES.index(v),s,FIVE.index(p)]=row
        est,b=resample(a,np.random.default_rng(20261227))
        for i,v in enumerate(VENUES):
            for s in range(5):
                for j,p in enumerate(FIVE):
                    assert a[:,i,s,j,0].sum()==scores[v,s,t,p]['满期']
                    for h,f in enumerate(SELECT):
                        assert abs(est[i,s,j,h]-scores[v,s,t,p][f])<1e-6
        for i,v in enumerate((*VENUES,'双所等权')):
            e,y=(est[i],b[:,i]) if i<2 else (est.mean(axis=0),b.mean(axis=1))
            for x,z in PAIRS:
                d=e[:,FIVE.index(x)]-e[:,FIVE.index(z)]
                boots=y[:,:,FIVE.index(x)]-y[:,:,FIVE.index(z)]
                for j,f in enumerate(SELECT):
                    oo=d[0,j];av=d[1:,j].mean()
                    m=boots[:,0,j];p=boots[:,1:,j].mean(axis=1)
                    for name,k,draws in (('原起点',oo,m),('错开等权',av,p),('原减错开',oo-av,m-p)):
                        lo,hi=np.percentile(draws,[2.5,97.5])
                        yield dict(平台=v,分期=t,方案=x,对照=z,指标=f,起点=name,周数=n,
                            差值pp=rnd(k),下限pp=rnd(lo),上限pp=rnd(hi),重复次数=len(draws))

def report(folder,scores,all_rates,draws):
    idx={(r['平台'],r['分期'],r['起点'],r['方案']):r for r in all_rates}
    limit={(r['平台'],r['分期'],r['起点'],r['方案'],r['对照'],r['指标']):r for r in draws}
    lines=['# 改动五分钟起点后的提示时点','',
        '每份真实分钟历史分别从第 0、1、2、3、4 分钟开始，重新聚合五分钟、复算在途结构和五个提示。只改第一根的起点，此后每隔五分钟更新一次主钟。各起点可以选中完全不同的样本。','',
        '原快验、分档等待 D1、分钟反转 R1、收盘越界与等到分型的版本、触发时间和观察终点各自独立。分型初现都在首次快验直接发，四项等待只作用于延伸分支。没有从错开结果中选择最佳策略。','',
        '## 原起点和四个错开的起点','',
        '以下先在每个起点各算比率，再对 1 至 4 分钟等权。两组都看原极值确认和正式点提前覆盖。方向按发报后次分开至第 30 分收，平价未顺。迟两分从第三分开至第 32 分收。按各自发报时间在窗口内留满 240 分钟，包含撤销。提前分钟的分母为全部正式点，未提前记零。','',
        '| 平台 | 分期 | 提示 | 顺向率原 / 错开 | 迟两分原 / 错开 | 确认率原 / 错开 | 覆盖率原 / 错开 | 全体平均早原 / 错开（分） |',
        '|---|---|---|---:|---:|---:|---:|---:|']
    for v in VENUES:
        for t in (OLD,NEW,TRANSFER,COMMON,DEC):
            for p in FIVE:
                x,y=[idx[v,t,s,p] for s in ('原起点','错开等权')]
                text=' | '.join(f"{x[k]:.2f} / {y[k]:.2f}" for k in ['顺向率','晚两分等长率','确认率','覆盖率','全体平均早分钟'])
                lines.append(f'| {v} | {t} | {p} | {text} |')
    lines+=['','## 对照差与同周区间','',
        '比较百分点。双所等权分别在每种起点算两所均值，再按起点等权。重抽时所有币、平台、起点和提示共用抽到的 UTC 周。10,000 次重抽取 2.5% 和 97.5% 分位。最后一列是原起点的增量减去错开的增量。区间未经多重试验校正。','',
        '| 分期 | 参照 | 原起点顺向率差 | 错开顺向率差 | 错开 95% 区间 | 错开迟两分差 | 原减错开 |',
        '|---|---|---:|---:|---:|---:|---:|']
    for t in TARGETS:
        for base in (Q,F,R):
            x,y,z=[limit['双所等权',t,s,C,base,'顺向率'] for s in ('原起点','错开等权','原减错开')]
            late=limit['双所等权',t,'错开等权',C,base,'晚两分等长率']
            lines.append(f"| {t} | 收盘越界减{base} | {x['差值pp']:+.2f} | {y['差值pp']:+.2f} | {y['下限pp']:+.2f} 至 {y['上限pp']:+.2f} | {late['差值pp']:+.2f} | {z['差值pp']:+.2f} |")
    lines+=['','## 收盘越界各起点的分母','',
        '| 平台 | 分期 | 偏移分 | 快验顺向 | 越界顺向 | 越界确认 | 越界提前覆盖 | 对快验新增 / 丢失 | 同截止净多顺向 / 可比 |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for v in VENUES:
        for t in (OLD,NEW):
            for i in range(5):
                x,y=scores[v,i,t,Q],scores[v,i,t,C]
                lines.append(f"| {v} | {t} | {i} | {x['顺向']:.0f}/{x['满期']:.0f} | {y['顺向']:.0f}/{y['满期']:.0f} | {y['命中']:.0f}/{y['满期']:.0f} | {y['提前覆盖']:.0f}/{y['正式点']:.0f} | {y['新增']:.0f} / {y['丢失']:.0f} | {y['可比同截止顺向']-y['可比原顺向']:+.0f} / {y['可比推迟']:.0f} |")
    lines+=['','[全表](汇总.csv) · [点型和行情](分格差.csv) · [同周重抽](同周区间.csv)','',
        '同截止限定同一编号、跟随层、极值时价和版本，两法都已满期且推迟 1 至 29 分钟，以原快验结束时刻衡量。已见历史，分期有交叉。只做价格观察，未计费用、滑点、资金费或实际成交。']
    (folder/'错开起点的比较.md').write_bytes(('\n'.join(lines)+'\n').encode())


def run(job,target):
    scores,sub,weekly,inputs=groups(job)
    all_rates=overall(scores)
    by_group=list(bands(sub))
    draws=list(intervals(weekly,scores))
    assert len(draws)==len(TARGETS)*3*3*len(PAIRS)*len(SELECT)
    target.mkdir(parents=True,exist_ok=False)
    table(target/'汇总.csv',all_rates)
    table(target/'分格差.csv',by_group)
    table(target/'同周区间.csv',draws)
    report(target,scores,all_rates,draws)
    dump(target/'汇总检查.json',dict(版本='W1',输入=inputs,重复=10000,随机种子=20261227,各平台行=len(scores)//2,
        分格=len(by_group),区间=len(draws),程序=digest(Path(__file__)),
        输出={f.name:digest(f) for f in sorted(target.iterdir())}))
    for r in draws:
        if r['平台']=='双所等权' and r['方案']==C and r['对照']==Q and r['起点']=='错开等权' and r['指标']=='顺向率':print(r)
    print('W1_TABLE_PASS',len(all_rates),len(by_group),len(draws))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('job','target'):cli.add_argument(name,type=Path)
    run(**vars(cli.parse_args()))
