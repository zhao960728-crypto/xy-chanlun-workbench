"""从完整原始内核账复核临收量价。先逐次判定与训练时间，再按真实相位从五分钟原价独立计算展示值。"""
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter,defaultdict
import argparse,json,math
from decimal import Decimal
from 量价样本 import VENUES,COINS,read_csv,zipped,frame,dump,digest,base,table,original,W,M,END

DAY=M*1440
GUARD=DAY+240*M
def rawcheck(bars,d,s,side,errors):
    t=int(d['at'])
    j=(t-int(bars[0,0]))//W-1
    assert j>=0 and int(bars[j,0])+W==t
    dt=datetime.fromtimestamp(t/1000,timezone.utc)
    q=dt.replace(month=(dt.month-1)//3*3+1,day=1,hour=0,minute=0,second=0)
    at=int(q.timestamp()*1000);since=int(q.replace(year=dt.year-2).timestamp()*1000)
    assert int(d['quarter'])==at
    if j<300:
        # 首 300 根只能记录实际时刻，任何高周期和方向数值都应为空，绝不能以 0 替代。
        assert d['samples']==d['include']=='0'
        assert all(v=='' for k,v in d.items() if k not in ('key','at','include','shift','quarter','samples'))
        return
    close=bars[:,4];volume=bars[:,5]
    def check(k,value):
        if value==None:assert d[k]=='';return
        diff=abs(float(d[k])-value)
        errors[k]=float(max(diff,errors[k]))
        assert math.isclose(float(d[k]),value,abs_tol=1e-6,rel_tol=1e-6),(t,k,d[k],value)
    for n in (15,60,240):
        h=n//5;b=j-(j+1)%h
        assert int(d[f't{n}'])==int(bars[b,0])+W==(t//(M*n)*n+s)*M<=t
        delta=[close[b-i*h]-close[b-i*h-h] for i in range(4)]
        den=math.sqrt(4*sum(z*z for z in delta))
        check(f'm{n}',side*sum(delta)/den if den else 0)
    for k,n in [('brief',6),('slow',36)]:
        length=sum(abs(close[z]-close[z-1]) for z in range(j+1-n,j+1))
        check(k,side*(close[j]-close[j-n])/length if length else 0)
    for k,n,r in [('volume',1,20),('recent',6,36)]:
        current=sum(volume[j+1-n:j+1])/n
        mean=sum(volume[j+1-n-r:j+1-n])/r
        check(k,current/mean if mean>0 else None)
    def vol(a,k):return sum(abs(close[z]-close[z-1]) for z in range(a+1-k,a+1))/k
    denom=vol(j-6,72)
    value=math.tanh(math.log(max(.01,min(100,vol(j,6)/denom)))) if denom>0 else 0.
    check('activity',value)
    fst=max(since+s*M,int(bars[0,0])+301*W)
    lst=at-GUARD-W+s*M
    n=max(0,(lst-fst)//W+1)
    assert int(d['samples'])==n and bool(d['score'])==(n>=60*288)
    if n:assert (fst,lst)==(int(d['first']),int(d['last']))
    else:assert not d['first'] and not d['last']

def reference(venue,coin,shift,job,native,check,groups,errors):
    portion=f'{venue}-{shift}-动作.csv.gz'
    assert digest(job/'ahead12'/portion)==check[portion]
    actions={(r['编号'],r['跟随'],r['来源']):r for r in zipped(job/'ahead12'/portion)
             if r['币']==coin and r['来源'] in ('L','Q')}
    root=native/'完整'/venue
    rows=(r for r in zipped(root/f'{shift}-{coin}.csv.gz') if r['quick']=='1' or r['trial']=='1')
    numbers=Counter();keep=set();entered=set();later=set()
    for x,d in zip(rows,zipped(root/f'{shift}-{coin}-flow.csv.gz'),strict=True):
        assert x['at']==d['at'] and x['key']==d['key']
        key=x['id'],x['follow']
        src='Q' if x['quick']=='1' else 'L'
        r=actions.pop((*key,src))
        for k,y in [('at','时间'),('side','方向'),('version','版本'),('extreme','极值时'),('price','极值价'),('close','收盘')]:
            assert Decimal(r[y])==Decimal(x[k])
        yes='临价' in r['方案'].split()
        numbers[src]+=1
        if src=='Q':
            assert all(v=='' for k,v in d.items() if k not in ('key','at','include'))
            assert yes==(key not in keep)
            if key in entered:numbers['入选去重']+=1
            if key in later:numbers['未过回原']+=1
        else:
            assert int(d['shift'])==int(d['at'])//M%5==int(r['实际起点'])
            groups[int(d['shift'])].append((d,int(r['方向'])))
            if not d['t15']:numbers['未满预热']+=1
            assert bool(d['score'])==bool(r['当时报向'])
            if d['score']:
                assert d['quarter']==r['估计季初'] and d['last']==r['训练止']
                diff=abs(Decimal(d['score'])-Decimal(r['当时报向']))
                errors['score']=max(float(diff),errors['score'])
                assert diff<=Decimal('1e-10')
                if diff:numbers['读数末位差']+=1
            else:numbers['训练不足']+=1
            assert yes==(float(d['score'] or 0)>0)
            if yes:entered.add(key);numbers['同向L']+=1
            else:later.add(key)
        assert int(d['include'])==yes
        if yes:
            assert key not in keep
            keep.add(key);numbers['合计首报']+=1
    assert not actions
    return {'平台':venue,'币':coin,'偏移':shift,**{k:numbers[k] for k in
            ['Q','L','同向L','训练不足','未满预热','合计首报','未过回原','入选去重','读数末位差']}}

def run(job,native,out,baseline=None):
    out.mkdir(parents=True,exist_ok=False)
    spec=json.loads((native/'核验.json').read_bytes())
    assert spec['版本']=='chan-close-flow-1.0'
    saved=spec['文件'].copy()
    ref=json.loads((job/'ahead12/核验.json').read_bytes())['输出']
    matches=[];prefix=[];details=[];errors=Counter()
    for row in read_csv(native/'时段.csv'):
        end=int(row['截止']);names=[row['文件'],row['文件'].replace('.csv.gz','-flow.csv.gz')]
        for i,name in enumerate(names):
            p=native/name
            sig=digest(p)
            assert sig==saved.pop(name)
            if i==0 and baseline is not None:
                assert digest(baseline/name)==sig
                matches.append({'文件':name,'SHA256':sig})
        if end==END:continue
        seq=zipped(native/names[1]);whole=zipped(native/'完整'/row['平台']/Path(names[1]).name)
        n=hit=0
        for a,b in zip((x for x in whole if int(x['at'])<=end),seq,strict=True):
            assert a==b,(a,b)
            n+=1;hit+=int(int(b['at'])==end and bool(b['shift']))
        assert not int(row['选中']) or hit>0
        prefix.append(dict(**row,核对=n,当刻判定=hit))
    assert not saved and len(prefix)==16
    for v in VENUES:
        for c in COINS:
            groups=defaultdict(list)
            for s in range(5):details.append(reference(v,c,s,job,native,ref,groups,errors))
            assert sorted(groups)==list(range(5))
            for s,items in groups.items():
                f=base(job/'reflow',v)/str(s)/(c+'_bars.csv')
                assert digest(f)==original(v)['输入'][f'{s}/{c}_bars.csv']
                bars=frame(f)
                for d,side in items:rawcheck(bars,d,s,side,errors)
            print(v,c,'价格与高周期复核',sum(map(len,groups.values())),flush=True)
    sums={k:sum(d[k] for d in details) for k in details[0] if k not in ('平台','币','偏移')}
    assert [sums[k] for k in ('Q','L','同向L','训练不足','未过回原','入选去重')]==[109996,3447,1013,130,15,9]
    assert sums['未满预热']==2
    if matches:
        assert len(matches)==36
        table(out/'原版同一性.csv',matches)
    table(out/'截点.csv',prefix)
    table(out/'分组.csv',details)
    info=dict(**sums,截点=len(prefix),截断记录=sum(r['核对'] for r in prefix),最大误差=dict(errors),原账对照=len(matches),
          版本=spec['版本'],本机=digest(native/'核验.json'),复核程序=digest(Path(__file__)))
    dump(out/'一致性.json',info)
    print('CLOSE_FLOW_MATCH',info)

if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('job','native','out'):p.add_argument(k,type=Path)
    p.add_argument('--baseline',type=Path)
    run(**vars(p.parse_args()))
