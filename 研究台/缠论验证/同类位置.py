"""D3。用历史真实已发方向读数，按同一合约和点类在季初划档。无足够往期时保留原信号。"""
from __future__ import annotations
import argparse,hashlib,json
from collections import defaultdict
from pathlib import Path
import numpy as np
from 量价前推 import (M,W,DAY,END,LAG,ms,stamp,Q,CUES,FORM,EXT,TURN,HIT,events,
                   quarters,VENUES,COINS,zipped,write_gzip,digest,table,dump)
from 量价核算 import MAIN,INTERVALS,BOTH,weekly_ci,timing,read_csv,ratio,avg,verify,KNOWN
from 连续核算 import study,contrast

REF='D3'
POOL='同阶段'
BRANCH='同分支'
MOM='逆冲力同类'
BASE='五分同类'
NAMES=(REF,POOL,BRANCH,MOM,BASE,'全量价')
MIN_N=60
EMPTY='无'


def band(v,l,h):
    return EMPTY if l is None else '高' if v>h else '低' if v<l else '中'


def fit_bound(previous,group,mode):
    key={'五分同类':'五分价格','逆冲力同类':'逆冲力'}.get(mode,'全量价')+'方向'
    past=[(e,d) for e,d in previous if d[key]!='']
    if len(past)<MIN_N:return None
    values=np.array([float(d[key]) for _,d in past])
    l,h=np.quantile(values,[1/3,2/3])
    y=np.array([int(e.bills[Q if e.stage==CUES else FORM]['顺向']) for e,d in past])
    count={}
    for tag,mask in (('高',values>h),('中',(values>=l)&(values<=h)),('低',values<l)):
        count[tag]=(int(np.sum(mask)),int(y[mask].sum()))
    return key,l,h,float(values.mean()),len(past),int(y.sum()),count


def relative(book,pred,until=END):
    result={}
    for stage,events_ in book.items():
        # 每个历史分数由当季度已冻结的参数算成，不拿本季新拟合去重打往年信号。
        for start,end,_ in quarters(until):
            low=ms(str(int(stamp(start)[:4])-2)+stamp(start)[4:10])
            active=[e for e in events_ if start<=e.when<end]
            if not active:continue
            prior=[e for e in events_ if low<=e.when and e.when+DAY+LAG<start]
            if prior:assert prior[-1].when+DAY+LAG<start
            cache={}
            for e in active:
                f=pred[e.key]
                d={k:f[k] for k in ('币','记录','时刻','阶段','点型','分支','全量价方向','全量价档','全量价训练止')}
                d.update(季度=start,点类=e.family,方向=e.side,跟随=e.row['跟随'],版本=e.row['版本'],编号=e.row['编号'],
                    极值时=e.row['极值时'],极值价=e.row['极值价'],收盘=e.row['收盘'])
                for mode in NAMES[:-1]:
                    family=BOTH if mode==POOL else e.family
                    branch=e.branch if mode==BRANCH else BOTH
                    code=mode,e.sym,family,branch
                    if code not in cache:
                        items=[(a,pred[a.key]) for a in prior if a.sym==e.sym and family in (BOTH,a.family)
                               and branch in (BOTH,a.branch)]
                        cache[code]=fit_bound(items,code,mode)
                    model=cache[code]
                    tag=EMPTY
                    if model and f[model[0]]!='':
                        key,l,h,center,n,x,counts=model
                        v=float(f[key])
                        tag=band(v,l,h)
                    d[mode+'档']=tag
                    if mode==REF:
                        d.update(下界=round(l,12) if tag!=EMPTY else None,上界=round(h,12) if tag!=EMPTY else None,
                            同类数=n if tag!=EMPTY else None,同类顺=x if tag!=EMPTY else None,同档数=counts[tag][0] if tag!=EMPTY else None,
                            同档顺=counts[tag][1] if tag!=EMPTY else None,历史读数均值=round(center,10) if tag!=EMPTY else None)
                assert e.key not in result
                result[e.key]=d
    return result


def calibration(seq,projections,lo,hi,label):
    use=[e for e in seq if lo<=e.when<=hi-LAG and projections[e.key][REF+'档']!=EMPTY]
    if not use:return
    y=np.array([int(e.bills[Q if e.stage==CUES else FORM]['顺向']) for e in use])
    z=[projections[e.key] for e in use]
    base=np.array([d['同类顺']/d['同类数'] for d in z])
    prior=np.array([(d['同档顺']+60*b)/(d['同档数']+60) for d,b in zip(z,base)])
    score=np.array([float(d['全量价方向']) for d in z])
    means=np.array([d['历史读数均值'] for d in z])
    prob={'中性':np.ones(len(z))*.5,'同类':base,'原读数':np.clip(.5+score/2,.25,.75),
           '同类校正':np.clip(base+(score-means)/2,.25,.75),'收缩同档':prior}
    obs=np.array([e.when for e in use])
    losses={k:(v-y)**2 for k,v in prob.items()}
    ref=losses['同类']
    ci=[(None,None)]*len(losses)
    if not label['偏移'] and label['分期'] in MAIN:
        ci=weekly_ci(obs,np.column_stack([np.ones(len(obs)),*[x-ref for x in losses.values()]]))
    for name,(l,h) in zip(prob,ci):
        yield dict(**label,模型=name,样本=len(z),顺向=int(y.sum()),预估率=round(100*float(prob[name].mean()),6),
            实际率=ratio(y.sum(),len(z)),Brier=round(float(losses[name].mean()),9),相对同类=round(float((losses[name]-ref).mean()),9),
            周下界=None if l is None else l/100,周上界=None if h is None else h/100)


def invariant(book,assign):
    ids=[]
    for stage,seq in book.items():
        for e in seq:
            d=assign[e.key]
            orig=e.bills[Q if stage==CUES else FORM]
            assert int(d['时刻'])==e.when==int(orig['发报'])
            assert int(d['方向'])==e.side
            assert all(d[k]==e.row[k] for k in ('币','编号','极值时','极值价','版本','跟随','收盘','点型'))
            ids.append((e.key,stage,e.when,e.side,e.row['版本'],e.identity,orig['处置'],orig['处置时'],
                        orig['次开'],orig['终点'],orig['顺向'],orig['提前']))
    assert len(assign)==len(ids)
    return hashlib.sha256(json.dumps(ids,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def load_ledger(fore,venue,shift):
    raw={}
    hashes=json.loads((fore/'连续复核.json').read_bytes())['发报']
    for coin in COINS:
        f=fore/f'{venue}-{shift}-{coin}.csv.gz'
        assert digest(f)==hashes[f.name]
        for r in zipped(f):raw[coin,int(r['记录'])]=r
    return raw


def run(samples,fore,out):
    out.mkdir(exist_ok=False,parents=True)
    gaps=[];levels=[];loss=[];cuts=[];audit=[];ver=0
    for venue in VENUES:
        for shift in range(5):
            book=events(samples,venue,shift)
            old=load_ledger(fore,venue,shift)
            result=relative(book,old)
            stamp0=invariant(book,result)
            base=dict(平台=venue,偏移=shift)
            if shift in (0,4):
                for stop in (ms('2024-04-01'),ms('2026-09-05')):
                    prefix=events(samples,venue,shift,stop)
                    known={k:d for k,d in old.items() if int(d['时刻'])<=stop}
                    trial=relative(prefix,known,stop)
                    assert trial=={k:result[k] for k in known}
                    cuts.append(dict(**base,截止=stop,核对=len(trial)))
            f=out/f'{venue}-{shift}-同类.csv.gz'
            write_gzip(f,list(result.values()))
            audit.append(dict(**base,逐点记录=len(result),原价时钟指纹=stamp0,新分组=digest(f)))
            checked=[]
            for period,(a,b) in INTERVALS.items():
                label=dict(**base,分期=period)
                detail=not shift or period in MAIN
                levels.extend(study(book,result,label,a,b,detail,NAMES))
                gaps.extend(contrast(book,result,label,a,b,NAMES))
                for stage,items in book.items():
                    loss.extend(calibration(items,result,a,b,dict(**label,阶段=stage)))
                if period in MAIN:checked.extend(timing(book,None,label,a,b,False,(Q,'R1')))
            orig={(r['分期'],r['方案']):r for r in read_csv(KNOWN/venue/'主表.csv') if int(r['偏移分钟'])==shift
                  and r['分期'] in ('长期','近期') and r['方案'] in (Q,'R1')}
            ver+=verify(orig,checked)
            print(venue,shift,'一致',len(result),flush=True)
            del book,old,result
    for tag,values in (('分档对照',levels),('相对强弱',gaps),('概率误差',loss),('滚动截断',cuts),('逐号核对',audit)):
        table(out/(tag+'.csv'),values)
        if tag in ('分档对照','相对强弱','概率误差'):
            table(out/(tag+'主钟.csv'),[r for r in values if r['分期'] in MAIN and not r['偏移']
                    and r.get('分组',BOTH)==BOTH])
    dump(out/'同类复核.json',dict(版本=REF,最低同类=MIN_N,核对=sum(r['逐点记录'] for r in audit),原表复核=ver,
         截断=len(cuts),程序={p.name:digest(p) for p in (Path(__file__),Path(__file__).with_name('连续核算.py'))},
         历史=digest(fore/'连续复核.json'),输出={f.name:digest(f) for f in sorted(out.iterdir())}))
    print('PASS',ver,len(levels),len(gaps))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('samples','fore','out'):cli.add_argument(name,type=Path)
    run(**vars(cli.parse_args()))
