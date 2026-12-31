"""H11 事后波动检查。保留实际周内各平台和币的相关性，比较固定末窗与搜索极值。"""
from __future__ import annotations
from 取价敏感 import (Path,np,argparse,INTERVALS,END,DAY,LAG,FORM,CUES,TURN,EXT,VENUES,COINS,
                   MAINCASE,digest,zipped,write_gzip,table,dump,stamp,week)
import json

BEGIN=INTERVALS['长期'][0]
SPAN=END-INTERVALS['近期'][0]
REPS=5000
SEED=274111
CONTRAST='分型减延伸'
TIMES=np.arange(END,BEGIN+SPAN-1,-7*DAY)[::-1]
assert SPAN==116*DAY and TIMES[-1]==END and TIMES[0]>=BEGIN+SPAN


def points(job,v,s):
    root=job/'window9'
    known=json.loads((root/'核验.json').read_bytes())['文件']
    rows=[]
    for c in COINS:
        path=root/f'{v}-{s}-{c}-逐次.csv.gz'
        assert digest(path)==known[path.name]
        for r in zipped(path):
            if not r['顺向组合']:continue
            r['时刻']=int(r['时刻']);r['值']=int(r['顺向组合'][MAINCASE])
            assert (float(r['方向bp'])>0)==bool(r['值'])
            r['段']=r['分支'] if r['阶段']==CUES else FORM
            assert r['段'] in (TURN,EXT,FORM)
            rows.append(r)
    return sorted(rows,key=lambda r:(r['时刻'],r['币'],int(r['记录'])))


def central(events,which,v,s):
    # 对各自然周分别累计去均值残差，区间用精确毫秒计入。日数固定，末尾四小时单独留空。
    seq=[r for r in events if r['段']==which and BEGIN<=r['时刻']<=END-LAG]
    t=np.array([x['时刻'] for x in seq],dtype=np.int64)
    y=np.array([x['值'] for x in seq],float)
    dates=week(np.array([BEGIN,END]))
    g=week(t)-dates[0]
    counts=np.zeros((len(TIMES),dates[1]-dates[0]+1))
    total=np.bincount(g,weights=y-y.mean(),minlength=counts.shape[1])
    assert abs(total.sum())<1e-8
    n=np.searchsorted(t,TIMES-LAG,side='right')-np.searchsorted(t,TIMES-SPAN)
    assert np.all(n>0) and np.all(n<len(t))
    rows=[]
    for j,b in enumerate(TIMES):
        sl=(t>=b-SPAN)&(t<=b-LAG)
        assert sl.sum()==n[j]
        yes=int(y[sl].sum())
        inside=np.bincount(g[sl],weights=y[sl]-y.mean(),minlength=counts.shape[1])
        counts[j]=inside/n[j]-(total-inside)/(len(y)-n[j])
        rate=y[sl].mean();other=y[~sl].mean()
        assert abs(counts[j].sum()-(rate-other))<1e-10
        rows.append(dict(平台=v,偏移=s,分支=which,段初=stamp(b-SPAN)[:10],段末不含=stamp(b)[:10],
                         窗内=int(n[j]),窗内顺=yes,窗内率=round(float(rate*100),6),
                         窗外=int(len(y)-n[j]),窗外顺=int(y.sum())-yes,窗外率=round(float(other*100),6),
                         窗内减窗外=round(float((rate-other)*100),6)))
    return counts,rows


def combine(z,period):
    size=(z.shape[1]+period-1)//period
    stack=np.zeros((len(z),size))
    for j in range(z.shape[1]):stack[:,j//period]+=z[:,j]
    return stack


def prop(x,obs):
    return round(float((1+(x>=obs-1e-12).sum())/(1+len(x))),6)


def evaluate(blocks,k):
    prepared={label:combine(z,k) for label,z in blocks.items()}
    shape=next(iter(prepared.values())).shape
    assert all(z.shape==shape for z in prepared.values())
    rng=np.random.default_rng(SEED+k)
    signs=rng.integers(0,2,size=(shape[1],REPS),dtype=np.int8).astype(float)*2-1
    top={};local={};scan={};final={};stat={}
    for label,z in prepared.items():
        # 乘号之后每组再中心化的常数同时从窗内外减去，在差分中正好抵消。
        scale=np.sqrt(np.square(z).sum(1))
        assert np.all(scale>0)
        raw=z.sum(1)/scale
        boots=(z/scale[:,None])@signs
        local[label]=boots[-1].copy()
        top[label]=boots.max(0)
        stat[label]=raw
        final[label]=dict(差额pp=round(float(100*z[-1].sum()),6),周标准误pp=round(float(100*scale[-1]),6),
                          末窗统计量=round(float(raw[-1]),6),本序列峰值=round(float(raw.max()),6),
                          峰值止日不含=stamp(TIMES[raw.argmax()])[:10],末窗从高向低名次=1+int((raw>raw[-1]).sum()))
    for branch in (TURN,EXT,FORM,CONTRAST):
        scan[branch]=np.maximum.reduce([a for (v,s,w),a in top.items() if w==branch])
    all_series=np.maximum.reduce([scan[j] for j in (TURN,EXT,FORM)])
    across=np.maximum(all_series,scan[CONTRAST])
    report=[]
    for label,row in final.items():
        v,s,which=label;obs=stat[label][-1]
        group=scan[which]
        family=across if which==CONTRAST else all_series
        assert np.all(family>=group) and np.all(group>=top[label]) and np.all(top[label]>=local[label])
        report.append(dict(平台=v,偏移=s,类别=which,每块周=k,窗口数=len(TIMES),扰动次数=REPS,**row,
               固定尾率=prop(local[label],obs),各止日尾率=prop(top[label],obs),
               跨所起点止日尾率=prop(group,obs),各阶段跨所起点止日尾率=prop(family,obs),含差分全选尾率=prop(across,obs)))
    return report


def run(job,out):
    out.mkdir(parents=True,exist_ok=False)
    blocks={};records=[]
    for v in VENUES:
        for s in range(5):
            events=points(job,v,s)
            for which in (TURN,EXT,FORM):
                z,rows=central(events,which,v,s)
                blocks[v,s,which]=z
                records.extend(rows)
            blocks[v,s,CONTRAST]=blocks[v,s,TURN]-blocks[v,s,EXT]
    assert [r['窗内顺'] for r in records if r['偏移']==0 and r['分支']==TURN and r['段末不含']==stamp(END)[:10]]==[70,87]
    tests=evaluate(blocks,1)+evaluate(blocks,4)
    write_gzip(out/'滚动116天.csv.gz',records)
    table(out/'尾部比较.csv',tests)
    table(out/'原起点.csv',[r for r in tests if r['偏移']==0])
    # 滚动步长为七天，另按真正相邻的两个 116 天复算。
    exact=[]
    for v in VENUES:
        for s in range(5):
            seq=points(job,v,s)
            for which in (TURN,EXT,FORM):
                row=dict(平台=v,偏移=s,类别=which)
                for tag,b in [('前窗',END-SPAN),('末窗',END)]:
                    y=[r['值'] for r in seq if b-SPAN<=r['时刻']<=b-LAG and r['段']==which]
                    row.update({tag+'数':len(y),tag+'顺':sum(y),tag+'率':round(100*sum(y)/len(y),6)})
                exact.append(row)
    table(out/'相邻两窗.csv',exact)
    dump(out/'核验.json',dict(版本='H11扫描',种子=SEED,扰动=REPS,窗口数=len(TIMES),区间数=len(records),
        代码=digest(Path(__file__)),文件={p.name:digest(p) for p in sorted(out.iterdir())}))
    print('H11_SCAN_PASS',len(records),len(tests),len(TIMES))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',type=Path)
    args=p.parse_args()
    run(args.job,args.out or args.job/'scan11')
