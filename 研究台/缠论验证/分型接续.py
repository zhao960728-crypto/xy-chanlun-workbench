"""D1。延伸首报后是否值得等到反向分型出现。对照策略不读取未来的正式信号。"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass,field
import argparse,csv,gzip,io,json
from decimal import Decimal
from pathlib import Path
from 分型样本 import (W,VENUES,COINS,TURN,EXT,FORMAL,OLD,NEW,TRANSFER,COMMON,DEC,cue,settle,
                    frame,summary,read_csv,avg,include,stamp,spans,table,digest,dump,check_ledger)
from 分型协同 import summarize,paired_ci,current,make_key,CUT

Q='原快验'
D1='D1'
F='等到分型'
MODES=(Q,D1,1,2,3,5,F)
CAPS={'一类':(0,1,2),'二类':(0,1,1),'类二':(1,2,2),'三类':(0,1,2)}
CHECK=(OLD,NEW,TRANSFER,COMMON,DEC,'2023年','2024年','2025年前段')


def side_reg(c):
    return '未预热' if c.z is None else '震荡' if c.state=='震荡' else '顺势' if c.side*c.z>=1 else '逆势'


@dataclass
class Route:
    base:object
    quote:tuple
    close:Decimal
    atr:Decimal
    limit:int
    active:bool=True
    fired:dict=field(default_factory=dict)
    last:int=0

    @classmethod
    def launch(cls,c,row):
        assert row['firstQuick']=='1' and row['eligible']=='1'
        reg=side_reg(c)
        lim=0 if reg=='未预热' else CAPS[c.family][('顺势','震荡','逆势').index(reg)]
        self=cls(c,current(row),Decimal(row['close']),Decimal(row['atr']),lim,last=c.at)
        if c.branch==TURN:
            self.fired={n:(c.seq,'原生分型') for n in MODES}
        else:
            assert c.branch==EXT and row['selected']=='1'
            self.fired[Q]=(c.seq,'原生延伸')
            if lim==0:
                self.fired[D1]=(c.seq,'原生延伸')
        return self

    def see(self,row):
        """不记录未来。版本或收盘中断后重新达标才第一次发。"""
        t=int(row['at'])
        assert t>self.last
        self.active=(self.active and self.last+W==t and current(row)==self.quote
                     and row['eligible']=='1')
        self.last=t
        if not self.active and row['quick']!='1':
            return
        lag=(t-self.base.at)//W
        fall=(self.close-Decimal(row['close']))*self.base.side*4>=self.atr
        turn=row['opposite']=='1'
        for rule in MODES:
            if rule in self.fired:
                continue
            if not self.active:
                why='重新达标'
            elif turn:
                why='分型与到期同根' if rule!=F and lag==(self.limit if rule==D1 else rule) else '延伸后分型'
            elif rule==F:
                continue
            elif rule==D1 and fall and lag<self.limit:
                why='幅度回落'
            elif lag>=(self.limit if rule==D1 else rule):
                why='到期'
            else:
                continue
            self.fired[rule]=(int(row['seq']),why)


def simulate(folder,prices,coin):
    raw=frame(prices/(coin+'_bars.csv'))
    meta=json.loads((folder/(coin+'.ready')).read_bytes())
    assert int(raw[0,0])==meta['firstOpen'] and int(raw[-1,0])+W==meta['lastClose']
    routes={}
    active={}
    clock=0
    for i,r in enumerate(read_csv(folder/(coin+'.csv'))):
        t=int(r['at'])
        assert int(r['seq'])==i and t>=clock
        clock=t
        k=(coin,r['id'],int(r['follow']))
        obj=routes.get(k)
        if r['firstQuick']=='1':
            assert obj is None and r['quick']=='1'
            c=cue(coin,raw,r,EXT if r['selected']=='1' else TURN)
            routes[k]=Route.launch(c,r)
            active[i]=c
        elif obj and len(obj.fired)<len(MODES):
            n=len(obj.fired)
            obj.see(r)
            if n!=len(obj.fired):
                active[i]=cue(coin,raw,r,obj.base.branch)
                assert active[i].at>obj.base.at
        elif not obj:
            assert r['quick']!='1'
    assert len(routes)==meta['quick']
    # 发报时钟全部固定后再打开处置表、正式账本及价格标签。
    scores={int(a['seq']):settle(active[int(a['seq'])],raw,a)
            for a in read_csv(folder/(coin+'_outcomes.csv')) if int(a['seq']) in active}
    assert len(scores)==len(active)
    formal=[settle(cue(coin,raw,r,FORMAL),raw) for r in read_csv(folder/(coin+'_formal.csv'))]
    real={v.cue.key_at for v in formal}
    assert len(real)==len(formal) and all(not r.hit or r.link in real for r in scores.values())
    plans={n:{} for n in MODES}
    for k,r in routes.items():
        for n,(seq,action) in r.fired.items():
            e=scores[seq]
            assert k==make_key(e.cue)
            if action!='重新达标':
                assert e.cue.identity==r.base.identity and e.cue.version==r.base.version
            plans[n][k]=(e,action)
    return plans,formal


def compare(before,after):
    return [(m,key,e.cue.at,e.cue.seq,why) for m in MODES for key,(e,why) in after[m].items()
            if e.cue.at<=before]


def keyset(seq,period,formal):
    real={x.cue.key_at for x in include(formal,period)}
    kept={v.link:v for v in include(seq,period) if v.hit and v.link in real
          and any(a<=v.cue.at<v.result_at<b for a,b in period)}
    return kept


def cmp_end(seq1,seq2):
    orig={make_key(e.cue):e for e in seq1}
    shared=[(orig[make_key(e.cue)],e) for e in seq2 if make_key(e.cue) in orig]
    eq=[(a,b) for a,b in shared if a.cue.identity==b.cue.identity and a.cue.version==b.cue.version]
    valid=[(a,b) for a,b in eq if a.cue.at<b.cue.at<a.cue.at+6*W]
    return dict(同号=len(shared),同版=len(eq),同版推迟=sum(b.cue.at>a.cue.at for a,b in eq),
                同版均等分=avg([(b.cue.at-a.cue.at)//60000 for a,b in eq]),
                可比推迟=len(valid),原价顺向=sum(a.bp>0 for a,b in valid),
                各满六根=sum(b.bp>0 for a,b in valid),同原截止=sum(b.cue.side*(a.exit-b.entry)>0 for a,b in valid),
                变顺=sum(a.bp<=0<b.bp for a,b in valid),变逆=sum(a.bp>0>=b.bp for a,b in valid))


def name(n):
    return n if type(n)==str else f'上限{n}根'


def group_rows(meta,due,plans,groups):
    cells=defaultdict(list)
    for x in due:
        k=make_key(x.cue)
        orig=plans[Q][k][0].cue
        y=plans[meta['方案']][k][1]
        fields=[('原分支',orig.branch),('实际行为',y),('当前行情',x.cue.state),
                ('发报点类',x.cue.family),('发报名称',x.cue.point),('币',x.cue.coin)]
        if orig.branch==EXT:
            fields.extend([('原延伸格',orig.family+'·'+side_reg(orig)),('原延伸行情',orig.state)])
        for item in fields:
            cells[item].append(x)
    for (field,label),records in cells.items():
        groups.append(dict(**meta,分层=field,组别=label,**summary(records)))


def write_gzip(path,rows):
    with gzip.GzipFile(str(path),'xb',compresslevel=4,mtime=0) as z,io.TextIOWrapper(z,encoding='utf-8-sig',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def run(prior,job,prefix,target):
    target.mkdir(exist_ok=False,parents=True)
    desc,times,pairs,clocks,groups,delta=[],[],[],[],[],[]
    for venue in VENUES:
        plans={r:{} for r in MODES}
        formal=[]
        for coin in COINS:
            data,now=simulate(job/'stream'/venue,prior/('long-'+venue),coin)
            check_ledger([v[0] for v in data[Q].values()]+now,prior/('app-long-'+venue)/(coin+'.json'))
            early,_=simulate(prefix/venue,prefix/venue,coin)
            test=compare(CUT,early)
            assert test==compare(CUT,data)
            clocks.append(dict(平台=venue,币=coin,截止=stamp(CUT),方案数=len(MODES),时钟数=len(test),差异=0))
            for m in MODES:
                plans[m].update(data[m])
            formal.extend(now)
        for m in MODES:
            for k,(q,_) in plans[Q].items():
                obs,act=plans[m].get(k,(None,'未发'))
                x=q.cue
                y=obs.cue if obs else None
                times.append(dict(平台=venue,方案=name(m),币=x.coin,编号=x.sig,跟随=x.follow,点型=x.point,
                    原分支=x.branch,原快验=stamp(x.at),原行情=x.state,原有向=side_reg(x),原版本=x.version,
                    原极值毫秒=x.extreme,原极值价=x.price,原处置=q.status,原顺向bp=q.bp,动作=act,
                    发出=stamp(y.at) if y else None,发出毫秒=y.at if y else None,
                    版本=y.version if y else None,极值毫秒=y.extreme if y else None,极值价=y.price if y else None,
                    行情=y.state if y else None,等候根数=(y.at-x.at)//W if y else None,
                    处置=obs.status if y else None,处置毫秒=obs.result_at if y else None,
                    命中提前根=obs.lead if y else None,次开=obs.entry if y else None,第六收=obs.exit if y else None,
                    六根bp=obs.bp if y else None))
        seq={m:sorted([v[0] for v in plans[m].values()],key=lambda x:(x.cue.at,x.cue.coin,x.cue.seq)) for m in MODES}
        print('D1',venue,{k:len(v) for k,v in seq.items()},len(formal),flush=True)
        for period,interval in spans().items():
            base,due0,book0=summarize(seq[Q],formal,interval)
            kept0=keyset(seq[Q],interval,formal)
            assert len(kept0)==base['提前覆盖']
            for m in MODES:
                values,due,book=summarize(seq[m],formal,interval)
                kept=keyset(seq[m],interval,formal)
                assert len(kept)==values['提前覆盖']
                lost=kept0.keys()-kept.keys()
                gain=kept.keys()-kept0.keys()
                meta=dict(平台=venue,分期=period,方案=name(m))
                desc.append(dict(**meta,**values,丢失=len(lost),新增=len(gain),
                            早报差pp=round(values['顺向率']-base['顺向率'],6),
                            覆盖差pp=round(values['覆盖率']-base['覆盖率'],6),
                            全体平均提前差分=round(values['全体平均早分钟']-base['全体平均早分钟'],6)))
                for change,items in [('丢失',lost),('新增',gain)]:
                    for key in sorted(items):
                        rec=(kept if change=='新增' else kept0)[key]
                        delta.append(dict(**meta,变化=change,币=rec.cue.coin,编号=rec.cue.sig,点型=rec.cue.point,
                                          跟随=rec.cue.follow,极值时刻=stamp(rec.cue.extreme),极值价=rec.cue.price,
                                          早报=stamp(rec.cue.at),正式=stamp(rec.result_at)))
                if period in CHECK and m in (Q,D1,F):
                    group_rows(meta,due,plans,groups)
                if period in CHECK and m!=Q:
                    lo,hi,n=paired_ci(due0,due,interval)
                    b0,b1,_=paired_ci(book0,book,interval)
                    pairs.append(dict(**meta,**cmp_end(due0,due),有效重抽=n,早报下限pp=lo,
                                      早报上限pp=hi,整套下限pp=b0,整套上限pp=b1))
    for file,records in [('方案',desc),('时钟',clocks),('配对',pairs),('分层',groups),('覆盖变化',delta)]:
        table(target/(file+'.csv'),records)
    write_gzip(target/'全时钟.csv.gz',times)
    dump(target/'指纹.json',dict(方案='D1',上限=CAPS,程序=digest(Path(__file__)),
         复用={n:digest(Path(__file__).with_name(n)) for n in ['分型样本.py','分型协同.py']},
         输入=digest(job/'stream/连续输入.json'),截断=digest(prefix/'截断记录.json'),重抽种子=20261227,
         输出={p.name:digest(p) for p in sorted(target.iterdir())},覆盖变更行数=len(delta)))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('请启用断言')
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('prior','job','prefix','target'):
        parser.add_argument(key,type=Path)
    run(**vars(parser.parse_args()))
