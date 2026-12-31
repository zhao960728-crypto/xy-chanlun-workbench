"""从逐根核对后的信号与行情生成单文件回放。不联网，无远程资源。"""
from __future__ import annotations
from pathlib import Path
import argparse,base64,gzip,json,hashlib
import numpy as np
from 量价路径 import ledger,VENUES,COINS,TYPES,HIT,Q,FORM,TAGS,EXT,TURN
from 量价核算 import INTERVALS,read_csv,table,ratio
from 量价底稿 import CODE,M,W,END,digest,dump

NA=-2147483648
HEAD='t coin no kind branch regime band market vol recent eff slow m15 m60 m240 votes volGroup trendGroup score limit lo hi n win size good age price version follow leg outcome changed through last samples close entry finish late same origin stop pre'.split()
ROUTE={EXT:0,TURN:1,'正式确认':2}
BANDS={'上档':0,'中档':1,'下档':2,'未分档':3}
PHASE={'上行':1,'下行':-1,'震荡':0,'未预热':2}
TYPE={'一类':1,'二类':2,'三类':3,'类二':4}
PRE=12
AFTER=12


def num(s,k=1):
    return NA if s=='' else int(round(float(s)*k))


def phase(job,venue,shift):
    meta=[];sections=[];anchor=0
    for coin_i,coin in enumerate(COINS):
        bars,items=ledger(job,venue,shift,coin)
        # 对只露出首尾窗口的柱及重叠的窗口去重，始终复用同一开高低收。
        which=np.array([i for i,*_ in items])
        keep=np.zeros(len(bars),dtype=bool)
        offsets=np.arange(1-PRE,AFTER+1)
        keep[(which[:,None]+offsets).clip(0,len(bars)-1)]=True
        mapping=keep.cumsum()-1
        ids=np.where(keep)[0]
        points=bars[ids,1:6]
        cents=np.rint(points*100).astype(np.int64)
        assert np.max(abs(points[:,:4]*100-cents[:,:4]))<1e-6 and np.max(cents)<2**31
        # 将 OHLC 变成相对前收与当开价差，成交量只为图形取两位。分组始终用原精度。
        compact=cents.copy()
        compact[:,1:4]-=cents[:,:1]
        compact[1:,0]-=cents[:-1,3]
        sections.append(compact)
        for i,r,d,b in items:
            t=int(d['at'])//M
            side=int(d['side'])
            ext=int(d['extreme'])//M
            kind=TYPE[r['点类']]
            leg=int(d['id'].split('/')[-2])//M
            suffix=('2S' if kind==4 else str(kind))+('B' if side==1 else 'S')
            assert d['id']==f'{coin}-USDT-SWAP/5m/L0/{leg*M}/{suffix}'
            act=0
            if b['处置时'] and b['方案']==Q:
                assert b['处置'] in ('撤销','极值变更',HIT)
                act=(int(b['处置时'])//M-t)*(1 if b['处置']==HIT else -1)
                assert 0<abs(act)<=240
            vote=sum(float(d['m'+k])>0 for k in ['15','60','240']) if d['m15'] else 3
            vol=3 if not d['volume'] else 0 if float(d['volume'])>=1.5 else 2 if float(d['volume'])<.75 else 1
            trend=3 if not d['brief'] else 0 if float(d['brief'])>=.35 else 2 if float(d['brief'])<=-.35 else 1
            row=[t,coin_i,int(r['记录']),side*kind,ROUTE[r['分支']],PHASE[r['行情']],BANDS[d['peer']],BANDS[d['absolute']],
                *(num(d[f],100000) for f in ('volume','recent','brief','slow','m15','m60','m240')),
                vote if d['m15'] else 4,vol,trend,*(num(d[f],100000000) for f in ('score','limit','low','high')),
                *(num(d[f]) for f in ('n','right','selected','favorable')),t-ext,num(d['price'],100),
                int(d['version']),int(d['follow']),leg,act,int(b['处置']=='极值变更'),
                *(int(d[f])//M if d[f] else NA for f in ('through','last')),int(d['samples']),num(r['收盘'],100),
                num(b['次开'],100),num(b['终点'],100),num(b['迟两分等长']),num(b['迟两分同止']),
                int(mapping[i])+anchor,min(AFTER,len(bars)-1-i),min(PRE-1,i)]
            assert len(row)==len(HEAD) and ext<t and 0<=t<2**31
            meta.append(row)
        # 第二币的首开也衔接上一段的尾收。避免为每个窗口反编译历史。
        if anchor:compact[0,0]-=last
        last=cents[-1,3]
        anchor+=len(ids)
        del bars,items,points,cents
    prices=np.concatenate(sections)
    meta.sort(key=lambda r:(r[0],r[1],r[2]))
    a=np.array(meta,dtype=np.int64)
    assert a.min()>=NA and a.max()<2**31
    decoded=prices.copy()
    decoded[:,3]=np.cumsum(prices[:,0]+prices[:,3])
    decoded[:,0]=decoded[:,3]-prices[:,3]
    decoded[:,1:3]+=decoded[:,:1]
    def field(k):return a[:,HEAD.index(k)]
    i=field('origin')
    assert (decoded[i,3]==field('close')).all()
    k=field('stop')>=6
    assert (decoded[i[k]+1,0]==field('entry')[k]).all() and (decoded[i[k]+6,3]==field('finish')[k]).all()
    assert (decoded[:,1]>=np.maximum(decoded[:,0],decoded[:,3])).all()
    assert (decoded[:,2]<=np.minimum(decoded[:,0],decoded[:,3])).all()
    return a,prices


def encode(a):
    # 按列存储，分离高低字节后压缩。JS 先逆置换再转为 int32。
    raw=a.astype('<i4').T.copy().view('uint8').reshape(a.shape[1],len(a),4).transpose(0,2,1).copy().tobytes()
    blob=gzip.compress(raw,compresslevel=5,mtime=0)
    assert gzip.decompress(blob)==raw
    return base64.b64encode(blob).decode('ascii'),hashlib.sha256(raw).hexdigest()


def run(job,out,pack=False,assets=None):
    if assets:
        manifest=json.loads((assets/'索引.json').read_bytes())
        assert manifest['keys']==HEAD
    else:
        manifest=dict(keys=HEAD,intervals={k:[t//M for t in pair] for k,pair in INTERVALS.items()},
            slots={},end=END//M,start=INTERVALS['长期'][0]//M,version='chan-flow-1.0')
    if pack:
        if assets:raise ValueError('不可同时指定 --pack 和 --assets')
        out.mkdir(parents=True,exist_ok=False)
    else:
        if out.exists():raise FileExistsError(out)
        out.parent.mkdir(parents=True,exist_ok=True)
        template=(CODE/'量价回放模板.html').read_text(encoding='utf-8')
        template=template.replace('/*SCRIPT*/',(CODE/'量价回放统计.js').read_text('utf-8')+'\n'+(CODE/'量价回放交互.js').read_text('utf-8'))
        assert template.count('<!--TABLES-->')==1 and template.count('/*INDEX*/')==1
        before,after=template.split('<!--TABLES-->')
        stream=out.open('x',encoding='utf-8',newline='\n')
        stream.write(before)
    total=0
    for venue in VENUES:
        for s in range(5):
            k=venue+str(s)
            if not assets:
                a,b=phase(job,venue,s)
                manifest['slots'][k]=dict(count=len(a),candles=len(b))
            total+=manifest['slots'][k]['count']
            for label in ('meta','bars'):
                name=k+'-'+label
                if assets:
                    code=(assets/(name+'.txt')).read_text('ascii')
                    assert hashlib.sha256(code.encode('ascii')).hexdigest()==manifest['slots'][k][label+'Encoded']
                else:
                    code,sig=encode(a if label=='meta' else b)
                    manifest['slots'][k][label]=sig
                    manifest['slots'][k][label+'Encoded']=hashlib.sha256(code.encode('ascii')).hexdigest()
                if pack:(out/(name+'.txt')).write_text(code,encoding='ascii')
                else:stream.write('<script type="application/octet-stream" id="'+name+'">'+code+'</script>\n')
            print(k,manifest['slots'][k]['count'],manifest['slots'][k]['candles'],flush=True)
    assert total==226607
    if pack:dump(out/'索引.json',manifest)
    else:
        stream.write(after.replace('/*INDEX*/',json.dumps(manifest,ensure_ascii=False,separators=(',',':'))))
        stream.close()
    print('PAGE_PACK_PASS' if pack else 'PAGE_PASS',total,out.name,0 if pack else out.stat().st_size,flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('job',type=Path)
    cli.add_argument('--out',type=Path)
    cli.add_argument('--pack',action='store_true')
    cli.add_argument('--assets',type=Path)
    args=cli.parse_args()
    run(args.job,args.out or args.job/('page-assets' if args.pack else '打开量价回放.html'),args.pack,args.assets)
