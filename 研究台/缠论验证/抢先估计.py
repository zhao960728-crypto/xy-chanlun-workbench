"""A12 原价判断。只从 E、原生临收 L 和原快验 Q 的首次可见流产生动作。"""
from __future__ import annotations
from pathlib import Path
import argparse,json
from collections import defaultdict,Counter
from 取价敏感 import (np,WARM,M,W,END,LAG,DAY,COINS,VENUES,RAW,minute_files,original,base,frame,load_ticks,verify_bars,
                 dense,fit_predict,dump,table,digest,stamp,ms,zipped,write_gzip)
CODE=Path(__file__).resolve().parent
STUDY=CODE.parents[1]/'work/strength-20261227'
PLANS=('Q','L逐分','R10','R10L','双风险','早价','临价','A12')
CUT=ms('2025-07-19')+19*60*M+22*M


def checked(folder,file,scope='输出'):
    info=json.loads((folder/'核验.json').read_bytes())
    assert digest(folder/file)==info[scope][file]
    return zipped(folder/file)


def stream(study,v,c):
    src=study/'risk-edge'/'计分'
    streams=[]
    for s in range(5):
        decisions={x['序号']:x for x in checked(src/'前推',f'{v}-{s}-决策.csv.gz') if x['币']==c}
        for x in checked(src/'时钟',f'{v}-{s}-{c}-机会.csv.gz'):
            d=decisions.pop(x['序号'])
            assert all(x[k]==d[k] for k in ('编号','跟随','时间','点型'))
            streams.append(dict(币=c,偏移=s,编号=x['编号'],跟随=x['跟随'],时间=int(x['时间']),方向=2*int(x['买'])-1,来源='E',
                              版本=x['版本'],极值时=x['极值时'],极值价=x['极值价'],收盘=x['收盘'],
                              R10=int(d['R10']),结构低险=int(d['S低险'] or 0)))
        assert not decisions
        for x in checked(study/'l4-release'/'closefull',f'完整/{v}/{s}-{c}.csv.gz','文件'):
            if x['quick']=='1':source='Q'
            elif x['used'] and x['trial']=='1':source='L'
            else:continue
            streams.append(dict(币=c,偏移=s,编号=x['id'],跟随=x['follow'],时间=int(x['at']),方向=int(x['side']),来源=source,
                              版本=x['version'],极值时=x['extreme'],极值价=x['price'],收盘=x['close'],R10=0,结构低险=0))
    streams.sort(key=lambda a:(a['时间'],a['偏移'],a['编号'],a['跟随']))
    assert len({(r['偏移'],r['编号'],r['跟随'],r['来源']) for r in streams})==len(streams)
    return streams


def predict(bars,ticks,input,v,c,s,through):
    n=(through-int(bars[0,0]))//W
    assert n<=len(bars)
    bars=bars[:n];ticks=ticks[:5*n]
    t,x,k,_=dense(bars,ticks)
    assert t[-1]<=through<t[-1]+W
    # 两个普通目标，均严格在隔离日以前。正数用作抢先参考，标签不进入当前决策。
    i=5*(np.arange(WARM,n-7)+1)
    labels=np.full((n-WARM,3),np.nan)
    labels[:-7,2]=np.sign(ticks[i+29,4]-ticks[i,1])
    labels[:-7,1]=np.sign(ticks[i+34,4]-ticks[i+5,1])
    labels[:-7,0]=labels[:-7,2]-labels[:-7,1]
    orders=[(r['时间'],r['方向'],j) for j,r in input if r['时间']<=through]
    values,_=fit_predict(t,x,k,labels,orders,v,c,s)
    out={}
    for _,_,j in orders:
        item=values.get((j,'全量价'))
        if not item:
            out[j]=(None,None,None,None,None)
        else:
            (diff,late,now),_,q,trained=item
            assert abs((now-late)-diff)<1.51e-10 and trained+DAY+LAG<q
            out[j]=(now,late,diff,q,trained)
    return out


def act(incoming):
    sent=defaultdict(set)
    outputs=[]
    for r in incoming:
        k=(r['偏移'],r['编号'],r['跟随'])
        now=r['当时报向']
        early=r['R10'] and r['结构低险']
        use=now is not None and r['原减迟']>0
        if r['来源']=='Q':g=set(PLANS)
        elif r['来源']=='E':
            g=set()
            if r['R10']:g.update(('R10','R10L'))
            if early:g.add('双风险')
            if early and use:g.update(('早价','A12'))
        else:
            assert r['来源']=='L'
            g={'L逐分','R10L','双风险','早价'}
            if now is not None and now>0:g.update(('临价','A12'))
        assert 'Q' not in sent[k]
        fresh=g-sent[k]
        sent[k].update(g)
        outputs.append(r|{'方案':' '.join(p for p in PLANS if p in fresh)})
    return outputs


def validate_prices(tape,first,data,job,v,c):
    from 取价敏感 import MAINCASE,SAME
    qs={}
    for s in range(5):
        rows={r['记录']:r for r in zipped(job/'window9'/f'{v}-{s}-{c}-逐次.csv.gz')}
        for r in zipped(job/'relatives'/f'{v}-{s}-同类.csv.gz'):
            if r['币']!=c or r['阶段']!='快验':continue
            w=rows[r['记录']]
            k=(s,r['编号'],r['跟随'])
            assert k not in qs
            qs[k]=w
    for r in data:
        t=r['时间'];i=(t-first)//M
        assert tape[i-1,0]+M==t and tape[i-1,4]==float(r['收盘'])
        if t<=END-LAG:
            moves=[]
            for h in (0,2,5):
                d=tape[i+h+29,4]-tape[i+h,1]
                moves.append(int(d*r['方向']>0))
                r[f'开{h}']=round(tape[i+h,1]*100)
                r[f'收{h+30}']=round(tape[i+h+29,4]*100)
            r['方向组合']=''.join(str(x) for x in moves)
        else:r.update(开0=None,收30=None,开2=None,收32=None,开5=None,收35=None,方向组合=None)
        if r['来源']=='Q':
            q=qs.pop((r['偏移'],r['编号'],r['跟随']))
            assert int(q['时刻'])==t
            if q['D2']:assert abs(float(q['D2'])-r['当时报向'])<=1.1e-10
            else:assert r['当时报向'] is None
            if t<=END-LAG:assert r['方向组合']==''.join(q['顺向组合'][SAME[j]] for j in (0,2,4))
    assert not qs


def run(job,out,study=STUDY,raw=RAW):
    out.mkdir(exist_ok=False,parents=True)
    cuts=[];counts=[]
    for v in VENUES:
        allrows=[]
        for c in COINS:
            src=stream(study,v,c)
            paths,first=minute_files(v,c,raw)
            assert {p.name:digest(p) for p in paths}==original(v)['分钟'][c]
            tape=load_ticks(paths,first)
            values={};pieces={}
            for s in range(5):
                inp=[(j,x) for j,x in enumerate(src) if x['时间']//M%5==s]
                path=base(job/'reflow',v)/str(s)/(c+'_bars.csv')
                assert digest(path)==original(v)['输入'][f'{s}/{c}_bars.csv']
                bars=frame(path);minutes=tape[s:s+len(bars)*5]
                verify_bars(minutes,bars)
                full=predict(bars,minutes,inp,v,c,s,END)
                part=predict(bars,minutes,inp,v,c,s,CUT)
                assert set(part)=={j for j,r in inp if r['时间']<=CUT}
                for j,row in part.items():
                    assert all((i==k or (i is not None and k is not None and abs(i-k)<=1.1e-10)) for i,k in zip(row,full[j],strict=True))
                values.update(full);pieces.update(part)
                cuts.append(dict(平台=v,币=c,实际起点=s,截止=CUT,核对=len(part)))
                print(v,c,s,len(part),len(full),flush=True)
            assert len(values)==len(src)
            def apply(scores):
                return act([src[j]|dict(实际起点=src[j]['时间']//M%5,当时报向=row[0],迟五分报向=row[1],原减迟=row[2],
                                  估计季初=row[3],训练止=row[4]) for j,row in sorted(scores.items())])
            data=apply(values);part=apply(pieces)
            assert all(x['方案']==y['方案'] and x['编号']==y['编号'] and x['时间']==y['时间'] for x,y in
                       zip(part,[r for r in data if r['时间']<=CUT],strict=True))
            # 首次发报已锁定，以下才核验价格。
            validate_prices(tape,first,data,job,v,c)
            allrows.extend(data)
            del tape,bars,minutes
        for s in range(5):
            seq=sorted((r for r in allrows if r['偏移']==s),key=lambda r:(r['时间'],r['币'],r['编号'],r['跟随']))
            baseline={}
            for r in checked(study/'risk-edge'/'计分'/'首报',f'{v}-{s}-首报.csv.gz'):
                for p in r['方案'].split():
                    if p in PLANS:baseline[p,r['编号'],r['跟随']]=(r['来源'],int(r['时间']))
            for r in seq:
                for p in r['方案'].split():
                    if p in PLANS[:4]:assert baseline.pop((p,r['编号'],r['跟随']))==(r['来源'],r['时间'])
            assert not baseline
            actual=Counter(x['来源'] for x in seq)
            counts.append(dict(平台=v,偏移=s,**actual,实际抢先=sum(r['来源']=='E' and 'A12' in r['方案'] for r in seq),
                            实际临收=sum(r['来源']=='L' and 'A12' in r['方案'] for r in seq)))
            write_gzip(out/f'{v}-{s}-动作.csv.gz',seq)
    assert [sum(a[k] for a in counts) for k in ('Q','E','L')]==[109996,54972,3447] and len(cuts)==20
    table(out/'首报统计.csv',counts);table(out/'物理截断.csv',cuts)
    dump(out/'核验.json',dict(版本='A12',截断=len(cuts),方案=PLANS,程序=digest(Path(__file__)),
        输出={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('A12_MARK_PASS',counts)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',type=Path);p.add_argument('--studies',type=Path,default=STUDY)
    p.add_argument('--raw',type=Path,default=RAW)
    args=p.parse_args()
    run(args.job,args.out or args.job/'ahead12',args.studies,args.raw)
