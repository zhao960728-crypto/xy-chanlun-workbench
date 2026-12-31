"""MVS1。按真实的主收盘和后续分钟冻结快验、限时快验、正式读数，再接处置和价格。"""
from __future__ import annotations
from collections import Counter
import argparse,csv,gzip,json
from pathlib import Path
import numpy as np
from 分型样本 import M,W,END,LAG,COINS,EXT,TURN,FORMAL,read_csv,cue,frame,ms,stamp,digest,dump,table,HIT
from 分型接续 import Q,Route,make_key,write_gzip
from 分钟估计 import load_ticks
from 分钟择时 import Intrabar,Alert,R
from 继续等待 import State,price,outcomes
from 错相时钟 import verify_bars
from 量价底稿 import base,minute_files,KNOWN,original,CODE,VENUES,RAW
from 量价因子 import factors,ALL_COL

CAP='限一根'
PLANS=(Q,CAP,R)
FORM='正式'
CUES='快验'
BURN=ms('2020-01-01')


def frozen(folder,bars,ticks,coin):
    """所有可能的时钟并行向前运行。选择规则只接收 Q 当时的因子。"""
    stop=int(ticks[-1,0])+M
    start=int(ticks[0,0])
    assert stop==int(bars[-1,0])+W
    routes={}
    visible={}
    scores={}
    signals={i:{} for i in PLANS}
    empty=np.full((5,4),np.nan)
    first=set()
    for seq,r in enumerate(read_csv(folder/(coin+'.csv'))):
        at=int(r['at'])
        if at>stop:break
        assert seq==int(r['seq']) and int(r['seen'])<=at
        key=(coin,r['id'],int(r['follow']))
        j=(at-start)//M-1
        opened=r['firstQuick']=='1'
        # 独立重算快验阈值，禁止借用事后结局。
        ext=r['eligible']=='1' and int(r['span'])>=4 and r['extending']=='1'
        turn=r['eligible']=='1' and r['opposite']=='1'
        valid=(ext and float(r['move'])>=2.5) or (turn and float(r['move'])>=1.25)
        assert valid==(r['quick']=='1') and opened==(valid and key not in first)
        if opened:
            first.add(key)
            c=cue(coin,bars,r,EXT if ext else TURN)
            assert key==make_key(c) and key not in routes
            routes[key]=rt,wait=Route.launch(c,r),Intrabar(r,c,ticks[j])
            visible[seq]=c
            scores[key]=factors(c,bars[:c.idx+1])
            signals[Q][key]=Alert(seq,at,'原生延伸' if ext else '原生分型')
        elif key in routes:
            if key in signals[R] and key in signals[CAP]:continue
            rt,wait=routes[key]
            rt.see(r)
        else:continue
        # 只推进当前收盘及随后的四根已收分钟。下一个主收盘以新候选版本为准。
        wait.observe(r,rt,opened,ticks[j:j+5],empty)
        if R in wait.record and key not in signals[R]:
            notice=wait.record[R]
            assert notice.seq==seq and at<=notice.when<at+W
            signals[R][key]=notice
            if seq not in visible:visible[seq]=cue(coin,bars,r,rt.base.branch)
        if key not in signals[CAP] and at-rt.base.at<=LAG:
            if 1 in rt.fired:
                which,why=rt.fired[1]
                assert which==seq
                signals[CAP][key]=Alert(seq,at,why)
            if R in wait.record:
                a=wait.record[R]
                if a.when<=rt.base.at+LAG and (key not in signals[CAP] or a.when<=signals[CAP][key].when):
                    signals[CAP][key]=a
            if key in signals[CAP] and seq not in visible:visible[seq]=cue(coin,bars,r,rt.base.branch)
    strict={}
    for r in read_csv(folder/(coin+'_formal.csv')):
        if int(r['at'])>stop:break
        c=cue(coin,bars,r,FORMAL)
        assert c.key_at not in strict
        strict[c.key_at]=(c,factors(c,bars[:c.idx+1]))
    return signals,visible,scores,strict


def zipped(path):
    with gzip.open(path,'rt',encoding='utf-8-sig',newline='') as stream:
        yield from csv.DictReader(stream)


def ref(venue,coin,shift):
    result={}
    spec=original(venue)
    for suffix in ('发报','计价'):
        f=KNOWN/venue/f'{shift}-{coin}-{suffix}.csv.gz'
        assert spec['输出'][f.name]==digest(f)
        for r in zipped(f):
            if r['方案'] not in (Q,R):continue
            key=(coin,r['编号'],int(r['跟随']))
            k=r['方案'],key
            if suffix=='发报':
                assert k not in result
                result[k]=[r,None]
            else:result[k][1]=r
    return result


def identity(c,stage,num):
    return dict(阶段=stage,币=c.coin,编号=c.sig,跟随=c.follow,点型=c.point,点类=c.family,方向=c.side,
         分支=c.branch,行情=c.state,强弱=c.z,时刻=c.at,版本=c.version,极值时=c.extreme,极值价=c.price,
         收盘=c.close,记录=num)


def feat(f):
    return {k:None if f is None else round(f[k],12) for k in ALL_COL}


def bill(at,side,ticks):
    i=(at-int(ticks[0,0]))//M
    assert 0<i<=len(ticks)
    if i+32>len(ticks):return {}
    entry=float(ticks[i,1]);close=float(ticks[i+29,4])
    late=float(ticks[i+2,1]);after=float(ticks[i+31,4])
    assert int(ticks[i,0])==at and int(ticks[i+29,0])+M==at+30*M
    return dict(次开=entry,终点=close,顺向=int(side*(close-entry)>0),方向bp=round(side*10000*(close-entry)/entry,8),
        迟两分同止=int(side*(close-late)>0),迟两分等长=int(side*(after-late)>0))


def grade(venue,coin,shift,folder,ticks,data):
    signals,visible,scores,strict=data
    stop=int(ticks[-1,0])+M
    answer=outcomes(folder,coin,stop)
    refrows=ref(venue,coin,shift)
    unique={p:set() for p in PLANS}
    out=[];logs=[];pairs=0
    for key,notice in signals[Q].items():
        q=visible[notice.seq]
        n=len(out)
        d=identity(q,CUES,n)
        out.append({**d,**feat(scores[key])})
        both={}
        for plan in PLANS:
            a=signals[plan].get(key)
            if plan in (Q,R):
                w,b=refrows.pop((plan,key))
                assert bool(w['发报毫秒'])==bool(a) and bool(a)==bool(b)
                assert w['点型']==q.point and w['原行情']==q.state and w['首报分支']==q.branch
                assert int(w['原毫秒'])==q.at
            if not a:continue
            c=visible[a.seq]
            diff=(a.when-q.at)//M
            assert diff>=0 and q.point==c.point
            if plan==CAP:
                assert diff<=240
                if diff>5:assert a.action=='重新达标'
            state=State(diff,c,a.when,a.action,None)
            x=price(state,ticks,answer,q.at)
            m=x.mark
            if m.hit:
                assert m.link in strict and m.link not in unique[plan] and 0<m.lead<=240
                unique[plan].add(m.link)
            binfo=bill(a.when,c.side,ticks)
            if plan in (Q,R):
                assert (int(w['发报毫秒']),int(w['主收盘毫秒']),int(w['版本']),int(w['极值毫秒']),float(w['极值价']),w['动作'])==(
                        a.when,c.at,c.version,c.extreme,c.price,a.action)
                assert m.outcome==b['处置'] and m.resolution==(int(b['处置毫秒']) if b['处置毫秒'] else None)
                if binfo:
                    assert all(float(b[k])==v for k,v in binfo.items() if k not in ('顺向','方向bp'))
                    assert binfo['顺向']==int(float(b['方向bp'])>0) and abs(binfo['方向bp']-float(b['方向bp']))<1e-6
                    pairs+=1
            both[plan]=binfo
            # 延迟后的同止只取 Q 的原终点，绝不把它用于本次选择。
            same=(int(c.side*(both[Q]['终点']-binfo['次开'])>0) if diff<30 else 0) if binfo else None
            logs.append(dict(记录=n,方案=plan,发报=a.when,主钟=c.at,版本=c.version,极值时=c.extreme,
              极值价=c.price,动作=a.action,处置=m.outcome,处置时=m.resolution,提前=m.lead,多等=diff,
              同止=same,**binfo))
    assert not refrows
    for c,f in strict.values():
        n=len(out)
        out.append({**identity(c,FORM,n),**feat(f)})
        logs.append(dict(记录=n,方案=FORM,发报=c.at,主钟=c.at,版本=c.version,极值时=c.extreme,极值价=c.price,
                         动作=FORMAL,处置=FORM,处置时=c.at,提前=0,多等=0,同止=None,**bill(c.at,c.side,ticks)))
    return out,logs,pairs


def verify_cut(folder,coin,five,ticks,all_data,utc):
    n=(utc-int(ticks[0,0]))//W
    end=int(five[n-1,0])+W
    assert 240<=n<len(five)
    test=frozen(folder,five[:n],ticks[:5*n],coin)
    full,view,scores,strict=all_data
    short,subset,partial,seen=test
    count=0
    for p in PLANS:
        assert short[p]=={k:a for k,a in full[p].items() if a.when<=end}
        count+=len(short[p])
    assert {k:v for k,v in strict.items() if k[-1]<=end}==seen
    assert all(scores[k]==x for k,x in partial.items())
    assert all(view[k]==v for k,v in subset.items())
    return dict(截止=end,首报时钟=count,特征=len(partial),正式=len(seen))


def run(job,out,raw=RAW,venues=VENUES,offsets=range(5)):
    out.mkdir(parents=True,exist_ok=False)
    checks=[];cuts=[]
    for venue in venues:
        for sym in COINS:
            sequence,start=minute_files(venue,sym,raw)
            spec=original(venue)
            assert {p.name:digest(p) for p in sequence}==spec['分钟'][sym]
            rawtick=load_ticks(sequence,start)
            for shift in offsets:
                folder=base(job,venue)/str(shift)
                for suffix in ('_bars.csv','.csv','_formal.csv','_outcomes.csv'):
                    assert digest(folder/(sym+suffix))==spec['输入'][f'{shift}/{sym}{suffix}']
                bars=frame(folder/(sym+'_bars.csv'))
                tick=rawtick[shift:shift+5*len(bars)]
                verify_bars(tick,bars)
                sample=frozen(folder,bars,tick,sym)
                label=dict(平台=venue,币=sym,偏移=shift)
                if shift in (0,4):
                    for limit in (ms('2023-01-01'),ms('2026-09-01')):
                        cuts.append({**label,**verify_cut(folder,sym,bars,tick,sample,limit)})
                events,bills,verified=grade(venue,sym,shift,folder,tick,sample)
                name=f'{venue}-{shift}-{sym}'
                items={}
                for mark,rows in (('特征',events),('计价',bills)):
                    f=out/(name+'-'+mark+'.csv.gz')
                    write_gzip(f,rows)
                    items[mark]=digest(f)
                checks.append({**label,'五分':len(bars),'全事件':len(events),'快验':len(sample[0][Q]),
                               '正式':len(sample[3]),'时钟和原价复核':verified,**items})
                print(name,len(events),len(bills),verified,flush=True)
                del sample,bars,tick,events,bills
            del rawtick
    table(out/'时点截断.csv',cuts)
    table(out/'全量核对.csv',checks)
    summary={k:sum(r[k] for r in checks) for k in ('五分','全事件','快验','正式','时钟和原价复核')}
    dump(out/'样本检查.json',dict(版本='MVS1',**summary,前缀=len(cuts),程序={s:digest(CODE/s) for s in
        ['量价因子.py','量价样本.py','量价底稿.py','分钟择时.py','继续等待.py','分型接续.py','分型样本.py']}))
    print('PASS',summary,len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cmd=argparse.ArgumentParser(description=__doc__)
    for item in ('job','out'):cmd.add_argument(item,type=Path)
    cmd.add_argument('--raw',type=Path,default=RAW)
    cmd.add_argument('--venues',nargs='+',choices=VENUES,default=VENUES)
    cmd.add_argument('--offsets',nargs='+',type=int,default=list(range(5)),choices=range(5))
    run(**vars(cmd.parse_args()))
