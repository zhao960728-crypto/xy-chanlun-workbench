"""独立校验 CloseBoard 逐条首报、价格、实际提前、截止状态与试算量价，不使用桌面判断作参照。"""
from __future__ import annotations
import argparse,json
from collections import Counter
from pathlib import Path
from decimal import Decimal as D
from 量价样本 import W,M,END,read_csv,zipped,digest,dump,table,stamp

SCALE=10000
A=1<<10
B=1<<8


def truth(folder,v,s,c):
    def rows(k,d):return zipped(folder/d/f'{v}-{s}-{c}-{k}.csv.gz')
    # 先合并独立的原首报流及临收流。同一时刻同一编号只留一个物理事件。
    valid={};first=set();early=set()
    for r,b in zip(rows('动作','advance'),rows('处置','advance'),strict=True):
        assert r['时钟']==b['时钟'] and r['序号']==b['序号']
        mask=int(r['实发'])
        quick=bool(mask&A);last=bool(mask&B)
        if not (quick or last):continue
        sig=(r['编号'],r['跟随'])
        k=(*sig,int(r['时钟']),0)
        if quick:assert sig not in first;first.add(sig)
        if last:assert sig not in early;early.add(sig)
        assert k not in valid
        valid[k]=r,b,0,int(quick),int(last)
    last_set=set()
    for r,b in zip(rows('首报','clock'),rows('处置','clock'),strict=True):
        assert r['序号']==b['序号']
        sig=(r['编号'],r['跟随']);t=int(r['时间']);k=(*sig,t,0)
        if int(r['方案位'])&32 and r['动作']=='分型补报':
            assert k in valid and valid[k][-1]==1
            last_set.add(sig)
        if not int(r['方案位'])&1:continue
        assert k not in valid
        assert bool(int(r['方案位'])&32)==(sig not in early)
        valid[k]=r,b,1,int(sig not in first),int(sig not in early)
    assert last_set==early
    for r in rows('正式','clock'):
        k=(r['编号'],r['跟随'],int(r['时间']),1)
        assert k not in valid
        valid[k]=r,r,0,0,0
    return valid


def inspect(native,folder,v,s,c):
    original=truth(folder,v,s,c)
    stats=Counter()
    last=0
    for i,x in enumerate(zipped(native/'完整'/v/f'{s}-{c}.csv.gz')):
        t=int(x['at']);isformal=int(x['formal'])
        assert last<=t and int(x['key'])==i and int(x['seen'])<=int(x['mainAt'])<=t
        last=t
        key=x['id'],x['follow'],t,isformal
        r,b,q,a,h=original.pop(key)
        name=r['点型'];sow=1 if name.endswith('买') else -1
        kind=next(i for i,n in enumerate(('', '一','二','三'),0) if i>0 and n in name)
        assert (int(x['side']),int(x['kind']))==(sow,kind)
        assert (q,a,h)==tuple(int(x[k]) for k in ('quick','trial','last'))
        assert x['version']==r['版本'] and x['extreme']==r['极值时']
        if q or isformal:
            assert x['at']==x['mainAt'] and not x['used']
            assert D(x['price'])==D(r['极值价']) and D(x['close'])==D(r['收盘'])
            assert int(x['extension'])==int(r.get('动作')=='原生延伸')
        else:
            assert x['mainAt']==r['主收盘'] and x['used']==r['已收分'] and int(x['used'])*M==t-int(x['mainAt'])
            for n,p in [('price','极值价'),('close','暂收'),('standardHigh','尾高'),('standardLow','尾低'),('high','暂高'),('low','暂低')]:
                assert D(x[n])*SCALE==int(r[p]),(key,n,x[n],r[p])
            for n,p in [('distance','距离ATR'),('margin','余量ATR')]:
                assert abs(float(x[n])-float(r[p]))<5.1e-10
            assert abs(float(x['volumeRatio'])-20*int(r['临时量'])/int(r['历史量']))<1e-10
            assert 0<D(x['volumeRatio'])<=D('1.5')
            stats['逐分']+=a;stats['余一分']+=h;stats['合并']+=a*h
        if isformal:
            assert not x['status'] and not x['end']
        elif b['处置时']:
            assert x['status']==b['处置'] and x['end']==b['处置时'] and t<int(x['end'])<=t+240*M
            if x['status']=='原极值确认':
                assert int(b['提前'])*M==int(x['end'])-t
            stats['已处置']+=1
        else:assert not x['status'] and not x['end']
        if t+30*M<=END:
            assert int(x['known'])==t+30*M
            assert D(x['entry'])==D(b['次开']) and D(x['finish'])==D(b['终点'])
            assert int((D(x['finish'])-D(x['entry']))*sow>0)==int(b['顺向'])
            stats['价格']+=1
        else:assert not x['entry'] and not x['finish'] and not x['known']
        stats['原快验']+=q;stats['正式']+=isformal;stats['记录']+=1
    assert not original
    return dict(平台=v,币=c,偏移=s,**stats)


def run(native,folder,out):
    out.mkdir(parents=True,exist_ok=False)
    meta=json.loads((native/'核验.json').read_bytes())
    check=meta['文件'].copy()
    if meta['版本']=='chan-close-flow-1.0':
        # 额外方向另由临价对账逐条复核。此处仍先检查所有文件的签名。
        extra=[p for p in check if p.endswith('-flow.csv.gz')]
        assert len(extra)==36
        for p in extra:assert digest(native/p)==check.pop(p)
    allrows=[];cuts=[]
    for entry in read_csv(native/'时段.csv'):
        v,c,s=entry['平台'],entry['币'],entry['偏移']
        end=int(entry['截止'])
        path=native/entry['文件']
        assert digest(path)==check.pop(entry['文件'])
        if entry['分段']=='完整':
            z=inspect(native,folder,v,s,c)
            allrows.append(z)
            print(v,c,s,z['记录'],flush=True)
            continue
        n=0;hit=0
        seq=(r for r in zipped(native/'完整'/v/f'{s}-{c}.csv.gz') if int(r['at'])<=end)
        for r,x in zip(seq,zipped(path),strict=True):
            if int(r['end'] or 0)>end:r['end']=r['status']=''
            if int(r['known'] or 0)>end:r['entry']=r['finish']=r['known']=''
            assert r==x,(entry,n,[(k,r[k],x[k]) for k in x if x[k]!=r[k]])
            if int(x['at'])==end and x['used']:
                assert not (x['end'] or x['known'] or x['status'])
                hit+=1
            n+=1
        assert not int(entry['选中']) or hit>0
        cuts.append(dict(**entry,条数=n,当分临收=hit))
    assert not check and len(cuts)==16 and len(allrows)==20
    counts={k:sum(r[k] for r in allrows) for k in allrows[0] if k not in ('平台','币','偏移')}
    assert counts['原快验']==109996 and counts['正式']==116611 and counts['余一分']==2954
    for name,rows in [('按所起点与币',allrows),('临收时切断',cuts)]:table(out/(name+'.csv'),rows)
    d=dict(**counts,完整组=len(allrows),截断数=len(cuts),截断记录=sum(r['条数'] for r in cuts),
        程序=digest(Path(__file__)),本机=digest(native/'核验.json'))
    dump(out/'一致性.json',d)
    print('CLOSE_MATCH',d)

if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('native','folder','out'):p.add_argument(k,type=Path)
    run(**vars(p.parse_args()))
