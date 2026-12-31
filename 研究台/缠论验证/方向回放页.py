"""对照盘面事件、独立研究报表和 OHLC 后，打包可逐根播放的单文件报告。"""
from __future__ import annotations
import argparse
import base64
import csv
from datetime import datetime, timedelta, timezone
import gzip
import json
import math
from pathlib import Path
from collections import Counter,defaultdict
from statistics import median

import numpy as np

W=300000
DAY=86400000
BJ=timezone(timedelta(hours=8))
LAYER={'精选预判':'selected','快验':'quick','方向观察':'watch','正式确认':'formal','正式同向':'aligned'}
FIXED={'同期正式':'base52','正式同向':'same52','全年同向':'annual52','双段同向':'both52'}
BRANCH={'反向延伸':'quickExt','分型初现':'quickTurn'}
SOURCES={'OKX历史':'realO','币安历史':'realB','OKX仓库':'realL','币安同期':'peerB','OKX早期':'stressO',
         'OKX十二月':'decO','币安十二月':'decB'}
FIELDS=('提示','六根顺向数','结构命中','命中早P50','提前覆盖','严格点','均值bp','距极值P50',
        '1根顺向%','3根顺向%','6根顺向%','12根顺向%','24根顺向%','顺向先达%','逆向先达%',
        '再等1根顺向%','全体平均提前','含回退延迟P50','严格延迟P50','尾端剔除')
SPAN=20


def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as fp:
        yield from csv.DictReader(fp)


def convert(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False)


def integer(x):
    return int(x) if x else None


def num(x):
    return float(x) if x else None


def clock(t):
    return datetime.fromtimestamp(t/1000,BJ).strftime('%Y-%m-%d %H:%M')


def load_scope(folder):
    tab=defaultdict(lambda:defaultdict(dict))
    for file in ('方向总表','分币分型','原柱对照','正式分组'):
        for r in rows(folder/(file+'.csv')):
            if r['方法'] not in LAYER:
                continue
            key=r['时间段']
            layer=LAYER[r['方法']]
            data={k:num(r.get(k)) for k in FIELDS}
            if r['方法']=='正式同向' and file=='原柱对照':
                data.update({k:num(r[k]) for k in ['顺向差pp','差下限','差上限','顺向下限','顺向上限']})
            tab[key][r.get('分组','全部')][layer]=data
    ci={r['时间段']:{k:float(v) for k,v in r.items() if k!='时间段'} for r in rows(folder/'按周区间.csv')}
    timing={r['时间段']:r for r in rows(folder/'同版时点配对.csv') if r['组别']=='同版延后'}
    return tab,ci,timing


def validate_board(folder,root,app,market,cfg):
    # 研究程序和盘面独立生成。按首次可见时钟、编号、版本、跟随层和所处阶段连接。
    with (app/(market+'.json')).open(encoding='utf-8') as fp:
        book=json.load(fp)
    assert book['version']==cfg['direction']=='chan-price-1.0.1'
    assert book['splitVersion']=='chan-split-1.0'
    series=np.loadtxt(root/(market+'_5_prices.csv'),delimiter=',',skiprows=1)
    assert series[0,0]==cfg['start']+W and series[-1,0]==cfg['end'] and (np.diff(series[:,0])==W).all()
    assert book['first']==series[0,0]
    # 原价保留至百万分之一；将开高低收转成整刻度，用于无损差分压缩。
    ticks=np.rint(series[:,1:]*1e6).astype(np.int64)
    assert np.array_equal(ticks/1e6,series[:,1:])
    def identify(r):
        return r['id'],int(r['follow']),int(r['version']),int(r['at'])
    signs={identify(r):r for r in rows(root/(market+'_scores.csv'))}
    strict={identify(r):r for r in rows(root/(market+'_5_strict.csv'))}
    alerts={}
    for r in rows(root/(market+'_5_watch.csv')):
        k=identify(r)
        if r['firstSelected']=='1' or r['firstQuick']=='1' or signs.get(k,{}).get('released')=='1':
            assert k not in alerts
            alerts[k]=r
    assert len(alerts)+len(strict)==len(book['notices'])
    def casekey(r):
        return r['编号'],int(r['跟随']),int(r['现版']),int(r['收盘毫秒UTC'])
    named={casekey(r):r for name in ('逐条方向观察','正式逐条')
           for r in rows(folder/(name+'.csv')) if r['合约']==market}
    paths={r['key']:r for r in book['paths']}
    outcomes={r['key']:r for r in book['outcomes']}
    assert len(outcomes)==len(book['outcomes']) and len(paths)==len(book['paths'])
    cases=defaultdict(list)
    numbers=Counter()
    error=0.
    last=0
    for j,r in enumerate(book['notices']):
        key=identify(r)
        a=r['at']
        assert j==r['key'] and last<=a and r['seen']<=a and r['extreme']<a
        last=a
        i=(a-cfg['start'])//W-1
        assert series[i,0]==a and series[i,4]==r['close']
        expected=(strict if r['formal'] else alerts).pop(key)
        for k in ['kind','side','extreme','price','close']:
            assert float(expected[k])==r[k]
        current=(a+3*DAY)//(7*DAY)
        assert r['ready']==(current-(book['first']+3*DAY)//(7*DAY)>=10)
        if r['quick'] or r['watch'] or r['formal']:
            assert (r['score'] is not None)==r['ready']
            if r['ready']:
                assert r['trained']==current*7*DAY-3*DAY-W and r['samples']>0
        if r['formal']:
            assert not (r['selected'] or r['quick'] or r['watch']) and r['seen']==a and r['origin'] is None
            assert r['aligned']==(r['score'] is not None and r['score']>0)
            week=current*7*DAY-3*DAY
            assert (r['split'] is not None)==(book['first']+306*W<=week-52*7*DAY)
            if r['split']:
                z=r['split']
                assert (z['earlier']>0 and z['later']>0)==z['both'] and math.isfinite(z['annual'])
                numbers['固定周可比']+=1
                numbers['双段同向']+=z['both']
        else:
            assert r['split'] is None
            assert (r['selected'],r['quick'],r['watch'],r['aligned'])==(
                expected['firstSelected']=='1',expected['firstQuick']=='1',signs.get(key,{}).get('released')=='1',False)
            assert r['seen']==int(expected['seen'])
            if r['watch'] or r['quick']:
                z=signs[key]
                if r['quick']:
                    assert r['origin']==a and type(r['extension']) is bool
                    assert r['extension']==(expected['selected']=='1')
                    assert r['extension'] or expected['opposite']=='1'
                assert r['score']==num(z['score']) and r['clearance']==float(z['clearance'])
                assert (r['origin'],r['originVersion'],r['samples'],r['extension'])==(
                    int(z['quickAt']),int(z['quickVersion']),int(z['samples']),z['extension']=='1')
        o=outcomes.pop(j,None)
        if o:
            assert a<o['at']<=a+48*W and o['at']==int(expected['resolved']) and o['status']==expected['status']
        else:
            assert not expected.get('resolved')
        p=paths.pop(j,None)
        assert bool(p)==(i+6<len(series))
        if p:
            assert p['at']==a+6*W and p['entry']==series[i+1,1] and p['finish']==series[i+6,4]
            move=(p['finish']/p['entry']-1)*r['side']
            assert math.isclose(p['move'],move,abs_tol=1e-12) and (p['move']>0)==(move>0)
        numbers['事件']+=1
        numbers['时钟结果']+=bool(o)
        numbers['六根价格']+=bool(p)
        numbers['观察首发']+=r['watch']
        numbers['正式同向']+=r['aligned']
        if not r['ready']:
            continue
        scope=next((k for k,ranges in cfg['periods'].items() if len(ranges)==1 and
                    not (cfg['mode']=='replicate' and k=='同期末段') and ranges[0][0]<=a<=ranges[0][1]-48*W),None)
        if scope is None:
            continue
        assert p and i>=SPAN
        if r['watch'] or r['formal']:
            row=named.pop(key)
            assert row['时间段']==scope and row['观察北京时间']==clock(a) and row['第六根收盘时间']==clock(a+6*W)
            assert float(row['结构价'])==r['price'] and float(row['次开参考价'])==p['entry']
            assert float(row['提示收盘价'])==r['close'] and row['极值柱开盘']==clock(r['extreme'])
            assert int(row['六根顺向'])==int(p['move']>0) and math.isclose(float(row['六根bp']),p['move']*1e4,abs_tol=5.001e-5)
            if r['formal']:
                assert r['aligned']==(row['同向']=='1') and clock(r['trained'])==row['训练截至']
                error=max(error,abs(r['score']-float(row['有符号分数'])))
                numbers['正式分数独算']+=1
            else:
                assert abs(r['score']-float(row['有符号分数']))<5.001e-9
                assert clock(r['origin'])==row['原快验北京时间'] and r['originVersion']==int(row['旧版'])
                assert o and o['status']==row['48根结果'] and clock(o['at'])==row['处置时间']
        values=ticks[i-SPAN:i+49].reshape(-1)
        seq=np.diff(values,prepend=0).tolist()
        assert len(seq)==4*(SPAN+49)
        event={k:r[k] for k in ['id','at','seen','price','version','extreme','side','name','kind','follow',
            'origin','originVersion','score','trained','extension','clearance','samples']}
        if r['split']:
            event['split']=r['split']
        event.update(market=market,resolved=o['at'] if o else None,result=o['status'] if o else '',
                     reason=o['reason'] if o else '',layers=[k for k in LAYER.values() if r[k]],
                     group='类二' if r['follow'] else ['','一类','二类','三类'][r['kind']],bars=seq)
        cases[scope].append(event)
        numbers['可回放事件']+=1
    assert not (alerts or strict or named or paths or outcomes) and error<1e-9
    return cases,{'合约':market,'五分钟柱':len(series),**dict(numbers),'正式分数最大偏差':error}


def case_move(r):
    # 价格以差分存储，先还原次开，取至第六根收盘间的全部增量。
    first=4*(SPAN+1)
    entry=sum(r['bars'][:first+1])
    move=sum(r['bars'][first+1:first+24])
    assert entry>0
    return move*r['side']/entry


def branch_table(selected,baseline):
    first=[r for r in selected if 'quick' in r['layers']]
    assert len(first)==baseline['提示']
    for flag,ext in [('quickExt',True),('quickTurn',False)]:
        chosen=[r for r in first if r['extension'] is ext]
        moves=[case_move(r) for r in chosen]
        lead=[(r['resolved']-r['at'])//W for r in chosen if r['result']=='原极值确认']
        assert all(0<k<=48 for k in lead)
        yield flag,dict(提示=len(chosen),六根顺向数=sum(z>0 for z in moves),
                         均值bp=round(math.fsum(moves)*1e4/len(moves),4) if moves else None,
                         结构命中=len(lead),命中早P50=median(lead) if lead else None)


def fixed_table(selected):
    eligible=[r for r in selected if 'split' in r]
    for key,chosen in [('base52',eligible),('same52',[r for r in eligible if 'aligned' in r['layers']]),
                       ('annual52',[r for r in eligible if r['split']['annual']>0]),
                       ('both52',[r for r in eligible if r['split']['both']])]:
        moves=[case_move(r) for r in chosen]
        delay=[(r['at']-r['extreme'])//W-1 for r in chosen]
        yield key,dict(提示=len(chosen),六根顺向数=sum(z>0 for z in moves),
                       均值bp=round(math.fsum(moves)*1e4/len(moves),4) if moves else None,
                       距极值P50=median(delay) if delay else None)


def package(name,folder,root,app,records,branches):
    tab,ci,timing=load_scope(folder)
    metadata=json.loads((folder/'口径.json').read_bytes())
    cfg=metadata['底稿']
    assert cfg==json.loads((root/'design.json').read_bytes())
    cfg['periods']=metadata['分段UTC毫秒']
    cases=defaultdict(list)
    checks=[]
    for market in ['BTC','ETH']:
        part,n=validate_board(folder,root,app,market,cfg)
        checks.append({'资料':name,**n})
        for scope,events in part.items():
            cases[scope]+=events
    for k,v in cases.items():
        v.sort(key=lambda r:(r['at'],r['market'],r['id']))
    packed={}
    for k,v in cases.items():
        packed[k]=base64.b64encode(gzip.compress(convert(v).encode(),compresslevel=5,mtime=0)).decode()
    meta={}
    for scope,ranges in cfg['periods'].items():
        periods=['2024迁移','2025迁移'] if len(ranges)>1 else (
            ['仓库已见末段'] if cfg['mode']=='replicate' and scope=='同期末段' else [scope])
        subset=[r for title in periods for r in cases[title] if any(lo<=r['at']<=hi-48*W for lo,hi in ranges)]
        for group,layer in tab[scope].items():
            assert set(layer)==set(LAYER.values())
            if group=='全部':
                selected=subset
            elif group in ['一类','二类','三类','类二']:
                selected=[r for r in subset if group==r['group']]
            else:
                selected=[r for r in subset if (group in ('买','卖') or group.startswith(r['market'])) and
                          (not group.endswith(('买','卖')) or group[-1]==('买' if r['side']>0 else '卖'))]
            for label,q in layer.items():
                chosen=[r for r in selected if label in r['layers']]
                assert q['提示']==len(chosen),(name,scope,group,label,q['提示'],len(chosen))
                # 价差符号由还原的差分序列直接核对，平价不可因舍入误判。
                hits=sum(sum(r['bars'][4*(SPAN+1)+1:4*(SPAN+7)])*r['side']>0 for r in chosen)
                assert q['六根顺向数']==hits
                if label not in ('formal','aligned'):
                    assert q['结构命中']==sum(r['result']=='原极值确认' for r in chosen)
            layer.update(fixed_table(selected))
            layer.update(branch_table(selected,layer['quick']))
            for field in ('提示','六根顺向数','结构命中'):
                assert sum(layer[f][field] for f in BRANCH.values())==layer['quick'][field]
            for caption,flag in BRANCH.items():
                row=layer[flag]
                n=row['提示']
                branches.append(dict(资料=name,时间段=scope,分组=group,快验首报=caption,
                                     全部快验=layer['quick']['提示'],**row,
                                     六根顺向率=round(row['六根顺向数']*100/n,4) if n else None,
                                     原极值确认率=round(row['结构命中']*100/n,4) if n else None))
            for caption,flag in FIXED.items():
                row=layer[flag]
                n=row['提示']
                records.append(dict(资料=name,时间段=scope,分组=group,阶段=caption,
                                    可比正式=layer['base52']['提示'],**row,
                                    六根顺向率=round(row['六根顺向数']*100/n,4) if n else None))
        meta[scope]=dict(records=periods,table=tab[scope],ci=ci[scope],timing=timing[scope],ranges=ranges)
    return dict(meta=meta,data=packed),checks


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work',type=Path,help='包含各段五分钟底稿和 app-盘面对照的目录')
    parser.add_argument('report',type=Path,help='含统计子目录的归档')
    parser.add_argument('output',type=Path,help='新建 HTML 文件')
    args=parser.parse_args()
    checks=[]
    data={}
    records=[]
    branches=[]
    proof=args.output.with_name(args.output.stem+'-逐条校验.json')
    fixed=args.output.with_name(args.output.stem+'-固定52周.csv')
    branch=args.output.with_name(args.output.stem+'-快验首报.csv')
    if not __debug__ or any(f.exists() for f in (proof,args.output,fixed,branch)):
        raise ValueError('请启用断言，并选择未使用的文件名')
    for k,folder in SOURCES.items():
        data[k],audit=package(k,args.report/'统计'/k,args.work/folder,args.work/('app-'+folder),records,branches)
        checks.extend(audit)
        print(k, '核对',sum(r['事件'] for r in audit),'个盘面事件',flush=True)
    tpl=Path(__file__).with_name('方向回放模板.html').read_text(encoding='utf-8')
    script=Path(__file__).with_name('方向回放.js').read_text(encoding='utf-8')
    assert tpl.count('/*DATA*/')==tpl.count('/*SCRIPT*/')==1 and '</script' not in script.lower()
    doc=tpl.replace('/*SCRIPT*/',script).replace('/*DATA*/',convert(data).replace('<',r'\u003c'))
    args.output.write_text(doc,encoding='utf-8')
    proof.write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    for target,content in [(fixed,records),(branch,branches)]:
        with target.open('x',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=content[0].keys())
            writer.writeheader()
            writer.writerows(content)
    # 两个十二月窗口重用原始预热。OKX 的十二月已在仓库末段中列出，额外行情只有币安 25 天。
    unique=sum(r['五分钟柱'] for r in checks if '十二月' not in r['资料'])+25*288*2
    events=sum(r['可回放事件'] for r in checks if r['资料']!='OKX十二月')
    print('排除重复切片后核过',unique,'根收盘，',events,'个逐根回放案例')


if __name__=='__main__':
    main()
