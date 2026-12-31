"""逐号核对桌面与独立方向模型。校验季度、输入截止、价量因子、分界、版本和截断重播。"""
from __future__ import annotations
import argparse,json,math
from pathlib import Path
import numpy as np
from 量价桌面 import CLOCKS
from 量价底稿 import M,W,base,CODE,VENUES,COINS
from 量价前推 import DAY,LAG,FORM,ms,stamp,zipped,read_csv,digest,dump,table
from 量价样本 import frame

TAGS={'高':'上档','中':'中档','低':'下档','无':'未分档'}


def raw_factors(five,i,side):
    def pressure(step):
        k=(i+1)//step*step-1
        c=five[k-4*step:k+1:step,4]
        assert len(c)==5 and k<=i
        d=np.diff(c);den=math.sqrt(4*sum(d*d))
        return int(five[k,0])+W,side*(c[-1]-c[0])/den if den else 0.
    def eff(a,n):
        z=a[-n-1:];den=np.abs(np.diff(z)).sum()
        return side*(z[-1]-z[0])/den if den else 0.
    def ratio(a,b):return a/b if b>0 else None
    h=five[:i+1]
    c=h[:,4];v=h[:,5]
    moves=np.abs(np.diff(c[-79:]))
    long=moves[:-6].mean()
    act=np.tanh(np.log(np.clip(moves[-6:].mean()/long,.01,100))) if long>0 else 0
    m15,m60,m240=(pressure(step) for step in (3,12,48))
    return dict(t15=m15[0],m15=m15[1],t60=m60[0],m60=m60[1],t240=m240[0],m240=m240[1],
        volume=ratio(v[-1],v[-21:-1].mean()),recent=ratio(v[-6:].mean(),v[-42:-6].mean()),
        brief=eff(c,6),slow=eff(c,36),activity=act)


def identity(d):
    return int(d['at']),d['id'],int(d['follow']),int(d['formal'])


def verify(job,dense,peer,desk,venue,shift,coin,bounds,hashes):
    def logs(key):
        ref=f'{key}/{venue}/{shift}-{coin}.csv.gz'
        f=desk/ref
        assert hashes[ref]==digest(f)
        return list(zipped(f))
    rows=logs('完整')
    full={identity(d):d for d in rows}
    chosen=[e for e in zipped(peer/f'{venue}-{shift}-同类.csv.gz') if e['币']==coin]
    five=frame(base(job,venue)/str(shift)/(coin+'_bars.csv'))
    assert len(full)==len(rows)==len(chosen)
    worst=score=0.;ranked=trained=active=0
    for e in chosen:
        t=int(e['时刻'])
        i=(t-int(five[0,0]))//W-1
        assert five[i,0]+W==t and float(e['收盘'])==five[i,4]
        d=full[t,e['编号'],int(e['跟随']),int(e['阶段']==FORM)]
        for col,a in [('version','版本'),('extreme','极值时'),('price','极值价'),('side','方向'),('quarter','季度')]:
            assert float(d[col])==float(e[a])
        assert d['peer']==TAGS[e['D3档']] and d['absolute']==TAGS[e['全量价档']],(t,d,e)
        assert d['through']==e['全量价训练止']
        if e['全量价方向']:
            trained+=1
            assert int(d['through'])+DAY+LAG<int(d['quarter'])<=t
            m=bounds[venue,str(shift),coin,stamp(int(d['quarter']))]
            assert int(d['samples'])==int(m['训练数']) and int(d['through'])==ms(m['最晚'])
            score=max(score,abs(float(d['score'])-float(e['全量价方向'])),abs(float(d['limit'])-float(m['方向界'])))
            assert score<=1.1e-9,(t,d,e,score)
            if d['last']:assert int(d['last'])+DAY+LAG<int(d['quarter'])
            if e['同类数']:
                ranked+=1
                for field,a in [('n','同类数'),('right','同类顺'),('selected','同档数'),('favorable','同档顺')]:
                    assert int(d[field])==int(e[a]),(t,field,d,e)
                assert abs(float(d['low'])-float(e['下界']))<1e-9 and abs(float(d['high'])-float(e['上界']))<1e-9
            else:assert int(d['n'])<60
        else:assert d['score']==d['limit']==''
        if i<300:
            assert d['t15']==d['volume']==d['brief']==''
        else:
            for k,v in raw_factors(five,i,int(d['side'])).items():
                if v is None:assert not d[k]
                elif k[0]=='t':assert int(d[k])==v<=t
                else:
                    err=abs(v-float(d[k]))/max(1.,abs(v))
                    assert err<2e-6,(t,k,d[k],v)
                    worst=max(worst,err)
            active+=1
    labels=dict(平台=venue,偏移=shift,币=coin)
    cuts=[]
    for key,(limit,phases) in CLOCKS.items():
        if key=='完整' or str(shift) not in phases:continue
        selected=logs(key)
        assert selected==[d for d in rows if int(d['at'])<=limit]
        cuts.append(dict(**labels,截止=limit,一致=len(selected)))
    return dict(**labels,事件=len(rows),价量=active,方向=trained,同类=ranked,最大方向误差=score,价量最大相对误差=worst),cuts


def run(job,dense,peer,desk,out):
    out.mkdir(exist_ok=False,parents=True)
    bounds={(r['平台'],r['偏移'],r['币'],r['季度']):r for r in read_csv(dense/'连续训练.csv') if r['模型']=='全量价'}
    hashes=json.loads((desk/'校验.json').read_bytes())['输出']
    results=[];cuts=[]
    for venue in VENUES:
        for coin in COINS:
            for shift in range(5):
                one,short=verify(job,dense,peer,desk,venue,shift,coin,bounds,hashes)
                results.append(one);cuts.extend(short)
                print(venue,coin,shift,'PASS',one['事件'],one['最大方向误差'],flush=True)
    table(out/'桌面同源.csv',results)
    table(out/'桌面截断.csv',cuts)
    total={k:sum(x[k] for x in results) for k in ('事件','价量','方向','同类')}
    dump(out/'桌面验收.json',dict(**total,物理截断=len(cuts),截断核对=sum(d['一致'] for d in cuts),
         最大方向误差=max(x['最大方向误差'] for x in results),最大价量误差=max(x['价量最大相对误差'] for x in results),
         程序=digest(Path(__file__)),分钟内核=digest(desk/'校验.json'),方向来源=digest(dense/'连续复核.json'),分档来源=digest(peer/'同类复核.json')))
    print('PASS',total,len(cuts))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('job','dense','peer','desk','out'):cli.add_argument(name,type=Path)
    run(**vars(cli.parse_args()))
