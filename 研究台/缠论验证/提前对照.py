"""分所、同步周块检验 W2。用逐周表对齐选择、顺向和结构确认。"""
from pathlib import Path
import json,argparse
import numpy as np
from 分型样本 import LAG,week,spans,digest,dump,table,read_csv,OLD,NEW,TRANSFER,COMMON,DEC
from 错相提前 import SEED,VENUES,METHODS,Q,C,R,ALWAYS,GROUP,W2,RULES
from 错相汇总 import TARGETS,SELECT,rnd


def calc(rows):
    assert (rows[...,0]>0).all()
    return 100*rows[...,1:]/rows[...,:1]


def resample(z):
    n=len(z)
    rng=np.random.default_rng(SEED)
    pieces=[]
    for _ in range(20):
        w=rng.integers(n,size=(500,n))
        counts=np.zeros((500,n))
        np.add.at(counts,(np.arange(500)[:,None],w),1)
        pieces.append(calc((counts@z.reshape(n,-1)).reshape(500,*z.shape[1:])))
    return np.concatenate(pieces)


def run(job,target):
    weeks={};summary={};pairs={};proof={};draws=[]
    for v in VENUES:
        folder=job/('w2'+v[0]+'-full')
        path=folder/'检查.json'
        cfg=json.loads(path.read_bytes())
        assert cfg['平台']==v and all(digest(folder/k)==h for k,h in cfg['输出'].items())
        proof[v]=digest(path)
        for r in read_csv(folder/'同周.csv'):
            weeks[v,r['分期'],r['方案'],int(r['周'])]=[int(r[k]) for k in ('满期','顺向','迟两分同止','迟两分等长','命中')]
        for r in read_csv(folder/'主表.csv'):summary[v,r['分期'],r['方案']]=r
        for r in read_csv(folder/'配对.csv'):pairs[v,r['分期'],r['方案']]=r
    for t in TARGETS:
        ranges=spans()[t]
        a=week(ranges[0][0]);b=week(ranges[-1][1]-LAG)
        mat=np.zeros((b-a+1,len(VENUES),len(METHODS),5))
        for i,v in enumerate(VENUES):
            for j,p in enumerate(METHODS):
                for w in range(a,b+1):
                    mat[w-a,i,j]=weeks.get((v,t,p,w),[0]*5)
                assert int(mat[:,i,j,0].sum())==int(summary[v,t,p]['满期'])
        base=calc(mat.sum(axis=0));samples=resample(mat)
        for i,v in enumerate((*VENUES,'双所等权')):
            x,z=(base[i],samples[:,i]) if i<2 else (base.mean(axis=0),samples.mean(axis=1))
            for j,f in enumerate(SELECT):
                if i<2:
                    assert all(abs(float(summary[v,t,p][f])-x[n,j])<1e-6 for n,p in enumerate(METHODS))
                for p,y in [(p,C) for p in RULES]+[(W2,Q),(W2,GROUP),(W2,R)]:
                    l,r=METHODS.index(p),METHODS.index(y)
                    lo,hi=np.percentile(z[:,l,j]-z[:,r,j],[2.5,97.5])
                    draws.append(dict(平台=v,分期=t,方案=p,参照=y,指标=f,差值pp=rnd(x[l,j]-x[r,j]),
                                      下限pp=rnd(lo),上限pp=rnd(hi),周数=len(mat)))
    target.mkdir(parents=True,exist_ok=False)
    table(target/'同周区间.csv',draws)
    table(target/'主表.csv',list(summary.values()))
    table(target/'提早对照.csv',list(pairs.values()))
    text=['# 在收盘越界前提前发出','',
        '从原快验开始等收盘越界，分钟反转先到时决策。先到即报直接用这次反转。只分组按点型、方向、原行情和币种估计。W2 在分组外加入截至反转收盘的两币价格变化。两个模型每周一冻结，只用过去错开 1 至 4 分钟且早已满期的样本。价格顺向、确认和覆盖分开核算。','',
        'UTC 2021 年初到 2026-09-01 前为长期，9 月开始至 12 月 26 日前为近期。各段以实际发报时刻留足 240 分钟，保留撤销，提前覆盖按全部正式点，没提前的计零。迟两分指延迟两分钟取价后重新观察满 30 分钟。','',
        '| 平台 | 分期 | 方案 | 顺向 / 满期 | 顺向率 | 迟两分 | 原极值确认 | 提前覆盖 | 全体早（分） | 相对原快验新增 / 丢失 |',
        '|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for v in VENUES:
        for t in (OLD,NEW,TRANSFER,COMMON,DEC):
            for p in METHODS:
                d=summary[v,t,p]
                text.append(f"| {v} | {t} | {p} | {d['顺向']}/{d['满期']} | {float(d['顺向率']):.2f}% | {float(d['晚两分等长率']):.2f}% | {float(d['确认率']):.2f}% | {d['提前覆盖']}/{d['正式点']} | {float(d['全体平均早分钟']):.2f} | {d['新增']} / {d['丢失']} |")
    text+=['','## W2 相对收盘越界的变化','',
        '同版配对仅计实际提前 1 至 29 分钟、同极值同版本。共同截止始终取先报后第 30 分钟的收盘。周重抽每次共同抽取同一 UTC 周，保留两所、两币和各法内部相关性。95% 区间没有校正多个假设。','',
        '| 平台 | 分期 | 全部顺向率差（百分点） | 95% 区间 | 全体早分钟差 | 同版配对 | 各看 30 分净增 | 同截止净增 | 对越界丢失覆盖 |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for v in VENUES:
        for t in TARGETS:
            d=next(x for x in draws if (x['平台'],x['分期'],x['方案'],x['参照'],x['指标'])==(v,t,W2,C,'顺向率'))
            y=pairs[v,t,W2]
            lead=float(summary[v,t,W2]['全体平均早分钟'])-float(summary[v,t,C]['全体平均早分钟'])
            plus=int(y['本方案顺向'])-int(y['越界顺向'])
            fixed=int(y['本方案顺向'])-int(y['越界同截止顺向'])
            text.append(f"| {v} | {t} | {d['差值pp']:+.2f} | {d['下限pp']:+.2f} 至 {d['上限pp']:+.2f} | {lead:+.2f} | {y['提前可比']} | {plus:+d} | {fixed:+d} | {y['相对越界丢失']} |")
    text+=['','[逐期主表](主表.csv) · [配对明细](提早对照.csv) · [同周区间](同周区间.csv)','',
        '原起点未用于拟合，但不同起点共享历史，过往表现也已被看到。预热缺行情时，保留点型与当时已知价格，行情及交互项置零。未模拟实际成交或成本。']
    (target/'提前与代价.md').write_bytes(('\n'.join(text)+'\n').encode())
    dump(target/'提前检查.json',dict(版本=W2,输入=proof,程序=digest(Path(__file__)),种子=SEED,重复=10000,
        输出={f.name:digest(f) for f in sorted(target.iterdir())}))
    print('W2_TABLE_PASS',len(summary),len(pairs),len(draws))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for k in ('job','target'):cli.add_argument(k,type=Path)
    run(**vars(cli.parse_args()))
