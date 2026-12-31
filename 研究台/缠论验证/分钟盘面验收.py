"""将 .NET 盘面从完整原分钟重建的提示与独立的研究账本核对。给出 --edge 时加验收盘越界。"""
from __future__ import annotations
import argparse,csv,json,gzip
from collections import Counter
from decimal import Decimal
from pathlib import Path
import numpy as np
from 分型底稿 import launch
from 分型样本 import M,W,COINS,END,digest,dump,ms
from 分钟估计 import files,load_ticks
from 分钟择时 import Q,D1,F,R

PLANS={'quick':Q,'tier':D1,'turn':F,'minute':R}


def check_edge(exported,folder,coin,raw,start,totals):
    book=exported['edge']
    assert book['version']=='chan-edge-1.0'
    notices=book['notices']
    assert all(x['at']<=y['at'] for x,y in zip(notices,notices[1:]))
    rec={(x['id'],x['follow']):x for x in notices}
    assert len(rec)==len(notices)
    others=exported['origin']+exported['minute']['notices']
    assert len({v['key'] for v in others+notices})==len(others)+len(notices)
    prices={p['key']:p for p in book['paths']}
    delay={p['key']:p for p in book['delayed']}
    result={p['key']:p for p in book['outcomes']}
    assert len(prices)==len(book['paths']) and len(delay)==len(book['delayed']) and len(result)==len(book['outcomes'])
    def read(name,plans):
        with gzip.open(folder/(name+'.csv.gz'),'rt',encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                if r['币']==coin and r['方案'] in plans:
                    yield (r['编号'],int(r['跟随'])),r
    q=dict(read('首报',[Q]))
    act=dict(read('处置',['收盘越界']))
    assert q.keys()>=rec.keys()==act.keys()
    totals['越界未发']=len(q)-len(rec)
    for k,r in read('首报',['收盘越界']):
        n=rec.pop(k)
        t=n['at'];key=n['key']
        a=act.pop(k)
        j=(t-start)//M
        assert t==int(r['发报毫秒'])==int(a['发报毫秒']) and t==raw[j-1,0]+M
        assert n['seen']<=n['mainAt']==int(r['主收盘毫秒'])<=t<n['mainAt']+W
        assert n['version']==int(r['版本']) and n['price']==float(r['极值价']) and n['extreme']==int(r['极值毫秒'])
        assert n['plan']=='edge' and n['action']==r['动作'] and n['name']==r['点型']
        assert n['earlyAt']==int(q[k]['发报毫秒']) and n['earlyVersion']==int(q[k]['版本']) and n['earlyRegime']==q[k]['行情']
        assert n['close']==raw[j-1,4] and n['minuteHigh']==raw[j-1,2] and n['minuteLow']==raw[j-1,3]
        if r['动作']=='分钟收破':
            lo=(n['mainAt']-start)//M
            assert 1<=j-lo<=4
            high=n['standardHigh'];low=n['standardLow']
            assert high==int(r['标准高'])/1e6 and low==int(r['标准低'])/1e6
            b=raw[lo:j]
            if n['side']>0:
                assert b[:,2].max()<high and b[:,3].min()>n['price'] and np.all(b[:-1,4]>=low) and b[-1,4]<low
            else:
                assert b[:,3].min()>low and b[:,2].max()<n['price'] and np.all(b[:-1,4]<=high) and b[-1,4]>high
            totals['越界柱内']+=1
        else:
            assert n['mainAt']==t and n.get('standardHigh') is None and n.get('standardLow') is None
        if a['处置毫秒']:
            o=result.pop(key)
            assert t<o['at']==int(a['处置毫秒'])<=t+240*M and o['status']==a['处置']
            totals['越界处置']+=1
        if t+30*M<=END:
            p=prices.pop(key)
            assert p['at']==t+30*M and p['entry']==float(a['次开'])==raw[j,1] and p['finish']==float(a['终点'])==raw[j+29,4]
            assert abs(p['move']*1e4-float(a['方向bp']))<1e-8
            totals['越界取价']+=1
        if t+32*M<=END:
            d=delay.pop(key)
            assert d['at']==t+32*M and d['entry']==raw[j+2,1] and d['same']==raw[j+29,4] and d['finish']==raw[j+31,4]
            for tag,field in [('两分同止','same'),('两分等长','finish')]:
                assert ((d[field]-d['entry'])*n['side']>0)==bool(int(a[tag]))
            totals['越界迟两分']+=1
        totals['收盘越界']+=1
    assert not any((rec,act,prices,result,delay))


def check(source,venue,coin,start,calc,paths,edge_folder=None):
    exported=json.loads(source.read_bytes())
    book=exported['minute']
    assert book['version']=='chan-minute-1.0'
    assert exported['begin']==start and exported['end']==END
    event=exported['origin']+book['notices']
    index={(e['id'],e['follow'],PLANS[e['plan']]):e for e in event}
    assert len(index)==len(event)==len(set(e['key'] for e in event))
    assert all(x['at']<=y['at'] for x,y in zip(book['notices'],book['notices'][1:]))
    outcomes={p['key']:p for p in book['outcomes']}
    prices={p['key']:p for p in book['paths']}
    delay={p['key']:p for p in book['delayed']}
    assert len(outcomes)==len(book['outcomes']) and len(prices)==len(book['paths']) and len(delay)==len(book['delayed'])
    raw=load_ticks(paths,start)
    assert len(raw)==exported['count']
    totals=Counter(原始分钟=len(raw))
    with gzip.open(calc/'逐次.csv.gz','rt',encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            if r['平台']!=venue or r['币']!=coin or r['方案'] not in PLANS.values():continue
            k=(r['编号'],int(r['跟随']),r['方案'])
            x=index.pop(k,None)
            if r['动作']=='未发':
                assert x is None
                totals['未发']+=1
                continue
            assert x is not None and x['at']==int(r['发报毫秒']) and x['version']==int(r['版本'])
            assert x['extreme']==int(r['极值毫秒']) and x['price']==float(r['极值价'])
            totals[r['方案']]+=1
            key=x['key']
            t=x['at'];i=(t-start)//M
            assert t%M==0
            if t+32*M<=END:
                d=delay.pop(key)
                assert d['at']==t+32*M and d['entry']==raw[i+2,1] and d['same']==raw[i+29,4] and d['finish']==raw[i+31,4]
                totals['迟两分']+=1
            if r['方案']!=R:continue
            assert x['at']-W<x['mainAt']==int(r['主收盘毫秒'])<=t
            assert x['close']==raw[i-1,4] and x['seen']<=x['mainAt']
            assert x['earlyVersion']==int(r['原版']) and x['earlyAt']==int(r['原毫秒'])
            assert x['earlyRegime']==r['原行情']
            totals['首报行情']+=1
            assert x['action']==r['动作'] and x['earlyExtension']==(r['原分支']=='延伸快验')
            assert x['minuteHigh']==raw[i-1,2] and x['minuteLow']==raw[i-1,3]
            if t%W:totals['柱内发报']+=1
            if r['动作']=='分钟反转':
                side=x['side']
                j=(x['earlyAt']-start)//M-1
                assert j<i-1
                peak=raw[j:i-1,2].max() if side==1 else raw[j:i-1,3].min()
                edge=raw[i-2,3 if side==1 else 2]
                assert x['peak']==peak and x['edge']==edge
                assert side*(peak-raw[i-1,2 if side==1 else 3])>0 and side*(edge-x['close'])>0
                assert 2*side*(Decimal(str(peak))-Decimal(str(x['close'])))>=Decimal(str(x['earlyAtr']))
                lo=(x['mainAt']-start)//M if x['mainAt']<t else i-1
                assert np.all(side*(raw[lo:i,3 if side==1 else 2]-x['price'])>0)
                totals['反转触发']+=1
            if r['处置毫秒']:
                o=outcomes.pop(key)
                assert t<o['at']==int(r['处置毫秒'])<=t+240*M and o['status']==r['处置']
                totals['处置']+=1
            if t+30*M<=END:
                p=prices.pop(key)
                assert p['at']==t+30*M and p['entry']==float(r['次开'])==raw[i,1] and p['finish']==float(r['终点'])==raw[i+29,4]
                assert abs(float(r['方向bp'])-p['move']*1e4)<1e-8
                totals['分钟取价']+=1
    assert not index and not outcomes and not prices and not delay
    if edge_folder:check_edge(exported,edge_folder,coin,raw,start,totals)
    return dict(totals)


def run(venue,cache,calc,target,verify=False,edge=None):
    start=ms('2020-01-01' if venue=='OKX' else '2020-09-01')
    cfg=json.loads((calc/'指纹.json').read_bytes())
    assert cfg['平台']==venue and all(digest(calc/k)==v for k,v in cfg['输出'].items())
    if edge:
        cfg2=json.loads((edge/'指纹.json').read_bytes())
        assert cfg2['平台']==venue and cfg2['对照']==digest(calc/'逐次.csv.gz')
        assert all(digest(edge/k)==v for k,v in cfg2['输出'].items())
    if not verify:
        target.mkdir(exist_ok=False,parents=True)
    result={}
    for coin in COINS:
        paths=files(cache,venue,coin)
        inputs=target/(coin+'-files.json')
        export=target/(coin+'.json')
        if not verify:
            dump(inputs,[str(f.resolve()) for f in paths])
            launch('minute-board',inputs,coin,start,END,export)
        result[coin]=check(export,venue,coin,start,calc,paths,edge)
        print(venue,coin,result[coin],flush=True)
    out=dict(版本='chan-minute-1.0',交易所=venue,核对=result,账本=digest(calc/'指纹.json'),
             输出={c:digest(target/(c+'.json')) for c in COINS},
             程序={k:digest(Path(__file__).parent/k) for k in ['分钟盘面验收.py','MinuteBoard.cs','../内核/ChanMinuteTiming.cs']})
    if edge:
        out.update(越界版本='chan-edge-1.0',越界账本=digest(edge/'指纹.json'))
    if verify:
        assert out==json.loads((target/'分钟盘面验收.json').read_bytes())
    else:
        dump(target/'分钟盘面验收.json',out)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('venue',choices=['OKX','Binance'])
    for k in ('cache','calc','target'):cli.add_argument(k,type=Path)
    cli.add_argument('--verify',action='store_true')
    cli.add_argument('--edge',type=Path,help='右翼分钟.py 的结果目录')
    run(**vars(cli.parse_args()))
