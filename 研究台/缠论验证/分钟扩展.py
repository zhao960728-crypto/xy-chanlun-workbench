"""X1。OKX 延长分钟底稿，独立聚合五条相位并复用冻结 M1。仅离线读取。"""
from __future__ import annotations
import argparse,json
from collections import defaultdict
from pathlib import Path
from decimal import Decimal
import numpy as np
from 分钟补取 import inputs
from 分型底稿 import minutes,launch,stream
from 分型样本 import (M,W,LAG,END,OLD,NEW,COMMON,TRANSFER,DEC,QUICK,EXT,TURN,COINS,
                    BOTH,load,load_coin,include,quick_rows,read_csv,frame,spans,ms,stamp,
                    table,digest,dump)
from 分型归因 import summarize_table,shifted
from 分型分钟 import (features,measure,Ticket,train,combine,basecase,TAGS,series,
                    profile,M1,interval,repricing,PRIMARY)

NAME='OKX分钟扩展'
START=ms('2020-01-01')
VENUE='OKX'


def list_files(cache,coin,start):
    earlier=[f for f in inputs(cache,coin) if ms(f.stem.split('_')[2])>=start]
    assert earlier and ms(earlier[0].stem.split('_')[2])==start
    for f in earlier:
        meta=json.loads(f.with_suffix('.json').read_bytes())
        assert f.name==meta['file'] and digest(f)==meta['sha256']
    files=earlier+minutes(cache,VENUE,coin)
    assert len(set(f.name for f in files))==len(files)
    return files


def prepare(cache,target,start):
    base=target/'phase'
    base.mkdir(exist_ok=False,parents=True)
    facts={}
    for coin in COINS:
        files=list_files(cache,coin,start)
        paths=base/(coin+'.json')
        dump(paths,[str(f.resolve()) for f in files])
        launch('minute-buckets',paths,coin,base/VENUE,END)
        clocks={}
        for shift in range(5):
            part=base/VENUE/str(shift)
            stream(part,part,coin)
            info=json.loads((part/(coin+'.ready')).read_bytes())
            assert info['lastClose']==END-(5-shift)%5*M and info['firstOpen']==start+shift*M
            assert info['version']=='chan-1.0'
            clocks[shift]=dict(**info,outputs={f.name:digest(f) for f in sorted(part.glob(coin+'*'))})
        facts[coin]=dict(sources={f.name:digest(f) for f in files},offsets=clocks)
        print(coin,'五种聚合完成',flush=True)
    dump(base/'底稿.json',dict(start=start,end=END,合约=facts))


def verify(cache,target,start):
    base=target/'phase'
    doc=json.loads((base/'底稿.json').read_bytes())
    assert doc['start']==start and doc['end']==END
    for coin in COINS:
        m=doc['合约'][coin]
        files=list_files(cache,coin,start)
        assert m['sources']=={f.name:digest(f) for f in files}
        for shift,c in m['offsets'].items():
            assert all(digest(base/VENUE/shift/k)==v for k,v in c['outputs'].items())


def read_phase(target,shift):
    base=target/'phase'/VENUE/str(shift)
    data=[load_coin(base,base,c) for c in COINS]
    key=lambda v:(v.cue.at,v.cue.coin,v.cue.seq)
    return [sorted(a+b,key=key) for a,b in zip(*data)]


def raw(cache,coin,start):
    parts=[np.loadtxt(p,delimiter=',',ndmin=2,skiprows=1,usecols=range(6)) for p in list_files(cache,coin,start)]
    r=np.concatenate(parts)
    assert r.shape==((END-start)//M,6) and np.isfinite(r).all()
    assert np.all(np.diff(r[:,0])==M) and r[0,0]==start and r[-1,0]+M==END
    return r


def annual(start):
    return [(str(y),ms(f'{y}-01-01'),min(END,ms(f'{y+1}-01-01'))) for y in range(2020,2027)
            if ms(f'{y}-01-01')>=start]


def fields(prior,cache,target,start,coin,totals,examples,minute):
    """用独立数组核对每种起点，不用官方 5m 修补聚合 1m。"""
    source=prior/'long-OKX'/(coin+'_bars.csv')
    native=frame(source)[(start-START)//W:]
    agg=None
    for phase in range(5):
        f=target/'phase'/VENUE/str(phase)/(coin+'_bars.csv')
        trial=frame(f)
        slice_=minute[phase:len(minute)-(5-phase)%5]
        chunk=slice_.reshape(-1,5,6)
        assert np.array_equal(trial[:,0],chunk[:,0,0])
        assert np.array_equal(trial[:,1],chunk[:,0,1]) and np.array_equal(trial[:,4],chunk[:,-1,4])
        assert np.array_equal(trial[:,2],chunk[:,:,2].max(axis=1)) and np.array_equal(trial[:,3],chunk[:,:,3].min(axis=1))
        assert np.allclose(trial[:,5],chunk[:,:,5].sum(axis=1),rtol=2e-15,atol=1e-10)
        if phase==0:
            agg=trial
    m=minute.reshape(-1,5,6)
    assert np.array_equal(agg[:,0],native[:,0]) and len(m)==len(native)
    no=(m[:,:,5]==0)
    mismatch=(native[:,1:]!=agg[:,1:])
    # 浮点不等不会掩盖十进制差异。另对差异行原文本进行数值复核。
    diff=np.any(mismatch,axis=1)
    prices=np.any(mismatch[:,:4],axis=1)
    for year,left,right in annual(start):
        a,b=(left-start)//W,(right-start)//W
        gap=mismatch[a:b]
        d=diff[a:b];p=prices[a:b]
        rows=np.nonzero(d)[0]+a
        totals.append(dict(币=coin,年份=year,五分钟=b-a,分钟条数=(b-a)*5,分钟零量=int(no[a:b].sum()),
            五分钟零量=int(np.all(no[a:b],axis=1).sum()),含零量分钟=int(np.any(no[a:b],axis=1).sum()),
            任一差异=int(d.sum()),价格有异=int(p.sum()),价格异且含零量=int(np.sum(p&np.any(no[a:b],axis=1))),
            价格异且首分钟零量=int(np.sum(p&no[a:b,0])),
            开异=int(gap[:,0].sum()),高异=int(gap[:,1].sum()),低异=int(gap[:,2].sum()),收异=int(gap[:,3].sum()),
            基础币量异=int(gap[:,4].sum()),最早=stamp(int(native[rows[0],0])) if len(rows) else '',
            最晚=stamp(int(native[rows[-1],0])) if len(rows) else ''))
        for i in rows:
            examples.append(dict(币=coin,开盘=stamp(int(native[i,0])),开盘毫秒=int(native[i,0]),
                            零量分钟位次='|'.join(str(j+1) for j,v in enumerate(no[i]) if v),
                            原开=native[i,1],原高=native[i,2],原低=native[i,3],原收=native[i,4],原量=native[i,5],
                            聚合开=agg[i,1],聚合高=agg[i,2],聚合低=agg[i,3],聚合收=agg[i,4],聚合量=agg[i,5]))
    alt=target/'phase'/VENUE/'0'/(coin+'_bars.csv')
    # 逐行用十进制文本核对原生与分钟重建差异掩码，不因浮点舍入漏记。
    with source.open(encoding='utf-8-sig') as a,alt.open(encoding='utf-8-sig') as b:
        next(a);next(b)
        for _ in range((start-START)//W):
            next(a)
        for i,(l,r) in enumerate(zip(a,b,strict=True)):
            p,q=l.rstrip().split(','),r.rstrip().split(',')
            assert p[0]==q[0] and all((p[k]!=q[k] and Decimal(p[k])!=Decimal(q[k]))==bool(mismatch[i,k-1])
                                        for k in range(1,6))


def origin(events,low,high):
    def key(c):
        return c.coin,c.point,c.follow,c.extreme,c.price,c.at,c.branch
    seq=[e for e in events if low<=e.cue.at<high]
    out={key(e.cue):e for e in seq}
    assert len(out)==len(seq)
    return out


def changes(a,b,stage,start,roll,missing):
    for year,low,high in annual(start):
        x=origin(a,low,high)
        y=origin(b,low,high)
        mutual=x.keys()&y.keys()
        onlyx=x.keys()-y.keys();onlyy=y.keys()-x.keys()
        roll.append(dict(阶段=stage,年份=year,原记录=len(x),聚合记录=len(y),同刻同价=len(mutual),
                     仅原=len(onlyx),仅聚合=len(onlyy),
                     共同但编号或版本异=sum((x[k].cue.sig,x[k].cue.version)!=(y[k].cue.sig,y[k].cue.version) for k in mutual),
                     共同但行情异=sum(x[k].cue.state!=y[k].cue.state for k in mutual),
                     共同但次开异=sum(x[k].entry!=y[k].entry for k in mutual),
                     共同但第六收异=sum(x[k].exit!=y[k].exit for k in mutual),
                     共同但顺向变=sum((x[k].bp>0)!=(y[k].bp>0) for k in mutual if x[k].bp is not None and y[k].bp is not None),
                     共同但处置或时钟异=sum((x[k].status,x[k].result_at)!=(y[k].status,y[k].result_at) for k in mutual)))
        for label,keys,items in [('原生',onlyx,x),('聚合',onlyy,y)]:
            for k in sorted(keys):
                obj=items[k]
                c=obj.cue
                missing.append(dict(阶段=stage,来源=label,币=c.coin,时刻=stamp(c.at),点型=c.point,分支=c.branch,
                    原极值柱=stamp(c.extreme),极值=c.price,跟随=c.follow,版本=c.version,
                    结构处置=obj.status,次开=obj.entry,第六收=obj.exit,方向bp=obj.bp))

def ticket_rows(target,coin,early,market,start):
    needed={f.cue.seq:f for f in early if f.cue.coin==coin}
    out=[]
    for row,branch,_ in quick_rows(target/'phase'/VENUE/'0'/(coin+'.csv')):
        t=needed.pop(int(row['seq']))
        c=t.cue
        i=(c.at-start)//M
        assert i==(c.idx+1)*5 and branch==c.branch
        x=features(row,c,market[i-16:i]) if c.z is not None else np.empty(0)
        out.append(Ticket(t,x,*measure(t,market,start)))
    assert not needed
    return out


def test(tickets,early,strict,windows,dest):
    tickets.sort(key=lambda v:(v.r.cue.at,v.r.cue.coin,v.r.cue.seq))
    sums,details,roll,cuts,ci,shift,examples=[],[],[],[],[],[],[]
    train(tickets,NAME,cuts)
    for t in tickets:
        c=t.r.cue;d=t.delay
        if c.at+LAG>END:
            continue
        examples.append(dict(币=c.coin,编号=c.sig,跟随=c.follow,版本=c.version,时刻=stamp(c.at),
                  分支=c.branch,点型=c.point,行情=c.state,原毫秒=c.at,等待分钟=d,样本数=t.history,
                  最晚成熟=stamp(t.last) if t.last else None,决策分=t.score,新时刻=stamp(c.at+M*d),
                  原次开=t.opens[4],原终点=t.closes[4],调整次开=t.opens[4+d],调整终点=t.closes[4+d],
                  原方向bp=t.r.bp,等长bp=t.same[4+d],同截止bp=t.fixed[4+d],
                  触及极值=int(t.touched[d]),结构=t.r.status,原提前根=t.r.lead))
    for title,periods in windows.items():
        meta=dict(平台=NAME,分期=title)
        roll.extend(combine(meta,tickets,early,strict,periods))
        base=basecase(tickets,periods)
        for branch in (QUICK,TURN,EXT):
            seq=[t for t in base if branch in (QUICK,t.r.cue.branch)]
            for scheme in TAGS:
                measured=series(seq,scheme)
                desc=profile(measured)
                if desc:
                    sums.append(dict(**meta,阶段=branch,方案=scheme,**desc))
                    if scheme==M1:
                        ci.append(dict(**meta,阶段=branch,**interval(seq,measured,periods)))
            if title in PRIMARY:
                for key in (BOTH,'三卖','三买'):
                    subset=[v for v in seq if key in v.r.cue.group]
                    if subset:
                        repricing(shift,dict(**meta,阶段=branch,分组=key),subset)
                cells=defaultdict(list)
                for v in seq:
                    for g in v.r.cue.group:
                        for state in (BOTH,v.r.cue.state):
                            cells[g,state].append(v)
                for (g,state),v in cells.items():
                    details.append(dict(**meta,阶段=branch,行情=state,分组=g,**profile(series(v,M1))))
    for key,rows in [('方案',sums),('分组',details),('整组',roll),('时钟',cuts),('区间',ci),('计价',shift),('逐条',examples)]:
        table(dest/('M1'+key+'.csv'),rows)


class DropRows:
    def append(self,_row):
        pass


def analyze(prior,cache,job,target,dest,start):
    verify(cache,target,start)
    dest.mkdir(parents=True,exist_ok=False)
    oldq,oldf=load(job,prior,VENUE)
    q,f=read_phase(target,0)
    clocks,exceptions,fields_totals,detail=[],[],[],[]
    changes(oldq,q,'快验',start,clocks,exceptions)
    changes(oldf,f,'正式',start,clocks,exceptions)
    times=[]
    for c in COINS:
        matrix=raw(cache,c,start)
        fields(prior,cache,target,start,c,fields_totals,detail,matrix)
        times.extend(ticket_rows(target,c,q,matrix,start))
        del matrix
        print(c,'分钟及逐列核验',flush=True)
    windows={n:p for n,p in spans().items() if p[0][0]>=start}
    if start==START:
        windows['2020年']=[(START,ms('2021-01-01'))]
    stats,profiles,peers,limits=[],[],[],[]
    phases=[]
    for ix in range(5):
        a,b=(q,f) if ix==0 else read_phase(target,ix)
        summarize_table(dict(平台=NAME,偏移分钟=ix),windows,a,b,stats,DropRows(),DropRows(),True)
        phases.append(a)
        print('五分起点',ix,len(a),len(b),flush=True)
    if start==START:
        shifted(NAME,phases,peers,limits)
    for k,rows in [('五分钟价量',fields_totals),('原价差异',detail),('首报差异',clocks),('单侧发报',exceptions),
                   ('五种起点',stats),('同极值配对',peers),('分桶区间',limits)]:
        table(dest/(k+'.csv'),rows)
    # 分钟底稿延长会影响部分周的训练长度，但不能用后续价格改变已经发出的决定。
    test(times,q,f,windows,dest)
    for tag in ('主表','分桶重算'):
        ref=job/'detail-c'/(tag+'.csv')
        exact={ (r['分期'],r['分组'],r['阶段'],r.get('偏移分钟','0')):r
            for r in read_csv(ref) if r['平台']==VENUE and r['行情']==BOTH and r['分期'] in windows }
        comp=defaultdict(lambda:[0,0,0,0,0])
        def num(x):
            return int(x or 0)
        for r in stats:
            if r['行情']!=BOTH:
                continue
            k=(r['分期'],r['分组'],r['阶段'],str(r['偏移分钟']))
            if k not in exact:
                continue
            orig=exact[k]
            arr=comp[(k[0],k[3])]
            arr[0]+=1
            for i,col in enumerate(['满期','顺向','命中','已提前']):
                arr[i+1]+=int(num(orig[col])!=num(r[col]))
        for (n,i),v in sorted(comp.items()):
            profiles.append(dict(原表=tag,分期=n,偏移分钟=i,行数=v[0],满期数异行=v[1],顺向数异行=v[2],命中数异行=v[3],提前数异行=v[4]))
    table(dest/'主表可比性.csv',profiles)
    code=['分钟补取.py','分钟扩展.py','分型底稿.py','分型样本.py','分型归因.py','分型分钟.py','RegimeReplay.cs','MinuteBuckets.cs']
    dump(dest/'指纹.json',dict(版本='X1',首开=stamp(start),末收=stamp(END),行情=digest(target/'phase/底稿.json'),
        基准行情=digest(job/'stream/连续输入.json'),程序={f:digest(Path(__file__).with_name(f)) for f in code},
        重抽种子=20261227,原价差异数=len(detail),单侧发报数=len(exceptions),
        输出={f.name:digest(f) for f in sorted(dest.glob('*.csv'))}))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('请启用断言')
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('mode',choices=['all','prepare','measure'])
    for key in ('prior','cache','job','out'):
        cmd.add_argument(key,type=Path)
    cmd.add_argument('--first',default='2020-01-01',choices=[str(y)+'-01-01' for y in range(2020,2026)])
    cmd.add_argument('--tables',default='复核')
    args=cmd.parse_args()
    start=ms(args.first)
    if args.mode!='measure':
        prepare(args.cache,args.out,start)
    if args.mode!='prepare':
        analyze(args.prior,args.cache,args.job,args.out,args.out/args.tables,start)
