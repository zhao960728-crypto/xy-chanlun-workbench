"""只从冻结的逐号首报选择计分。用独立的正式账逐笔追溯原极值，比较上限和分组。"""
from __future__ import annotations
from dataclasses import dataclass
from 抢先估计 import (Path,STUDY,PLANS,checked,zipped,json,np,digest,write_gzip,table,dump,M,W,LAG,DAY,
                    VENUES,COINS,ms,stamp,argparse,END,Counter,defaultdict)
from 量价核算 import INTERVALS,MAIN,read_csv,POINTS,BOTH,TYPES,week

SEED=271212
N=10000
HIT='原极值确认'
NAME={'1':'一','2':'二','3':'三','2S':'类二'}


def family(code):
    name=code.split('/')[-1]
    assert name[-1] in 'BS'
    base=NAME[name[:-1]]
    return base+('买' if name[-1]=='B' else '卖'),base if base=='类二' else base+'类'


def rounded(x):return round(float(x),8) if x is not None and np.isfinite(x) else None
def pct(x,n):return rounded(100*x/n) if n else None


@dataclass(slots=True)
class Event:
    key:tuple
    label:str
    group:str
    t:int
    src:str
    status:str
    end:int
    target:tuple
    win:int
    late:int
    start:int
    finish:int
    sign:int
    lead:int

    def matches(self,scope):return scope in (BOTH,self.key[0],self.label,self.group)

    @property
    def hit(self):return self.status==HIT


def target(k,extreme,price,end):
    return k+(int(extreme),round(float(price)*100),int(end))


def load(job,study,v,s):
    results={};formal={};raw={}
    for c in COINS:
        for x in checked(study/'l4-release'/'closefull',f'完整/{v}/{s}-{c}.csv.gz','文件'):
            k=(c,x['id'],x['follow'])
            if x['formal']=='1':
                row=target(k,x['extreme'],x['price'],x['at'])
                assert row not in formal
                formal[row]=family(x['id'])
                continue
            if x['quick']=='1':src='Q'
            elif x['used'] and x['trial']=='1':src='L'
            else:continue
            raw[k,src]=(x['at'],x['version'],x['extreme'],x['price'],x['status'],x['end'],x['entry'],x['finish'],None,None)
        base=study/'risk-edge'/'计分'/'时钟'
        for x,y in zip(checked(base,f'{v}-{s}-{c}-机会.csv.gz'),checked(base,f'{v}-{s}-{c}-结局.csv.gz'),strict=True):
            k=(c,x['编号'],x['跟随'])
            assert x['序号']==y['序号'] and x['时间']==y['时间']
            raw[k,'E']=(x['时间'],x['版本'],x['极值时'],x['极值价'],y['处置'],y['处置时'],y['次开'],y['终点'],y['顺向'],y['迟两分等长'])
    books={name:{} for name in PLANS}
    for r in checked(job/'ahead12',f'{v}-{s}-动作.csv.gz'):
        key=(r['币'],r['编号'],r['跟随'])
        t=int(r['时间']);src=r['来源'];d=int(r['方向'])
        at,ver,ext,price,status,end,o,c,ok,late=raw.pop((key,src))
        assert t==int(at) and r['版本']==ver and int(ext)==int(r['极值时']) and float(price)==float(r['极值价'])
        resolved=int(end or 0)
        link=target(key,ext,price,resolved)
        if status==HIT:assert link in formal and t<resolved<=t+LAG
        if resolved:assert t<resolved<=t+LAG
        if t<=END-LAG:
            seq=r['方向组合']
            assert int(r['开0'])==round(float(o)*100) and int(r['收30'])==round(float(c)*100)
            assert int(seq[0])==int((float(c)-float(o))*d>0)
            if ok is not None:assert ok==seq[0] and late==seq[1]
            win,later=int(seq[0]),int(seq[1])
        else:win=later=-1
        row=Event(key,*family(key[1]),t,src,status,resolved,link,win,later,int(r['开0'] or 0),int(r['收30'] or 0),
                  d,(resolved-t)//M if status==HIT else 0)
        results[key,src]=row
        for plan in r['方案'].split():
            assert key not in books[plan]
            books[plan][key]=row
    assert not raw and all(set(books['Q'])<=set(b) for b in books.values())
    return books,formal,results


def segmented(books,formal,a,b):
    scope={k:val for k,val in formal.items() if a<=k[-1]<b}
    center={k for k in scope if a+LAG<=k[-1]<b-LAG}
    ripe={};early={}
    for plan,records in books.items():
        ripe[plan]={k:r for k,r in records.items() if a<=r.t<=b-LAG}
        early[plan]={r.target:r for r in records.values() if r.hit and a<=r.t<r.end<b}
        assert all(k in scope for k in early[plan]) and all(x.win>=0 for x in ripe[plan].values())
    return scope,center,ripe,early


def margins(meta,scope,center,ripe,early,allgroups):
    records=[]
    for group in (BOTH,*COINS,*TYPES,*POINTS) if allgroups else (BOTH,):
        listed={k for k,(p,f) in scope.items() if group in (BOTH,k[0],p,f)}
        middle=listed&center
        m=len(listed)
        q={k for k in early['Q'] if k in listed}
        qgood={k for k in q&center if early['Q'][k].lead>=10 and early['Q'][k].win}
        for name,seq in ripe.items():
            items=[r for r in seq.values() if r.matches(group)]
            n=len(items);yes=sum(x.win for x in items);ok=sum(x.hit for x in items)
            labels={k for k in early[name] if k in listed}
            lead=sum(early[name][k].lead for k in labels)
            joint={k for k in labels&center if early[name][k].lead>=10 and early[name][k].win}
            late=sum(x.late for x in items)
            summary=meta|dict(分组=group,方案=name,满期=n,顺向=yes,顺向率=pct(yes,n),命中=ok,确认率=pct(ok,n),
                 迟两分等长=late,迟两分等长率=pct(late,n),正式点=m,提前覆盖=len(labels),覆盖率=pct(len(labels),m),
                 总提前分=lead,全体平均早分钟=rounded(lead/m if m else None),共同正式=len(middle),
                 早10分且顺=len(joint),早10分且顺率=pct(len(joint),len(middle)),新增覆盖=len(labels-q),丢失原覆盖=len(q-labels),
                 早十顺增加=len(joint-qgood),早十顺丢失=len(qgood-joint),十顺净增=len(joint)-len(qgood),
                 E抢先=sum(x.src=='E' for x in items),L抢先=sum(x.src=='L' for x in items))
            for k in (1,2,5,10,15,20,30):
                summary[f'共同早{k}分']=sum(early[name][p].lead>=k for p in labels&center)
            if name=='Q':ref=summary.copy()
            for k in ('顺向率','确认率','覆盖率','全体平均早分钟','早10分且顺率','迟两分等长率'):
                summary[k+'差']=rounded(summary[k]-ref[k]) if None not in (ref[k],summary[k]) else None
            records.append(summary)
    return records


def utc_week(t):return (t//DAY+3)//7


def bands(meta,scope,center,ripe,early,a,b):
    base=utc_week(a);n=utc_week(b-1)-base+1
    x=np.zeros((n,len(PLANS),9))
    for j,name in enumerate(PLANS):
        for r in ripe[name].values():x[utc_week(r.t)-base,j,:4]+=(1,r.win,r.hit,r.late)
        for k in scope:
            r=early[name].get(k)
            x[utc_week(k[-1])-base,j,4:]+=(1,r is not None,r.lead if r else 0,k in center,bool(k in center and r and r.lead>=10 and r.win))
    def score(q):
        n,y,ok,late,m,e,t,core,j=np.moveaxis(q,2,0)
        assert np.all((n>0)&(m>0)&(core>0))
        return np.stack((100*y/n,100*ok/n,100*e/m,t/m,100*j/core,100*late/n),axis=2)
    rng=np.random.default_rng(SEED)
    samples=[score(x.sum(0,keepdims=True))]
    for _ in range(N//1000):
        w=rng.multinomial(n,np.full(n,1/n),size=1000)
        samples.append(score((w@x.reshape(n,-1)).reshape(-1,len(PLANS),9)))
    all_rates=np.concatenate(samples)
    for j,k in enumerate(PLANS[1:],1):
        for ref in (('Q','L逐分','R10L') if k=='A12' else ('Q',)):
            d=all_rates[:,j,:]-all_rates[:,PLANS.index(ref),:]
            lo,hi=np.quantile(d[1:],[.025,.975],axis=0)
            for m,name in enumerate(('顺向率','确认率','覆盖率','全体平均早分钟','早10分且顺率','迟两分等长率')):
                yield meta|dict(方案=k,对照=ref,指标=name,差额=rounded(d[0,m]),下界=rounded(lo[m]),上界=rounded(hi[m]),周数=n,次数=N)


def pivot(meta,seq):
    q=seq['Q']
    for name in ('R10L','A12','双风险','早价','临价'):
        new=seq[name]
        for tag in ('E','L'):
            sel=[r for r in new.values() if r.src==tag]
            pairs=[(z,q[z.key]) for z in sel if z.key in q]
            assert all(z.t<y.t and z.sign==y.sign for z,y in pairs)
            add=[z for z in sel if z.key not in q]
            missing=[z for k,z in q.items() if k not in new] if tag=='E' else []
            # 只比较同一编号、同方向、同跟随层，先固定原快验价格终点替换起价，再换回本次真实终点。
            same=sum((y.finish-z.start)*z.sign>0 for z,y in pairs)
            old=sum(y.win for z,y in pairs);fresh=sum(z.win for z,y in pairs)
            yield meta|dict(方案=name,来源=tag,生效=len(sel),原号双方=len(pairs),原号顺=old,仅换起价顺=same,实测同号顺=fresh,
                起价净变=same-old,终点净变=fresh-same,同号顺向净变=fresh-old,本段单有新报=len(add),新报顺=sum(x.win for x in add),
                早报中换价=sum(z.target[3:5]!=y.target[3:5] for z,y in pairs),同号原中现未中=sum(y.hit and not z.hit for z,y in pairs),
                新报未中=sum(not z.hit for z in add),早报反使原号未在段内满期=len(missing) if tag=='E' else None)


def run(job,out,study=STUDY):
    out.mkdir(exist_ok=False,parents=True)
    counts=[];uncertainty=[];parts=[];brief=[]
    baseline={(x['平台'],x['偏移'],x['分期'],x['方案']):x for x in read_csv(study/'risk-edge'/'计分'/'计量'/'时距.csv') if x['方案'] in PLANS}
    checked_rows=0
    for v in VENUES:
        for s in range(5):
            books,formal,_=load(job,study,v,s)
            for period,(a,b) in INTERVALS.items():
                tag=dict(平台=v,偏移=s,分期=period)
                pieces=segmented(books,formal,a,b)
                scores=margins(tag,*pieces,period in MAIN)
                total=[x for x in scores if x['分组']==BOTH]
                counts.extend(scores)
                if period in MAIN:
                    uncertainty.extend(bands(tag,*pieces,a,b))
                    parts.extend(pivot(tag,pieces[2]))
                    if s==0:brief.extend(total)
                for x in total:
                    key=(v,str(s),period,x['方案'])
                    if key not in baseline:continue
                    ref=baseline.pop(key)
                    for col in ('满期','顺向','命中','迟两分等长','正式点','提前覆盖','总提前分','共同正式','早10分且顺','新增覆盖','丢失原覆盖','E抢先','L抢先'):
                        assert x[col]==int(ref[col]),(key,col,x[col],ref[col])
                    checked_rows+=1
            print(v,s,checked_rows,flush=True)
    assert checked_rows==400 and not baseline
    for label,rows in [('主起点',brief),('时距',counts),('周区间',uncertainty),('取价变化',parts)]:
        table(out/(label+'.csv'),rows)
    dump(out/'核验.json',dict(版本='A12',原表核对=checked_rows,样本组=len(counts),周抽样=N,种子=SEED,代码=digest(Path(__file__)),
         文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('A12_TEST_PASS',checked_rows,len(counts),len(uncertainty))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',type=Path);p.add_argument('--studies',type=Path,default=STUDY)
    args=p.parse_args()
    run(args.job,args.out or args.job/'aheadperf',args.studies)
