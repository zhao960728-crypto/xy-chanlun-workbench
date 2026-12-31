"""研究回放页二。由 1m 底稿、G2 逐刻试算和实际正式账本生成可离线检查的分钟时间线。"""
from __future__ import annotations
import argparse,base64,csv,gzip,json
from pathlib import Path
from collections import Counter
import numpy as np
from 分型样本 import (M,W,END,LAG,COINS,VENUES,HIT,load_coin,read_csv,spans,
    ms,digest,dump)
from 分钟择时 import Q,D1,F,R,G
from 分钟估计 import files,load_ticks
from 行情回放页 import pack,ticks

BEGIN=ms('2021-01-01')
FIRST=BEGIN-1440*M
PLANS={Q:'q',D1:'d',F:'f',R:'r',G:'g'}
STEPS=('q','d','f','r','g')
HERE=Path(__file__).resolve().parent


def cents(s):
    return ticks(float(s)) if s not in (None,'') else None


def build_venue(venue,job,prior,cache,calc,output):
    center=job/'x1/phase/OKX/0' if venue=='OKX' else job/'stream'/venue
    prices=center if venue=='OKX' else prior/'long-Binance'
    start=ms('2020-01-01' if venue=='OKX' else '2020-09-01')
    facts=json.loads((calc/'指纹.json').read_bytes())
    assert facts['平台']==venue and all(digest(calc/k)==v for k,v in facts['输出'].items())
    output.mkdir(parents=True,exist_ok=False)
    q=[];formal=[];prior_at={};original={}
    contract={};priced={}
    for coin in COINS:
        early,strict=load_coin(center,prices,coin)
        ids={e.cue.seq:e for e in early}
        for row in read_csv(center/(coin+'.csv')):
            if int(row['seq']) not in ids:
                continue
            c=ids[int(row['seq'])].cue
            key=c.sig,c.follow
            assert key not in original
            original[key]=c
            prior_at[key]=str(row['atr'])
        for f in strict:
            c=f.cue
            if not BEGIN<=c.at<END:
                continue
            formal.append(dict(coin=coin,point=c.point,family=c.family,side=c.side,at=c.at,
                       id=c.sig,follow=c.follow,ext=c.extreme,price=ticks(c.price),state=c.state,bp=f.bp))
        paths=files(cache,venue,coin)
        data=load_ticks(paths,start)[(FIRST-start)//M:]
        assert int(data[0,0])==FIRST and int(data[-1,0])+M==END and len(data)==(END-FIRST)//M
        filename=coin+'.bin'
        (output/filename).write_bytes(pack(data))
        priced[coin]=np.rint(data[:,[1,4]]*100).astype('<i4')
        print('分钟价量',venue,coin,len(data),(output/filename).stat().st_size,flush=True)
        contract[coin]=dict(count=len(data),file=filename,sources={f.name:digest(f) for f in paths})
        del data
    keyed={}
    with gzip.open(calc/'逐次.csv.gz','rt',encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            plan=PLANS.get(row['方案'])
            if not plan:
                continue
            key=row['编号'],int(row['跟随'])
            c=original[key]
            assert int(row['原毫秒'])==c.at and c.coin==row['币'] and c.version==int(row['原版'])
            item=keyed.get(key)
            if item is None:
                item=keyed[key]=dict(coin=c.coin,id=c.sig,follow=c.follow,point=c.point,side=c.side,family=c.family,
                    at=c.at,state=c.state,reg=row['原有向'],atr=prior_at[key],branch=c.branch,z=c.z,plans={})
            assert plan not in item['plans']
            if not row['发报毫秒']:
                item['plans'][plan]=None
                continue
            t=int(row['发报毫秒'])
            res=int(row['处置毫秒']) if row['处置毫秒'] else None
            assert t>=c.at and (res is None or t<res<=t+LAG)
            status=row['处置']
            desc=dict(at=t,main=int(row['主收盘毫秒']),v=int(row['版本']),ext=int(row['极值毫秒']),p=cents(row['极值价']),
                      action=row['动作'],resolved=res,status=status,win=status==HIT,op=cents(row['次开']),cl=cents(row['终点']),
                      value=float(row['触发估计']) if row['触发估计'] else None)
            assert desc['main']<=t<desc['main']+W and desc['main']%W==0
            if desc['op'] is not None:
                move=c.side*10000*(desc['cl']-desc['op'])/desc['op']
                assert abs(move-float(row['方向bp']))<1e-8
                if t>=FIRST:
                    j=(t-FIRST)//M
                    prices=priced[c.coin]
                    assert desc['op']==prices[j,0] and desc['cl']==prices[j+29,1]
                    if j+32<=len(prices):
                        desc['delay']=[int(prices[j+2,0]),int(prices[j+31,1])]
            else:
                assert t+30*M>END
            item['plans'][plan]=desc
    assert len(keyed)==len(original)
    forecasts={};limit=540
    for obj in keyed.values():
        assert set(obj['plans'])==set(STEPS)
        if any(v and v['at']>=BEGIN for v in obj['plans'].values()):
            assert obj['at']>=FIRST+60*M
            q.append(obj)
    q.sort(key=lambda x:(x['at'],x['coin'],x['id'],x['follow']))
    formal.sort(key=lambda x:(x['at'],x['coin'],x['id'],x['follow']))
    counts=Counter()
    slots={(f['id'],f['follow'],f['ext'],f['price'],f['at']) for f in formal}
    for obj in q:
        for tag,m in obj['plans'].items():
            if m:
                counts[tag]+=1
                if m['at']+LAG<=END:
                    assert 'delay' in m
                limit=max(limit,(m['at']-obj['at'])//M+240)
                if m['win'] and m['resolved']>=BEGIN:
                    assert (obj['id'],obj['follow'],m['ext'],m['p'],m['resolved']) in slots
            else:
                counts['未发']+=1
    for r in read_csv(calc/'配对.csv'):
        if r['方案'] in PLANS and r['早报下限pp']:
            forecasts[r['分期']+'/'+PLANS[r['方案']]]=[float(r['早报下限pp']),float(r['早报上限pp'])]
    payload=dict(q=q,formal=formal,limits=forecasts,limit=limit)
    compressed=gzip.compress(json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8'),compresslevel=6,mtime=0)
    (output/'events.gz').write_bytes(compressed)
    dump(output/'输入.json',dict(平台=venue,初始=FIRST,原始分钟开始=start,截止=END,信号=len(q),正式=len(formal),
          事件=dict(counts),结果=digest(calc/'指纹.json'),价量=contract,生成程序=digest(Path(__file__)),
          文件={p.name:digest(p) for p in sorted(output.iterdir())}))
    print(venue,len(q),len(formal),counts,flush=True)


def add_edge(raw,venue,edge):
    """给已冻结的五套逐次时钟补入独立核过的 .NET 收盘越界。"""
    tag=venue[0]
    src=edge/('wing1'+tag)
    ref=edge/('u1'+tag)
    cfg=json.loads((src/'分钟盘面验收.json').read_bytes())
    assert cfg['交易所']==venue and cfg['越界账本']==digest(ref/'指纹.json')
    compare=json.loads((ref/'指纹.json').read_bytes())
    assert compare['输出']['配对.csv']==digest(ref/'配对.csv')
    payload=json.loads(gzip.decompress(raw))
    def key(x):return x['id'],x['follow']
    q={key(x):x for x in payload['q']}
    assert len(q)==len(payload['q'])
    formal={(f['id'],f['follow'],f['ext'],f['price'],f['at']) for f in payload['formal']}
    for x in q.values():
        assert set(x['plans'])==set(STEPS)
        x['plans']['e']=None
    for coin in COINS:
        f=src/(coin+'.json')
        assert cfg['输出'][coin]==digest(f)
        doc=json.loads(f.read_bytes())
        clock=doc['edge']
        assert clock['version']=='chan-edge-1.0'
        resolved={r['key']:r for r in clock['outcomes']}
        paths={r['key']:r for r in clock['paths']}
        delayed={r['key']:r for r in clock['delayed']}
        for r in clock['notices']:
            i=r['key'];t=r['at']
            if key(r) not in q:
                assert t<BEGIN
                continue
            x=q[key(r)]
            assert x['coin']==coin and r['earlyAt']==x['at'] and r['earlyRegime']==x['state']
            assert x['plans']['e'] is None and r['side']==x['side'] and r['name']==x['point']
            assert x['at']<=r['mainAt']<=t<r['mainAt']+W
            out=resolved.get(i);path=paths.get(i);late=delayed.get(i)
            desc=dict(at=t,main=r['mainAt'],v=r['version'],ext=r['extreme'],p=ticks(r['price']),
                action=r['action'],resolved=out['at'] if out else None,status=out['status'] if out else '',
                win=bool(out and out['status']==HIT),op=ticks(path['entry']) if path else None,
                cl=ticks(path['finish']) if path else None,value=None)
            if r['action']=='分钟收破':
                hi,lo=ticks(r['standardHigh']),ticks(r['standardLow'])
                close=ticks(r['close'])
                assert hi>lo and (close<lo if x['side']==1 else close>hi)
                desc['bounds']=[lo,hi]
            if late:
                assert path and late['same']==path['finish']
                desc['delay']=[ticks(late['entry']),ticks(late['finish'])]
            if desc['win']:
                assert (*key(x),desc['ext'],desc['p'],desc['resolved']) in formal
            if t+LAG<=END:
                assert out and path and late
            x['plans']['e']=desc
            payload['limit']=max(payload['limit'],(t-x['at'])//M+240)
    for r in read_csv(ref/'配对.csv'):
        if r['方案']=='收盘越界' and r['对照']==Q and r['下限pp']:
            payload['limits'][r['分期']+'/e']=[float(r['下限pp']),float(r['上限pp'])]
    print('增加收盘越界',venue,sum(x['plans']['e'] is not None for x in q.values()),flush=True)
    return gzip.compress(json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode(),
                         compresslevel=6,mtime=0)


def render(inputs,target,edge=None):
    template=(HERE/'分钟时钟.html').read_text('utf8')
    metadata={'first':FIRST,'end':END,'windows':spans(),'venues':[],'edge':bool(edge)}
    snippets=[]
    for market in inputs:
        cfg=json.loads((market/'输入.json').read_bytes())
        name=cfg['平台']
        assert name in VENUES and name not in metadata['venues']
        assert cfg['初始']==FIRST and cfg['截止']==END
        metadata['venues'].append(name)
        for k,d in cfg['文件'].items():
            f=market/k
            assert digest(f)==d
            if k not in ('BTC.bin','ETH.bin','events.gz'):
                continue
            label=name+'-'+k.split('.')[0]
            content=f.read_bytes()
            if edge and k=='events.gz':content=add_edge(content,name,edge)
            snippets.append('<script type="application/octet-stream" id="'+label+'">'+
                        base64.b64encode(content).decode('ascii')+'</script>')
    assert template.count('{{metadata}}')==1 and template.count('{{data}}')==1
    template=template.replace('{{metadata}}',json.dumps(metadata,ensure_ascii=False,separators=(',',':')))
    target.parent.mkdir(exist_ok=True,parents=True)
    with target.open('x',encoding='utf-8',newline='\n') as fp:
        a,b=template.split('{{data}}')
        fp.write(a)
        for block in snippets:
            fp.write(block+'\n')
        fp.write(b)
    print(target.name,target.stat().st_size,digest(target))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('请启用断言')
    cmd=argparse.ArgumentParser(description=__doc__)
    sub=cmd.add_subparsers(required=True,dest='part')
    gen=sub.add_parser('data')
    gen.add_argument('venue',choices=VENUES)
    for key in ('job','prior','cache','calc','output'):
        gen.add_argument(key,type=Path)
    draw=sub.add_parser('render')
    draw.add_argument('target',type=Path)
    draw.add_argument('inputs',type=Path,nargs='+')
    draw.add_argument('--edge',type=Path,help='带 wing1B/O、u1B/O 的完整复算目录')
    args=cmd.parse_args()
    if args.part=='render':
        render(args.inputs,args.target,args.edge)
    else:
        build_venue(args.venue,args.job,args.prior,args.cache,args.calc,args.output)
