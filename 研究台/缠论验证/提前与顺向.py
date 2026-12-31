"""L2。固定发报账，检验同一正式点能否同时收到足够早和后来顺向的提示。"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import argparse,json
import numpy as np
from 分型样本 import (M,LAG,COINS,FORMAL,BOTH,HIT,read_csv,spans,frame,cue,
                      settle,digest,dump,table,ratio,week)
from 分层对照 import CELLS,keys
from 错相提前 import records
from 五种提示 import VENUES,FIVE,Q

GATES=(1,5,10,15,20,30)
SEED=20261227
SAMPLES=10000


@dataclass(frozen=True,slots=True)
class Forecast:
    at:int
    point:str
    state:str
    right:bool|None
    official:tuple|None
    late:bool|None


def load(job,venue,offset,inputs):
    src=job/('x1/phase' if venue=='OKX' else 'phase')/venue/str(offset)
    ledger=job/('w1'+venue[0])
    proof=ledger/'时钟检查.json'
    cfg=json.loads(proof.read_bytes())
    assert cfg['平台']==venue and cfg['版本']=='W1'
    inputs[proof.relative_to(job).as_posix()]=digest(proof)
    formal={};book={p:[] for p in FIVE};matched={p:{} for p in FIVE}
    def verified(name,raw=False):
        path=src/name if raw else ledger/name
        field='输入' if raw else '输出'
        assert digest(path)==cfg[field][f'{offset}/{name}' if raw else name]
        return path
    for coin in COINS:
        raw=frame(verified(coin+'_bars.csv',True))
        for row in read_csv(verified(coin+'_formal.csv',True)):
            f=cue(coin,raw,row,FORMAL)
            assert f.key_at not in formal
            formal[f.key_at]=settle(f,raw)
        del raw
        active={}
        for r in records(verified(f'{offset}-{coin}-发报.csv.gz')):
            if not r['发报毫秒']:continue
            k=(r['方案'],r['编号'],int(r['跟随']))
            assert k not in active and k[0] in FIVE
            assert (r['平台'],r['币'],int(r['偏移分钟']))==(venue,coin,offset)
            active[k]=r
        for v in records(verified(f'{offset}-{coin}-计价.csv.gz')):
            p=v['方案']
            k=p,v['编号'],int(v['跟随'])
            r=active.pop(k)
            t=int(r['发报毫秒'])
            assert t==int(v['发报毫秒']) and t>=int(r['原毫秒'])
            side=1 if r['点型'].endswith('买') else -1
            right=late=end=None
            if v['次开']:
                first,last=float(v['次开']),float(v['终点'])
                right=side*(last-first)>0
                assert abs(10000*side*(last-first)/first-float(v['方向bp']))<1e-8
            if v['迟两分等长']:
                late=int(v['迟两分等长'])
                assert late in (0,1)
            if v['处置']==HIT:
                end=(*k[1:],int(r['极值毫秒']),float(r['极值价']),int(v['处置毫秒']))
                assert 0<end[-1]-t<=LAG and (end[-1]-t)%M==0
                assert end in formal and formal[end].cue.point==r['点型'] and end not in matched[p]
            a=Forecast(t,r['点型'],r['原行情'],right,end,late)
            book[p].append(a)
            if end is not None:matched[p][end]=a
        assert not active
    ref={(r['分期'],r['点型'],r['行情'],r['方案']):r
         for r in read_csv(verified(f'{offset}-分格.csv'))}
    return sorted(formal.values(),key=lambda f:(f.cue.at,f.cue.key)),book,matched,ref


def gather(facts,pick):
    groups=defaultdict(list)
    for obj in facts:
        for k in keys(*pick(obj)):groups[k].append(obj)
    return groups


def price_stream(formal,predictions,success,periods):
    # 只有到正式确认时，该点是否已有连续有效的早报才会成为已知信息。
    # 此处不检查早报的价格结果，不用未来价格决定是否补位。
    priced=[];all_early=[];fallback=[]
    for lo,hi in periods:
        all_early.extend(a for a in predictions if lo<=a.at<=hi-LAG)
        for fact in formal:
            f=fact.cue
            if not lo<=f.at<=hi-LAG:continue
            priced.append(fact)
            early=success.get(f.key_at)
            if early is None or early.at<lo:
                fallback.append(fact)
            else:
                assert lo<=early.at<f.at and f.at-early.at<=LAG
    assert all(a.right is not None and a.late is not None for a in all_early)
    assert all(f.bp is not None for f in priced)
    official=lambda f:(f.cue.point,f.cue.state)
    return gather(all_early,lambda a:(a.point,a.state)),gather(priced,official),gather(fallback,official)


def stream_row(labels,r,parts):
    early,strict,gaps=parts
    n,e,s,g=len(early),sum(a.right for a in early),sum(f.bp>0 for f in strict),sum(f.bp>0 for f in gaps)
    caught=sum(a.official is not None for a in early)
    assert [n,e,caught,sum(a.late for a in early)]==[int(r[k]) for k in ('满期','顺向','命中','晚两分等长顺向')]
    return dict(**labels,早报=n,早报顺向=e,早报顺向率=ratio(e,n),早报命中=caught,原极值确认率=ratio(caught,n),
                仅正式=len(strict),仅正式顺向=s,仅正式顺向率=ratio(s,len(strict)),
                正式补位=len(gaps),补位顺向=g,全提示=n+len(gaps),全提示顺向=e+g,全提示顺向率=ratio(e+g,n+len(gaps)))


def outcomes(interior,success):
    a=np.zeros((len(interior),3),dtype=np.int64)
    for i,f in enumerate(interior):
        pred=success.get(f.cue.key_at)
        if pred:
            assert pred.right is not None and pred.late is not None
            a[i]=(f.cue.at-pred.at)//M,pred.right,pred.late
    early=a[:,0,None]>=GATES
    return early,early & (a[:,1,None]>0),early & (a[:,2,None]>0)


def joint_row(labels,full,hits):
    early,right,late=hits
    n=len(early)
    row=dict(**labels,正式点=full,共同正式=n,边缘未计=full-n)
    assert 0<=n<=full
    for i,d in enumerate(GATES):
        r,s,u=(int(x[:,i].sum()) for x in (early,right,late))
        assert 0<=max(s,u)<=r<=n
        row[f'早{d}分']=r
        row[f'早{d}分率']=ratio(r,n)
        row[f'早{d}分且顺向']=s
        row[f'早{d}分且顺向率']=ratio(s,n)
        row[f'早{d}分且迟两分顺向']=u
        row[f'早{d}分且迟两分顺向率']=ratio(u,n)
    return row


def pairs(venue,term,interior,overall):
    w=np.array([week(f.cue.at) for f in interior])
    weeks,index=np.unique(w,return_inverse=True)
    n=len(w)
    base=overall[Q][1]
    ci={}
    if len(weeks)>=8:
        # 周索引对各方法、门槛和两币完全相同。
        weekly=np.zeros((len(weeks),1+(len(FIVE)-1)*len(GATES)),dtype=np.int64)
        np.add.at(weekly,index,np.column_stack([np.ones(n,dtype=np.int64)]+[
            overall[p][1].astype(np.int64)-base for p in FIVE[1:]]))
        rng=np.random.default_rng(SEED)
        counts=rng.multinomial(len(weeks),np.ones(len(weeks))/len(weeks),size=SAMPLES)
        samples=counts@weekly
        bounds=np.quantile(100*samples[:,1:]/samples[:,:1],[.025,.975],axis=0)
        for k,p in enumerate(FIVE[1:]):
            for j,d in enumerate(GATES):
                ci[p,d]=[round(float(x),6) for x in bounds[:,k*len(GATES)+j]]
    for p in FIVE[1:]:
        for j,d in enumerate(GATES):
            x=base[:,j];y=overall[p][1][:,j]
            both=int((x&y).sum());gain=int((y&~x).sum());lost=int((x&~y).sum())
            missed=int((x&~overall[p][0][:,j]).sum())
            new=int((y&~overall[Q][0][:,j]).sum())
            lower,upper=ci.get((p,d),(None,None))
            yield dict(平台=venue,分期=term,方案=p,至少早分钟=d,共同正式=n,两者同时达到=both,仅本方案=gain,
                       新增中原快验不够早或未覆盖=new,仅原快验=lost,损失中本方案不够早或未覆盖=missed,
                       两者均未达到=n-gain-lost-both,净差=gain-lost,差百分点=ratio(gain-lost,n),
                       周数=len(weeks),下界=lower,上界=upper)

def score(job,venue,offset,inputs):
    formal,book,matched,ref=load(job,venue,offset,inputs)
    joint=[];streams=[];compare=[]
    for term,periods in spans().items():
        inside=[f for f in formal if any(lo+LAG<=f.cue.at<hi-LAG for lo,hi in periods)]
        groups=gather(inside,lambda f:(f.cue.point,f.cue.state))
        overall={}
        for p in FIVE:
            parts=price_stream(formal,book[p],matched[p],periods)
            for pt,reg in CELLS:
                labels=dict(平台=venue,偏移分钟=offset,分期=term,点型=pt,行情=reg,方案=p)
                r=ref.pop((term,pt,reg,p))
                assert all(str(v)==r[k] for k,v in labels.items())
                hits=outcomes(groups[pt,reg],matched[p])
                if pt==reg==BOTH:overall[p]=hits
                joint.append(joint_row(labels,int(r['正式点']),hits))
                streams.append(stream_row(labels,r,[x[pt,reg] for x in parts]))
        if offset==0:compare.extend(pairs(venue,term,inside,overall))
    assert not ref
    return joint,streams,compare


def shifted(all_rows):
    groups=defaultdict(list)
    for row in all_rows:
        if row['偏移分钟'] and row['点型']==row['行情']==BOTH:
            groups[row['平台'],row['分期'],row['方案']].append(row)
    for (v,t,p),rows in groups.items():
        assert sorted(r['偏移分钟'] for r in rows)==[1,2,3,4]
        rates={k:round(sum(r[k] for r in rows)/4,6) for k in rows[0] if k.endswith('率')}
        yield dict(平台=v,分期=t,方案=p,**rates)


def run(job:Path,target:Path):
    target.mkdir(parents=True,exist_ok=False)
    inputs={};joint=[];streams=[];compare=[]
    for venue in VENUES:
        for offset in range(5):
            a,b,c=score(job,venue,offset,inputs)
            joint.extend(a);streams.extend(b);compare.extend(c)
            print(venue,offset,len(a),len(b),len(c),flush=True)
    assert len(joint)==len(streams)==len(FIVE)*len(CELLS)*len(spans())*10
    assert len(compare)==2*len(spans())*(len(FIVE)-1)*len(GATES)
    for name,items in [('提前且顺向',joint),('正式补位',streams)]:
        table(target/(name+'分格.csv'),items)
        table(target/(name+'总表.csv'),[r for r in items if r['点型']==r['行情']==BOTH and not r['偏移分钟']])
        table(target/(name+'错开.csv'),list(shifted(items)))
    table(target/'同点比较.csv',compare)
    dump(target/'核验.json',dict(版本='L2',提前门槛分钟=GATES,共同正式留边分钟=LAG//M,分格=len(joint),
        发报分格核对=len(streams),同点比较=len(compare),种子=SEED,同周重抽=SAMPLES,输入=inputs,
        程序=digest(Path(__file__)),输出={f.name:digest(f) for f in sorted(target.iterdir())}))
    print('JOINT_PASS',len(joint),len(streams),len(compare),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('job','target'):parser.add_argument(arg,type=Path)
    run(**vars(parser.parse_args()))
