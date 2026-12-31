"""固定 2.11.2 研究口径后的早期币安与最新一整日复核，独立于主统计。"""
from __future__ import annotations

import argparse
import csv
import json
from decimal import Decimal
from pathlib import Path
import shutil

from 复算方向 import BASE, DLL, REPO, sha, run
from 方向统计 import ms, stamp, W, DAY, WEEK
from 方向复核 import weekstart
from 统计 import measure, pct, table
from 快验分支 import read, predict, LAG
from 连续检验 import relative

EARLY=('2020-01-01','2020-09-01')
DAY26=('2026-12-26','2026-12-27')
COINS=('BTC','ETH')
HEADER=['open_ms','open','high','low','close','base_volume']


def read_json(f):
    return json.loads(f.read_bytes())


def dump(f,o):
    with f.open('x',encoding='utf-8') as stream:
        json.dump(o,stream,ensure_ascii=False,indent=2,allow_nan=False)


def source(cache,venue,pair,download,dst):
    low,high=pair
    f=cache/venue/('manifest_'+low+'_'+high+'.json')
    if download and not f.is_file():
        from 公开历史 import generate
        generate(venue,cache,low,high)
    info=read_json(f)
    unit=1 if venue=='Binance' else 5
    assert info['venue']==venue and info['unit']==unit and info['utc']
    assert info['start']==low and info['end']==high
    assert {r['symbol'] for r in info['inputs']}==set(COINS) and len(info['inputs'])==2
    for item in info['inputs']:
        name=f"{item['symbol']}_{unit}m_{low}_{high}.csv"
        assert item['file']==name and sha(f.parent/name)==item['sha256']
        assert not item['gaps'] and item['count']==(ms(high)-ms(low))//(60000*unit)
    shutil.copyfile(f,dst/(venue+'_'+f.name))
    return info


def aggregate(path,unit,lo,hi):
    t=lo
    with path.open(encoding='utf-8-sig') as f:
        reader=csv.reader(f)
        assert next(reader)==HEADER
        for line in reader:
            assert len(line)==6 and int(line[0])==t and t<hi
            o,h,l,c,v=map(Decimal,line[1:])
            assert all(x.is_finite() for x in (o,h,l,c,v)) and 0<l<=min(o,c)<=max(o,c)<=h and v>=0
            if t%W==0:
                start,open_,high,low,total=t,o,h,l,v
            else:
                high=max(high,h)
                low=min(low,l)
                total+=v
            t+=unit*60000
            if t%W==0:
                yield start,open_,high,low,c,total
    assert t==hi


def prepare(work,cache,root,venue,tag,meta,prior,proof):
    sub=root/tag
    sub.mkdir(exist_ok=False)
    start=ms(meta['start'])
    end=ms(meta['end'])
    first=start
    cut=start
    if prior:
        old=read_json(work/prior/'design.json')
        assert old['tf']==5 and old['venue']==venue and old['direction']=='chan-price-1.0.1'
        first=old['start']
        cut=old['end']
        assert start<=cut<end
    inputs=[]
    for item in meta['inputs']:
        coin=item['symbol']
        name=coin+'_bars.csv'
        target=sub/name
        count=0
        with target.open('x',encoding='ascii',newline='') as f:
            writer=csv.writer(f,lineterminator='\n')
            writer.writerow(HEADER)
            seen={}
            if prior:
                oldbars=work/prior/name
                for row in aggregate(oldbars,5,first,cut):
                    writer.writerow(row)
                    if row[0]>=start:
                        seen[row[0]]=row
            for row in aggregate(cache/venue/item['file'],meta['unit'],start,end):
                if row[0]<cut:
                    assert seen.pop(row[0])==row
                    count+=1
                else:
                    writer.writerow(row)
            assert not seen and count==(cut-start)//W
        inputs.append(dict(market=coin,sha256=sha(target),prefix=sha(work/prior/name) if prior else None,
                           source=item['sha256'],overlap=count))
        proof.append(dict(底稿=tag,平台=venue,币种=coin,原始频率=meta['unit'],源柱数=item['count'],
                          五分重合=count,新增五分=(end-cut)//W,已核过去发报=0,已核过去处置=0,
                          已核过去路径=0,五分SHA256=sha(target)))
    dump(sub/'design.json',dict(start=first,end=end,tf=5,version='chan-1.0',direction='chan-price-1.0.1',
                                venue=venue,mode=tag,horizon=48,inputs=inputs))
    run('dotnet',DLL,'direction-board',sub,root/('app-'+tag))
    if prior:
        for entry in proof[-2:]:
            name=entry['币种']+'.json'
            oldbook=read_json(work/('app-'+prior)/name)
            newbook=read_json(root/('app-'+tag)/name)
            for field,target in [('notices','已核过去发报'),('outcomes','已核过去处置'),('paths','已核过去路径')]:
                assert oldbook[field]==[r for r in newbook[field] if r['at']<=cut],(tag,name,field)
                entry[target]=len(oldbook[field])


def summarize(root,tag,start,end,results,cases):
    bounds,x,y,_,_=read(root,tag)
    scores,_=predict(bounds,x,y)
    weak={r['key']:r['weak'] for r in scores}
    assert bounds[1]==end
    venue=read_json(root/tag/'design.json')['venue']
    events=[]
    for coin in COINS:
        book=read_json(root/('app-'+tag)/(coin+'.json'))
        assert book['version']=='chan-price-1.0.1' and book['splitVersion']=='chan-split-1.0'
        outcomes={r['key']:r for r in book['outcomes']}
        prices={r['key']:r for r in book['paths']}
        bars={t:(o,c) for t,o,h,l,c,v in aggregate(root/tag/(coin+'_bars.csv'),5,*bounds) if t>=start-W}
        for r in book['notices']:
            t=r['at']
            if not start<=t<end:
                continue
            assert r['ready'] and r['seen']<=t and r['close']==float(bars[t-W][1])
            assert r['trained'] is None or r['trained']==weekstart(t)-W
            title=[]
            key=(r['id'],r['follow'],r['price'],r['extreme'])
            if r['quick']:
                title+=['快验','延伸' if r['extension'] else '分型','偏弱' if weak[key+(t,r['version'])] else '保留']
            if r['selected']:
                title.append('精选')
            if r['watch']:
                title.append('方向观察')
            if r['formal']:
                title.append('正式')
                if r['aligned']:
                    title.append('正式同向')
                z=r['split']
                if z:
                    title.append('同期正式')
                    if z['annual']>0:
                        title.append('全年同向')
                    if z['both']:
                        title.append('双段同向')
            assert title
            p=prices.get(r['key'])
            dx=None
            hit=False
            if p:
                assert t+6*W==p['at']<=end
                a,b=bars[t][0],bars[t+5*W][1]
                assert float(a)==p['entry'] and float(b)==p['finish']
                dx=float((b-a)*r['side']/a)
                assert abs(dx-p['move'])<1e-12 and (dx>0)==(p['move']>0)
            else:
                assert t+6*W>end
            o=outcomes.get(r['key'])
            if o:
                assert t<o['at']<=min(t+LAG,end)
                hit=o['status']=='原极值确认'
            at=t if r['formal'] else o['at'] if hit else None
            lag=(at-t)//W if hit else None
            events.append(dict(at=t,move=dx,hit=hit,lag=lag,match=key+(at,),tags=title))
            cases.append(dict(底稿=tag,平台=venue,币种=coin,发出UTC=stamp(t),点名=r['name'],编号=r['id'],跟随=r['follow'],
                              版本=r['version'],极值UTC=stamp(r['extreme']),极值价=r['price'],收盘=r['close'],
                              组别='|'.join(title),训练截至=stamp(r['trained']) if r['trained'] else None,
                              处置=o['status'] if o else '正式' if r['formal'] else '已超时' if t+LAG<=end else '未处置',
                              处置UTC=stamp(o['at']) if o else None,提前=lag,次开=p['entry'] if p else None,
                              六根收盘=p['finish'] if p else None,六根bp=dx*10000 if dx is not None else None,满48根=int(t+LAG<=end)))
    targets={r['match'] for r in events if '正式' in r['tags']}
    ready=[r for r in events if r['at']+LAG<=end]
    assert all(r['move'] is not None for r in ready)
    names=['精选','快验','延伸','分型','保留','偏弱','方向观察','正式','正式同向']
    if start>=ms('2026-12-26'):
        names+=['同期正式','全年同向','双段同向']
    for name in names:
        formal=name in ('正式','正式同向','同期正式','全年同向','双段同向')
        base='同期正式' if name in ['同期正式','全年同向','双段同向'] else '正式' if formal else '快验'
        ref=[r for r in ready if base in r['tags']]
        m=[r for r in ready if name in r['tags']]
        points=[r for r in events if name in r['tags']]
        covered={r['match']:r['lag'] for r in points if r['hit'] and r['match'] in targets}
        yes=sum(r['move']>0 for r in m)
        lead=[r['lag'] for r in m if r['hit']]
        n=len(m)
        delta=round(100*(yes/n-sum(r['move']>0 for r in ref)/len(ref)),4) if n and ref else None
        ci=relative(m,ref,[(start,end)]) if end-start>=8*WEEK and n and ref and base!=name else {}
        results.append(dict(底稿=tag,平台=venue,起始UTC=stamp(start),截至UTC=stamp(end),层=name,对照=base,
                            提示=len(points),未满=len(points)-n,满期=n,六根顺向=yes,顺向率=pct(yes,n),
                            均值bp=measure([r['move']*1e4 for r in m]),差pp=delta,
                            方向差下限=ci.get('方向下限'),方向差上限=ci.get('方向上限'),
                            结构命中=None if formal else len(lead),命中率=None if formal else pct(len(lead),n),
                            提前中位=measure(lead,50),正式总数=len(targets),覆盖=None if formal else len(covered),
                            覆盖率=None if formal else pct(len(covered),len(targets)),
                            全体平均提前=round(sum(covered.values())/len(targets),4) if not formal and targets else None))


def make_page(root,report):
    lo,hi=ms('2026-12-26T02:55'),ms('2026-12-27')
    begin=lo-72*W
    data={'start':lo,'end':hi,'bars':{},'signals':[]}
    for code in COINS:
        top=root/'dailyO'
        cfg=read_json(top/'design.json')
        prices=[[t+W,float(o),float(h),float(l),float(c)] for t,o,h,l,c,_ in
                aggregate(top/(code+'_bars.csv'),5,cfg['start'],hi) if t>=begin]
        assert len(prices)==72+(hi-lo)//W and prices[71][0]==lo
        data['bars'][code]=prices
        b=read_json(root/'app-dailyO'/(code+'.json'))
        outcomes={r['key']:r for r in b['outcomes']}
        paths={r['key']:r for r in b['paths']}
        for r in b['notices']:
            if not lo<r['at']<=hi:
                continue
            s={k:r[k] for k in ('at','id','name','side','version','price','close','extreme','selected',
                                'quick','watch','formal','extension','seen','aligned')}
            s.update(coin=code,both=bool(r['split'] and r['split']['both']),
                     result=outcomes.get(r['key']),path=paths.get(r['key']))
            data['signals'].append(s)
    data['signals'].sort(key=lambda r:(r['at'],r['coin'],r['formal'],r['id']))
    assert all(r['at']<=hi and r['seen']<=r['at'] for r in data['signals'])
    html=(BASE/'追加日模板.html').read_text(encoding='utf-8')
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    assert html.count('/*LEDGER*/')==1
    (report/'追加日逐根回放.html').write_text(html.replace('/*LEDGER*/',payload),encoding='utf-8')


def main():
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('work',type=Path,help='主复算底稿')
    cmd.add_argument('cache',type=Path,help='独立追加缓存')
    cmd.add_argument('out',type=Path,help='新输出目录')
    cmd.add_argument('--download',action='store_true',help='获取缺失的公开价格')
    cmd.add_argument('--include-binance-day',action='store_true',help='另用已发布的 12 月 26 日币安日包')
    args=cmd.parse_args()
    work,cache,target=(p.resolve() for p in (args.work,args.cache,args.out))
    if not __debug__ or target==cache or any(REPO/'行情数据' in (p,*p.parents) for p in (cache,target)):
        raise ValueError('需要启用断言并使用独立目录')
    if not DLL.is_file():
        raise FileNotFoundError('请先按方向研究说明完成主复算或编译缠论验证')
    report=target/'表格'
    target.mkdir(exist_ok=False,parents=True)
    report.mkdir()
    jobs=[('Binance','earlyB',EARLY,None),('OKX','dailyO',DAY26,'realL')]
    if args.include_binance_day:
        jobs.append(('Binance','dailyB',DAY26,'decB'))
    proof,results,cases=[],[],[]
    for venue,tag,span,prior in jobs:
        meta=source(cache,venue,span,args.download,report)
        prepare(work,cache,target,venue,tag,meta,prior,proof)
    for base,tag in [(work,'stressO'),(target,'earlyB')]:
        first=read_json(base/tag/'design.json')['start']
        begin=max(ms('2020-04-01'),weekstart(first+W+LAG+WEEK-W)+13*WEEK)
        summarize(base,tag,begin,ms(EARLY[1]),results,cases)
    for _,tag,span,_ in jobs[1:]:
        summarize(target,tag,ms('2026-12-26T03:00'),ms(span[1]),results,cases)
    table(report/'来源与重合.csv',proof)
    table(report/'分期.csv',results)
    table(report/'逐条.csv',cases)
    make_page(target,report)
    dump(report/'核对.json',dict(参数='chan-1.0, chan-price-1.0.1, chan-split-1.0, 13周分支偏弱',
         价格口径='预判和正式点按发报时刻分列，次开至第六根收盘，满48根，未模拟费用或成交',
         程序={p.name:sha(p) for p in (Path(__file__),BASE/'快验分支.py',BASE/'公开历史.py',BASE/'追加日模板.html')},
         账本={p.relative_to(target).as_posix():sha(p) for p in target.glob('app-*/*.json')},
         表格={p.name:sha(p) for p in report.glob('*')}))
    print('EXTRA_CHECK_OK',len(proof),len(results),len(cases))


if __name__=='__main__':
    main()
