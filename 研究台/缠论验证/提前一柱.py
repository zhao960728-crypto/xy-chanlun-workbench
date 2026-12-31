"""T3。以跨度 3 的标准柱做预判。原时钟保留，对照不许事后挑选幸存的快验。"""
from __future__ import annotations
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from itertools import product
from pathlib import Path
import argparse,csv,json
from 分型样本 import (COINS,M,LAG,W,FORMAL,HIT,TYPES,BOTH,Fact,Cue,
                     ms,stamp,spans,week,read_csv,cue,settle,frame,digest,table,dump,ratio,summary)
from 分型接续 import write_gzip
from 分层对照 import keys,CELLS
from 五种提示 import VENUES,Q

EARLY='第三柱全报'
SAFE='审慎第三柱'
FIT='T3'
RULES=(Q,EARLY,SAFE,FIT)
GRID=tuple(product(TYPES,('顺势','震荡','逆势'),(0,1),(0,1)))
CUTS=tuple(ms(f'{y}-{m:02}-01') for y in range(2023,2027) for m in (1,4,7,10))
TERMS={'启用后至8月':[(CUTS[0],ms('2026-09-01'))],**spans()}


@dataclass(frozen=True,slots=True)
class Option:
    view:Cue
    bucket:tuple|None
    room:float
    move:float

    @property
    def key(self):
        c=self.view
        return c.sig,c.follow


def bucket(c,room,move):
    state='未预热' if c.z is None else '顺势' if c.z*c.side>=1 else '逆势' if c.z*c.side<=-1 else '震荡'
    return c.family,state,int(room>=.5),int(move>=3)


def options(src,coin,raw,until=None):
    """逐收盘只读取当前候选及其过去。下标和时间构成可复查的发报凭证。"""
    original=set();tried=set()
    last=-1
    with (src/(coin+'.csv')).open(encoding='utf-8-sig',newline='') as fp:
        reader=csv.reader(fp)
        fields=next(reader)
        index={k:i for i,k in enumerate(fields)}
        for seq,v in enumerate(reader):
            t=int(v[index['at']])
            if until is not None and t>until:break
            assert last<=t and seq==int(v[0])
            last=t
            k=v[index['id']],int(v[index['follow']])
            quick=v[index['quick']]=='1'
            first=quick and k not in original
            assert first==(v[index['firstQuick']]=='1')
            if first:
                original.add(k)
                c=cue(coin,raw,dict(zip(fields,v,strict=True)),Q)
                yield Option(c,None,0,0)
                continue
            if k in original or k in tried:continue
            if not (v[index['eligible']]=='1' and v[index['span']]=='3' and v[index['extending']]=='1'):continue
            move=float(v[index['move']])
            if not move>=2.5:continue
            room=float(v[index['clearance']])/float(v[index['atr']])
            if room<=0:continue
            tried.add(k)
            c=cue(coin,raw,dict(zip(fields,v,strict=True)),EARLY)
            yield Option(c,bucket(c,room,move),room,move)


def priced(src,coin,raw,opts,until=None):
    need={a.view.seq:a for a in opts if until is None or a.view.at+LAG<until}
    for row in read_csv(src/(coin+'_outcomes.csv')):
        if until is not None and int(row['at'])+LAG>=until:break
        i=int(row['seq'])
        if i not in need:continue
        a=need.pop(i)
        f=settle(a.view,raw,row)
        if until is not None:
            assert f.bp is not None and (f.result_at is None or f.result_at<until)
        yield a,f
    assert not need


def history(src,coin,shift,until=None):
    raw=frame(src/(coin+'_bars.csv'))
    if until is not None:raw=raw[raw[:,0]+W<until]
    opts=list(options(src,coin,raw,until-1 if until else None))
    pairs={};base={}
    for a,f in priced(src,coin,raw,opts,until):
        if a.bucket is None:base[a.key]=f
        else:pairs[a.key]=(a,f)
    training=[]
    for key,(a,f) in pairs.items():
        t=f.cue.at
        if until is not None and t+2*LAG>=until:continue
        q=base.get(key)
        if q and q.cue.at>t+LAG:q=None
        assert not q or t<q.cue.at<=t+LAG
        # 一条训练记录含第三柱和其后有限窗的 Q 比较。Q 的最后处置也须在可用日之前。
        maturity=max(t+LAG,q.cue.at+LAG if q else 0)
        if until is not None:assert maturity<until
        if f.bp is None or q and q.bp is None:continue
        f10=f.hit and f.lead>=2 and f.bp>0
        q10=q is not None and q.hit and q.lead>=2 and q.bp>0
        lost=q is not None and q.hit and (not f.hit or q.link!=f.link)
        training.append((t,a.bucket,shift,maturity,int(f.hit),int(f.bp>0),int(f10),
            int(q is not None),int(q is not None and q.hit),int(q is not None and q.bp>0),int(q10),int(lost)))
    return training


def metrics(items):
    n=len(items);totals=[sum(col) for col in zip(*(r[4:] for r in items))] if n else [0]*8
    h,w,b,k,old,win,a,lost=totals
    weeks=len({week(r[0]) for r in items})
    passed=0
    for j in range(1,5):
        left=[r for r in items if r[2]!=j]
        d=sum(r[7] for r in left)
        passed+=int(d>0 and sum(r[5] for r in left)*d>=sum(r[9] for r in left)*len(left))
    tests={'样本':n>=100,'周数':weeks>=26,'有原快验':k>0,
        '确认':h*100>=98*n and h*k>=old*n,'原覆盖':lost==0,
        '顺向':w*k>win*n,'早10分且顺向':b>=a,'逐一去起点':passed==4}
    return dict(第三柱=n,周=weeks,第三柱命中=h,第三柱顺向=w,第三柱早10且顺向=b,
        对照=k,对照命中=old,对照顺向=win,对照早10且顺向=a,丢失=lost,剔除通过=passed,
        入选=int(all(tests.values())),未通过='、'.join(k for k,v in tests.items() if not v))


def learn(venue,training,cut):
    y=int(stamp(cut)[:4])
    start=ms(f'{y-2}-01-01');stop=ms(f'{y}-01-01')
    groups=defaultdict(list)
    for r in training:
        if start<=r[0]<stop and r[0]+2*LAG<cut:
            assert r[3]<cut and r[1] in GRID
            groups[r[1]].append(r)
    accepted=set();report=[]
    for k in GRID:
        rows=groups[k];stat=metrics(rows)
        if stat['入选']:accepted.add(k)
        report.append(dict(平台=venue,季度首日=stamp(cut),起日=stamp(start),不含=stamp(stop),
            最晚标签上限=stamp(max(r[3] for r in rows)) if rows else '',
            类型=k[0],方向=k[1],净空半倍=k[2],离开三倍=k[3],**stat))
    return accepted,report


def issue(opts,policies):
    fired={k:{} for k in RULES}
    for a in opts:
        t=a.view.at
        if a.bucket is None:
            selected=RULES
        else:
            selected=[EARLY]
            if a.bucket[2:]==(1,1):selected.append(SAFE)
            j=bisect_right(CUTS,t)-1
            if j>=0 and a.bucket in policies[CUTS[j]]:selected.append(FIT)
        for p in selected:fired[p].setdefault(a.key,a)
    return fired


def primary(src,coin,policies,cuts):
    raw=frame(src/(coin+'_bars.csv'))
    opts=list(options(src,coin,raw))
    fired=issue(opts,policies)
    for cut in [CUTS[4],CUTS[12],next(a.view.at for a in opts if a.bucket and a.view.at>CUTS[12])]:
        truncated=raw[raw[:,0]+W<=cut]
        seen=list(options(src,coin,truncated,cut))
        partial=issue(seen,{t:v for t,v in policies.items() if t<=cut})
        for p in RULES:
            assert partial[p]=={k:v for k,v in fired[p].items() if v.view.at<=cut}
        cuts.append(dict(币=coin,截至=stamp(cut),发报核对=sum(len(x) for x in partial.values())))
    # 完全冻结后才联接处置与价格。
    priced_options={a.view.seq:f for a,f in priced(src,coin,raw,opts)}
    strict={}
    for row in read_csv(src/(coin+'_formal.csv')):
        c=cue(coin,raw,row,FORMAL)
        assert c.key_at not in strict
        strict[c.key_at]=c
    each={p:{} for p in RULES}
    traces=[]
    for p in RULES:
        for k,a in fired[p].items():
            c=a.view;f=priced_options[c.seq]
            assert not f.hit or f.link in strict
            each[p][k]=f
            base=fired[Q].get(k)
            assert not base or c.at<=base.view.at
            traces.append(dict(币=coin,方案=p,编号=c.sig,跟随=c.follow,分支=c.branch,
                首报=stamp(c.at),版本=c.version,极值=stamp(c.extreme),价格=c.price,点型=c.point,行情=c.state,
                来源序号=c.seq,净空倍数=a.room if a.bucket else None,离开倍数=a.move if a.bucket else None,
                原快验另见=stamp(base.view.at) if base else '',处置=f.status,
                处置时刻=stamp(f.result_at) if f.result_at else '',次开=f.entry,终点=f.exit,方向bp=f.bp))
    return strict,each,traces

def cells(items,getcue):
    result=defaultdict(list)
    for x in items:
        c=getcue(x)
        for cell in keys(c.point,c.state):result[cell].append(x)
    return result


def evaluate(venue,strict,each):
    for term,ranges in TERMS.items():
        all_formal={}
        links={p:{} for p in RULES}
        for lo,hi in ranges:
            current={k:v for k,v in strict.items() if lo<=v.at<hi}
            all_formal.update(current)
            for p in RULES:
                for f in each[p].values():
                    if f.hit and f.cue.at>=lo and f.link in current:
                        assert f.link not in links[p] and f.cue.at<hi
                        links[p][f.link]=f
        groups=cells(all_formal.values(),lambda x:x)
        for p in RULES:
            forecasts=cells([f for f in each[p].values() if any(lo<=f.cue.at<=hi-LAG for lo,hi in ranges)],lambda f:f.cue)
            for pt,rg in CELLS:
                seq=forecasts[pt,rg]
                formal=groups[pt,rg]
                official={c.key_at for c in formal}
                base=official.intersection(links[Q])
                match=official.intersection(links[p])
                inner={c.key_at for c in formal if any(lo+LAG<=c.at<hi-LAG for lo,hi in ranges)}
                both=[links[p][k] for k in inner.intersection(match)]
                assert all(f.bp is not None for f in both)
                n=len(formal)
                pre=[f for f in seq if f.cue.branch==EARLY]
                missing=changed=0;pair=[]
                for f in pre:
                    c=f.cue
                    orig=each[Q].get((c.sig,c.follow))
                    if not orig:missing+=1;continue
                    assert orig.cue.at>c.at
                    if c.identity!=orig.cue.identity:changed+=1;continue
                    if any(lo<=c.at<orig.cue.at<=hi-LAG for lo,hi in ranges):pair.append((f,orig))
                stats=summary(seq)
                row=dict(平台=venue,分期=term,点型=pt,行情=rg,方案=p,**stats,
                    正式点=n,提前覆盖=len(match),覆盖率=ratio(len(match),n),新增=len(match-base),丢失=len(base-match),
                    全体平均早分钟=round(sum(links[p][k].lead*5 for k in match)/n,6) if n else None,
                    共同正式=len(inner),早5分且顺向=sum(f.bp>0 and f.lead>=1 for f in both),
                    早10分且顺向=sum(f.bp>0 and f.lead>=2 for f in both),
                    第三柱发报=len(pre),第三柱命中=sum(f.hit for f in pre),第三柱顺向=sum(f.bp>0 for f in pre),
                    至总截止未见原快验=missing,原快验极值已变=changed,同段同极值配对=len(pair),
                    成对第三柱顺向=sum(f.bp>0 for f,q in pair),成对原快验顺向=sum(q.bp>0 for f,q in pair),
                    成对平均早分钟=round(sum((q.cue.at-f.cue.at)//M for f,q in pair)/len(pair),6) if pair else None)
                yield row


def run(job,target):
    target.mkdir(exist_ok=False,parents=True)
    detail=[];schedules=[];inputs={};audit={}
    for venue in VENUES:
        src=job/('x1/phase' if venue=='OKX' else 'phase')/venue
        proof=job/('w1'+venue[0])/'时钟检查.json'
        report=json.loads(proof.read_bytes())
        assert report['版本']=='W1' and report['平台']==venue
        inputs[proof.relative_to(job).as_posix()]=digest(proof)
        check_files={'分格明细.csv':job/'compare5/分格明细.csv','五种起点.csv':job/'x1/复核/五种起点.csv',
                     '分桶重算.csv':job/'detail-c/分桶重算.csv'}
        assert len(report['输入'])==42 and all(digest(check_files.get(name,src/name))==h for name,h in report['输入'].items())
        train=[];cuts=[];check=[]
        for offset in range(1,5):
            for coin in COINS:train.extend(history(src/str(offset),coin,offset))
        for coin in COINS:
            # 只取季度以前的候选和已结算记录，移除截断后的快验、正式及价格。
            cut=CUTS[8]
            short=history(src/'1',coin,1,cut)
            assert short
            original=history(src/'1',coin,1)
            assert short==[r for r in original if r[0]+2*LAG<cut]
            check.append(dict(币=coin,偏移分钟=1,训练截至=stamp(cut),第三柱=len(short)))
        rules={}
        for cut in CUTS:
            allowed,stats=learn(venue,train,cut)
            assert (allowed,stats)==learn(venue,[r for r in train if r[0]+2*LAG<cut],cut)
            rules[cut]=allowed
            schedules.extend(stats)
        strict={};each={p:{} for p in RULES};trace=[]
        for coin in COINS:
            fp,book,rows=primary(src/'0',coin,rules,cuts)
            assert not set(strict).intersection(fp)
            strict.update(fp)
            for p in RULES:
                assert not set(each[p]).intersection(book[p])
                each[p].update(book[p])
            trace.extend(rows)
        write_gzip(target/(venue+'逐条.csv.gz'),trace)
        audit[venue]=dict(训练截断=check,发报截断=cuts,训练记录=len(train),启用格次=sum(map(len,rules.values())),
                          全程正式=len(strict),全程各法={p:len(b) for p,b in each.items()})
        detail.extend(evaluate(venue,strict,each))
        print(venue,len(train),audit[venue]['启用格次'],len(trace),flush=True)
    baseline={(r['平台'],r['分期'],r['点型'],r['行情']):r for r in detail if r['分期']!='启用后至8月' and r['方案']==Q}
    for file,fields in [('compare5/分格明细.csv',('满期','顺向','命中','提前覆盖','正式点','全体平均早分钟')),
                        ('l2/提前且顺向分格.csv',('共同正式','早5分且顺向','早10分且顺向')),
                        ('l2/正式补位分格.csv',('早报','早报顺向','早报命中'))]:
        inputs[file]=digest(job/file)
        n=0
        for r in read_csv(job/file):
            if r['方案']!=Q or r.get('偏移分钟','0')!='0':continue
            row=baseline[r['平台'],r['分期'],r['点型'],r['行情']]
            for k in fields:
                key={'早报':'满期','早报命中':'命中','早报顺向':'顺向'}.get(k,k)
                assert row[key]==(float(r[k]) if r[k] else None),(file,k,r,row)
            n+=1
        assert n==len(baseline)==1008
    assert len(detail)==len(VENUES)*len(TERMS)*len(RULES)*len(CELLS)
    assert len(schedules)==len(VENUES)*len(CUTS)*len(GRID)
    table(target/'主表.csv',[r for r in detail if r['点型']==r['行情']==BOTH])
    table(target/'分格.csv',detail)
    table(target/'季度规则.csv',schedules)
    dump(target/'核对.json',dict(版本='T3',输入=inputs,程序=digest(Path(__file__)),核对=audit,
        原快验分格=len(baseline),规则格=len(schedules),分格=len(detail),
        输出={p.name:digest(p) for p in sorted(target.iterdir())}))
    print('T3_PASS',len(schedules),len(detail),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for field in ('job','target'):cli.add_argument(field,type=Path)
    run(**vars(cli.parse_args()))
