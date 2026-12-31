"""生成可断网打开的行情分组、错位与逐根回放页。只内嵌历史研究数据。"""
import argparse,base64,gzip,json
from collections import defaultdict
from pathlib import Path
import numpy as np
from 分型样本 import (
    W,M,LAG,END,NEW,OLD,TRANSFER,COMMON,DEC,COINS,VENUES,BOTH,QUICK,TURN,EXT,FORMAL,STATES,TYPES,POINTS,
    frame,load,include,spans,ms,read_csv,stamp,digest,dump,table
)
from 分型归因 import overlap

WINDOWS=(NEW,OLD,COMMON,TRANSFER,DEC)
STAGES=(QUICK,TURN,EXT,FORMAL)
GROUPS=(BOTH,)+POINTS+TYPES+('买点','卖点')+COINS
JS=['q','t','e','s']
STEP=5
ROOT=Path(__file__).resolve().parent


def ticks(x):
    t=round(float(x)*100)
    assert abs(t-x*100)<1e-5
    return t


def pack(raw):
    """四列差分后按字节平面存储。先回算一遍原价再写入。"""
    prices=np.rint(raw[:,1:5]*100).astype('<i4')
    assert np.array_equal(prices/100,raw[:,1:5])
    d=prices.copy()
    d[1:]-=prices[:-1,3,None]
    check=np.cumsum(d[:,3],dtype=np.int64)
    recover=d.copy()
    recover[1:]+=check[:-1,None].astype(np.int32)
    assert np.array_equal(recover,prices)
    return gzip.compress(d.view('u1').T.copy().tobytes(),compresslevel=6,mtime=0)


def record(r,meta,context,past):
    c=r.cue
    a=meta[c.key]
    z=context[a['key']]
    assert a['at']==c.at and a['version']==c.version and z['regime']==c.state and z['through']==c.at-W
    assert abs(c.z-z['z'])<1e-9
    if c.branch==TURN:
        assert bool(z['priorTurn'])==c.prior
    evidence=past.get(a['key'])
    assert bool(evidence)==(c.branch!=FORMAL)
    if evidence:
        assert evidence['weekStart']<=c.at==evidence['at']
    return dict(coin=c.coin,point=c.point,family=c.family,side=c.side,state=c.state,z=round(c.z,6),
                sig=c.sig,follow=c.follow,version=c.version,seen=c.seen,at=c.at,close=ticks(c.close),
                extreme=c.extreme,price=ticks(c.price),stage=JS[STAGES.index(c.branch)],prior=z['priorTurn'],
                status=r.status,resolved=r.result_at,outcome=int(r.hit),inPrice=ticks(r.entry) if r.entry is not None else None,
                final=ticks(r.exit) if r.exit is not None else None,peers={},history=evidence)


def raw_slice(prior,job,venue,root):
    info={}
    meta={}
    bg={}
    past={}
    for coin in COINS:
        bars=frame(prior/('long-'+venue)/(coin+'_bars.csv'))
        assert bars[-1,0]+W==END
        info[coin]=dict(start=int(bars[0,0]),length=len(bars))
        (root/(venue+'-'+coin+'.bin')).write_bytes(pack(bars))
        full=job/'board-2120'/venue/(coin+'.json')
        assert digest(full)==digest(prior/('app-long-'+venue)/(coin+'.json'))
        book=json.loads(full.read_bytes())
        ctx=json.loads(full.with_name(coin+'_context.json').read_bytes())
        meta[coin]={(a['id'],a['follow'],a['extreme'],a['price'],a['at'],a['version']):a
                    for a in book['notices'] if a['quick'] or a['formal']}
        bg[coin]={b['key']:b for b in ctx['rows']}
        assert ctx['priorVersion']=='chan-prior-1.0'
        past[coin]={b['key']:b for b in ctx['prior']}
    early,formal=load(job,prior,venue)
    first=ms('2021-01-01')
    early=[r for r in early if first<=r.cue.at<END]
    formal=[r for r in formal if first<=r.cue.at<END]
    saved={r.cue.key:record(r,meta[r.cue.coin],bg[r.cue.coin],past[r.cue.coin]) for r in early+formal}
    assert len(saved)==len(early)+len(formal)
    counts=defaultdict(lambda:[0,0])
    source=ms('2025-12-01') if venue=='OKX' else first
    pair_stats=[]
    for j in range(5):
        if j:
            new,otherformals=load(job,prior,venue,j)
        else:
            new,otherformals=early,formal
        candidates=[r for r in new if source<=r.cue.at<END]
        for zone in WINDOWS:
            periods=spans()[zone]
            if periods[0][0]<source:
                continue
            for events in (candidates,otherformals):
                for t in include(events,periods,True):
                    c=t.cue
                    for g in c.group:
                        for s in (BOTH,c.state):
                            for stage in ([c.branch] if c.branch==FORMAL else [QUICK,c.branch]):
                                p=counts['/'.join([zone,g,s,JS[STAGES.index(stage)],str(j)])]
                                p[0]+=int(t.bp>0)
                                p[1]+=1
        if j:
            for branch in (TURN,EXT):
                one=[r for r in early if r.cue.at>=source and r.cue.branch==branch]
                two=[r for r in candidates if r.cue.branch==branch]
                links=overlap(one,two,4*M,True)
                for ia,ib in links.items():
                    x,y=one[ia].cue,two[ib].cue
                    assert x.coin==y.coin and x.price==y.price and x.follow==y.follow and x.point==y.point
                    assert abs(y.at-x.at)<=4*M and y.at%W==j*M
                    saved[x.key]['peers'][j]=[y.at,ticks(two[ib].entry) if two[ib].entry is not None else None,
                                              ticks(two[ib].exit) if two[ib].exit is not None else None,y.state]
                pair_stats.append(dict(平台=venue,分支=branch,偏移=j,可比开始=stamp(source),首报=len(one),异相=len(two),配对=len(links)))
        print(venue,j,len(candidates),flush=True)
    assert info['BTC']==info['ETH']
    serial=sorted(saved.values(),key=lambda r:(r['at'],r['coin'],r['sig'],r['follow']))
    return dict(raw=info['BTC'],start=source,history=serial,phase=counts),pair_stats

def stats(folder,package):
    lookup={v:package[v] for v in VENUES}
    count=0
    for v in VENUES:
        lookup[v].update(stat={},decomp={},ci={})
    for row in read_csv(folder/'主表.csv'):
        t=row['分期']
        if t not in WINDOWS:
            continue
        v=row['平台']
        key='/'.join([t,row['分组'],row['行情'],JS[STAGES.index(row['阶段'])]])
        def num(s):
            return float(row[s]) if row[s] else None
        rec=[num(k) for k in ('顺向','满期','均值bp','命中','命中提前中位','早至少三根','正式点','已提前',
                              '全体平均早分钟','该行情早报命中正式数','由其他行情早报提前数')]
        if spans()[t][0][0]>=lookup[v]['start']:
            assert lookup[v]['phase'].get(key+'/0',[0,0])==rec[:2],(key,rec[:2])
        lookup[v]['stat'][key]=rec
        count+=1
    assert count==len(VENUES)*len(WINDOWS)*len(GROUPS)*len(STATES)*len(STAGES)
    checks=0
    for row in read_csv(folder/'分桶重算.csv'):
        w=row['分期']
        if w not in WINDOWS:
            continue
        venue=row['平台']
        n='/'.join([w,row['分组'],row['行情'],JS[STAGES.index(row['阶段'])],row['偏移分钟']])
        assert lookup[venue]['phase'].get(n,[0,0])==[int(row['顺向']),int(row['满期'])],n
        checks+=1
    for row in read_csv(folder/'同极值配对.csv'):
        key=row['分期']+'/'+row['分组']
        entry=lookup[row['平台']]['decomp'].setdefault(key,[0.,0.])
        entry[0]+=float(row['原减新改时贡献pp'])/4
        entry[1]+=float(row['原减新选点及权重pp'])/4
    for row in read_csv(folder/'分桶区间.csv'):
        key=row['分期']+'/'+row['分组']
        if row['周数'] and int(row['周数'])>=8:
            lookup[row['平台']]['ci'][key]=[float(row['下限pp']),float(row['上限pp'])]
    return count,checks


def build(prior,job,detail,root):
    root.mkdir(parents=True,exist_ok=False)
    payload={'windows':{k:spans()[k] for k in WINDOWS},'end':END}
    pairs=[]
    for venue in VENUES:
        payload[venue],s=raw_slice(prior,job,venue,root)
        pairs.extend(s)
    uni,part=stats(detail,payload)
    table(root/'回放关联.csv',pairs)
    encoded=json.dumps(payload,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('utf-8')
    (root/'events.gz').write_bytes(gzip.compress(encoded,compresslevel=7,mtime=0))
    dump(root/'回放核验.json',dict(统计格=uni,核对相位格=part,原始核验=digest(detail/'指纹.json'),
           记录={v:len(payload[v]['history']) for v in VENUES},
           文件={f.name:digest(f) for f in sorted(root.iterdir()) if f.is_file()}))


def render(folder,target):
    blob=json.loads((folder/'回放核验.json').read_bytes())
    page=(ROOT/'行情错位回放.html').read_text('utf-8')
    for name,sha in blob['文件'].items():
        assert digest(folder/name)==sha
        if name.endswith(('.bin','.gz')):
            marker='{{'+name+'}}'
            assert page.count(marker)==1
            page=page.replace(marker,base64.b64encode((folder/name).read_bytes()).decode('ascii'))
    assert '{{events.gz}}' not in page
    target.parent.mkdir(exist_ok=True,parents=True)
    with target.open('x',encoding='utf-8',newline='\n') as f:
        f.write(page)
    print(target.name,target.stat().st_size,digest(target))


if __name__=='__main__':
    cmd=argparse.ArgumentParser(description=__doc__)
    sub=cmd.add_subparsers(required=True,dest='mode')
    plan=sub.add_parser('data')
    for k in ('prior','job','detail','root'):
        plan.add_argument(k,type=Path)
    pdf=sub.add_parser('render')
    for k in ('root','target'):
        pdf.add_argument(k,type=Path)
    args=cmd.parse_args()
    if not __debug__:
        raise RuntimeError('请启用断言')
    if args.mode=='data':
        build(args.prior,args.job,args.detail,args.root)
    else:
        render(args.root,args.target)
