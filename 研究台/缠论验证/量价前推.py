"""MVS1 与 MVT1。以季度首日做信息隔离，只读前期满窗结果，固定岭收缩，无随机选参。"""
from __future__ import annotations
import argparse
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from 量价样本 import (COINS,VENUES,CODE,FORM,CUES,PLANS,Q,CAP,R,HIT,M,W,LAG,END,EXT,TURN,read_csv,
                   ms,stamp,digest,dump,table,zipped,write_gzip)
from 量价因子 import M_COL,V_COL,S_COL,ALL_COL,TYPES

DAY=1440*M
CUT=300
RATE=.05
MEAN='常数'
BASIC='基础'
FULL='联合'
MVT='MVT1'
TYPEWAIT='基础等待'
MVS='MVS1'
# 二类的分型周期和分型量能都涉及三柱冲力。缺少 S 的对照一律移除这些交互。
PURE_M=[k for k in M_COL if k!='分型周期']
PURE_V=[k for k in V_COL if k!='分型量能']
SCHEMES={MEAN:None,BASIC:[], '基础M':PURE_M,'基础V':PURE_V,'基础S':S_COL,
         '去M':V_COL+S_COL+['冲力量价'],'去V':M_COL+S_COL,'去S':PURE_M+PURE_V+['合力量价'],FULL:ALL_COL}
STRATA=('较高','中间','较低','无读数')


@dataclass(slots=True)
class Event:
    row:dict
    when:int
    sym:str
    idx:int
    point:str
    family:str
    stage:str
    branch:str
    side:int
    eligible:bool
    bills:dict
    @property
    def key(self):
        return self.sym,self.idx
    @property
    def identity(self):
        return (self.row['编号'],int(self.row['跟随']),int(self.row['极值时']),float(self.row['极值价']),self.when)


def events(path,venue,shift,until=END):
    groups=defaultdict(list)
    sums={r['币']:r for r in read_csv(path/'全量核对.csv') if r['平台']==venue and int(r['偏移'])==shift}
    for coin in COINS:
        def data(key):
            f=path/f'{venue}-{shift}-{coin}-{key}.csv.gz'
            assert digest(f)==sums[coin][key]
            return zipped(f)
        ev={}
        for d in data('特征'):
            j=int(d['记录'])
            t=int(d['时刻'])
            if t>until:continue
            assert j not in ev
            e=Event(d,t,coin,j,d['点型'],d['点类'],d['阶段'],d['分支'],int(d['方向']),
                    bool(d[ALL_COL[0]]),{})
            ev[j]=e
            groups[e.stage].append(e)
        for d in data('计价'):
            j=int(d['记录'])
            if j not in ev or int(d['发报'])>until:continue
            p=d['方案']
            assert p not in ev[j].bills and ev[j].when<=int(d['发报'])
            if int(d['发报'])+LAG>until:
                d={k:('' if k in ['顺向','处置','处置时','同止','终点','次开','提前','迟两分等长','迟两分同止','方向bp'] else v)
                   for k,v in d.items()}
            ev[j].bills[p]=d
    for stage,group in groups.items():
        group.sort(key=lambda e:(e.when,e.key))
        assert all((FORM if stage==FORM else Q) in e.bills for e in group)
        assert len(set(e.key for e in group))==len(group)
    return dict(groups)


def vector(e,cols,waitbase=False):
    if cols is None:return []
    z=float(e.row['强弱'] or 0)
    side=e.side
    s=[int(e.sym=='BTC'),side,int(e.branch==TURN)]
    if not waitbase:s.extend((int(z>=1),int(z<=-1),min(1,max(-1,side*z/2))))
    family=[int(e.family==k) for k in TYPES]
    s+=family+[x*side for x in family]
    if not waitbase:s+=[x*int(e.branch==TURN) for x in family]
    # 共享项与四个类的偏差分别收缩。交互的缩小系数固定。
    core=[float(e.row[name] or 0.) for name in cols]
    s.extend(core)
    for k in family:s.extend(.55*x*k for x in core)
    if cols:s.extend(.45*x*int(e.branch==TURN) for x in core)
    return s


def quarters(until=END):
    for year in range(2020,2027):
        for m in (1,4,7,10):
            start=ms(f'{year}-{m:02d}-01')
            if start>until:break
            nextq=ms(f'{year+int(m==10)}-{(m+2)%12+1:02d}-01')
            yield start,min(nextq,until+1),ms(f'{year-3}-{m:02d}-01')


def label(e,task):
    if task==MVS:
        return float(e.bills[FORM if e.stage==FORM else Q]['顺向'])
    before=float(e.bills[Q]['顺向'])
    after=e.bills.get(CAP)
    if not after:return -before
    assert e.when<=int(after['发报'])<=e.when+LAG
    return .75*float(after['顺向'])+.25*float(after['同止'])-before


def fit(x,y):
    offset=float(np.mean(y))
    mu=x.mean(axis=0)
    z=x-mu
    lhs=z.T@z
    lhs.flat[::len(mu)+1]+=RATE*len(y)
    beta=np.linalg.solve(lhs,z.T@(y-offset))
    return offset-mu@beta,beta


def forecast(group,venue,shift,stage,task,until=END):
    wait=task==MVT
    choices={TYPEWAIT:[],MVT:ALL_COL} if wait else SCHEMES
    t=np.array([e.when for e in group],dtype=np.int64)
    ok=np.array([e.eligible and (not wait or e.branch==EXT) for e in group],bool)
    guard=(2 if wait else 1)*LAG+DAY
    estimates=[]
    result=[dict(阶段=e.stage,币=e.sym,记录=e.idx,时刻=e.when,点型=e.point,分支=e.branch,行情=e.row['行情']) for e in group]
    folds=[]
    for start,stop,lo in quarters(until):
        current=np.nonzero(ok&(t>=start)&(t<stop))[0]
        if not len(current):continue
        prior=np.nonzero(ok&(t>=lo)&(t+guard<start))[0]
        if len(prior)<CUT:continue
        assert t[prior[-1]]+guard<start<=t[current[0]] and int(prior[-1])<int(current[0])
        # 只为符合完整隔离要求的往期记录请求结果。
        y=np.array([label(group[j],task) for j in prior])
        folds.append((start,prior,current,y))
    for name,cols in choices.items():
        x=np.array([vector(e,cols,name==TYPEWAIT) for e in group],dtype=float)
        assert np.isfinite(x).all()
        for k,e in enumerate(group):
            result[k][name]=None
            result[k][name+'档']=Q if wait else '无读数'
        for start,train,test,y in folds:
            a,b=fit(x[train],y)
            prev=a+x[train]@b
            pred=a+x[test]@b
            if wait:
                low=0.;high=max(0.,float(np.quantile(prev,.75)))
            else:
                low,high=np.quantile(prev,[1/3,2/3])
                pred=np.clip(pred,.1,.9)
            for j,u in zip(test,pred):
                result[j][name]=round(float(u),10)
                result[j][name+'档']=(CAP if u>high+1e-12 else Q) if wait else (
                    '较高' if u>high+1e-12 else '较低' if u<low-1e-12 else '中间')
            estimates.append(dict(平台=venue,偏移=shift,阶段=stage,任务=task,模型=name,本季=stamp(start),最早训练=stamp(t[train[0]]),
                最晚训练=stamp(t[train[-1]]),留空分钟=guard//M,训练数=len(y),当季数=len(test),列数=len(b),正则=RATE,
                标签均值=round(float(y.mean()),9),下界=round(float(low),9),上界=round(float(high),9)))
    return result,estimates


def run(source,out,venues=VENUES,offsets=range(5)):
    out.mkdir(parents=True,exist_ok=False)
    models=[];prefix=[];sums=[]
    for venue in venues:
        for shift in offsets:
            book=events(source,venue,shift)
            for stage in (CUES,FORM):
                for task in ((MVS,MVT) if stage==CUES else (MVS,)):
                    results,stats=forecast(book[stage],venue,shift,stage,task)
                    f=out/f'{venue}-{shift}-{stage}-{task}.csv.gz'
                    write_gzip(f,results)
                    models.extend(stats)
                    sums.append(dict(平台=venue,偏移=shift,阶段=stage,任务=task,行数=len(results),文件=f.name,SHA256=digest(f)))
                    if shift in (0,4):
                        # 移除未来的报告与未成熟结果后，包含截断季度在内的所有已发分数和动作必须逐条不变。
                        for end in (ms('2024-05-13'),ms('2026-09-02')):
                            trimmed=events(source,venue,shift,end)[stage]
                            seq,_=forecast(trimmed,venue,shift,stage,task,until=end)
                            assert seq==[r for r in results if r['时刻']<=end]
                            prefix.append(dict(平台=venue,偏移=shift,阶段=stage,任务=task,截止=stamp(end),一致=len(seq)))
                    print(venue,shift,stage,task,len(results),len(stats),flush=True)
            del book
    table(out/'模型季度.csv',models)
    table(out/'预测摘要.csv',sums)
    table(out/'滚动截断.csv',prefix)
    dump(out/'前推核验.json',dict(版本='MVS1+MVT1',最少样本=CUT,正则=RATE,隔离天数=1,回看年数=3,
        分组=len(sums),参数批次=len(models),截断=len(prefix),核对=sum(r['一致'] for r in prefix),
        程序=digest(Path(__file__)),输入=digest(source/'全量核对.csv'),输出=digest(out/'预测摘要.csv')))
    print('PASS',len(sums),len(models),len(prefix))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('source','out'):cli.add_argument(name,type=Path)
    cli.add_argument('--venues',nargs='+',choices=VENUES,default=VENUES)
    cli.add_argument('--offsets',nargs='+',type=int,default=list(range(5)),choices=range(5))
    run(**vars(cli.parse_args()))
