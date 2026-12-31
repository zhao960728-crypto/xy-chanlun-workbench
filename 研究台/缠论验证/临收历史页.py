"""生成原快验及补报的跨所历史对照页。数据按平台及五分钟切法独立压缩，临收案例附实际分钟。"""
from __future__ import annotations
import base64,hashlib,gzip,json
from 取价敏感 import (Path,M,END,RAW,COINS,VENUES,minute_files,load_ticks,original,read_csv,zipped,digest,INTERVALS,
                      np,CASES,MAINCASE,LATE,argparse)
from 量价底稿 import CODE
FIELDS="t c k mode lead status sign0 sign1 version follow leg extreme price used vol distance margin start end".split()


def chart(section,flow,venue,c,s,ticks):
    rows=list(zipped(section/'完整'/venue/f'{s}-{c}.csv.gz'))
    directions={r['key']:r for r in zipped(flow/'完整'/venue/f'{s}-{c}-flow.csv.gz')}
    ts=np.array([int(r['at']) for r in rows],dtype=np.int64)
    idx=(ts-int(ticks[0,0]))//M
    sign=np.array([int(r['side']) for r in rows])
    assert np.all((idx>=6)&(idx<=len(ticks)-35)) and np.array_equal(ts,ticks[idx,0])
    wins=np.zeros((len(ts),2),dtype=np.int64)
    for j,(a,b) in enumerate(CASES):
        z=(ticks[idx+b-1,4]-ticks[idx+a,1])*sign>0
        wins[:,j//28]|=z.astype(np.int64)<<(j%28)
    out=[];examples={};formal=set();links=[]
    for r,i,mask in zip(rows,idx,wins,strict=True):
        t=int(r['at'])//M
        f=int(r['formal'])
        d=directions.pop(r['key'],None)
        assert bool(d)==(r['quick']=='1' or r['trial']=='1')
        if d:assert d['at']==r['at']
        mode=int(r['quick'])+2*int(r['trial'])+4*int(r['last'])+8*f+16*int(r['extension'])+32*(int(d['include']) if d else 0)
        status=r['status']
        step=int(r['used'] or 0)
        lag=(int(r['end'])-int(r['at']))//M if r['end'] else 0
        assert 0<=lag<=240
        k=(4 if int(r['follow']) else int(r['kind']))*int(r['side'])
        ext=int(r['extreme'])//M;price=round(float(r['price'])*100)
        assert price/100==float(r['price']) and float(r['close'])==ticks[i-1,4]
        leg=int(r['id'].split('/')[3])//M
        assert leg<ext<t
        key=(r['id'],r['follow'],ext,price,t+lag)
        if f:formal.add(key)
        if status=='原极值确认':links.append(key)
        statuscode={'':0,'原极值确认':1,'撤销':2,'极值变更':3,'期末待定':0}[status]
        y=round(float(r['entry'])*100);u=round(float(r['finish'])*100)
        assert y/100==ticks[i,1] and u/100==ticks[i+29,4] and ((u-y)*k>0)==bool(mask[0]&(1<<MAINCASE))
        values=[t,COINS.index(c),k,mode,lag,statuscode,int(mask[0]),int(mask[1]),int(r['version']),int(r['follow']),
            leg,ext,price,step,*[round(float(r[n] or 0)*100000) for n in ('volumeRatio','distance','margin')],y,u]
        assert len(values)==len(FIELDS)
        out.append(values)
        if not step:continue
        assert int(r['mainAt'])+step*M==t*M and statuscode in (1,2,3)
        src=ticks[i-6:i+35,1:5]
        series=np.rint(src*100).astype(int)
        assert np.array_equal(series/100.,src)
        code=f'{COINS.index(c)}-{t}-{k}-{leg}-{r["follow"]}'
        assert code not in examples
        volume=ticks[i-6:i+35,5]
        base=ticks[i-step-100:i-step,5].reshape((20,5))[:,:step].sum()/20
        assert np.all(volume>=0) and base>0 and abs(volume[6-step:6].sum()/base-float(r['volumeRatio']))<1e-10
        examples[code]=dict(offset=y,bars=(series-y).tolist(),vol=volume.tolist(),base=base,
                            high=float(r['standardHigh']),low=float(r['standardLow']),atr=float(r['atr']))
        if d:
            assert d['shift'] and d['include']==str(int(float(d['score'] or 0)>0))
            assert not d['last'] or int(d['last'])+(1440+240)*M<int(d['quarter'])<=t*M
            examples[code]['flow']={k:(float(d[k]) if d[k] else None) for k in
                ('shift','quarter','samples','first','last','score','t15','t60','t240','m15','m60','m240','volume','recent','brief','slow','activity')}
    assert not directions
    assert all(k in formal for k in links) and len(formal)==sum(int(r['formal']) for r in rows)
    return out,examples


def pack(dest,section,folder,flow,study,raw=RAW):
    dest.mkdir(exist_ok=False,parents=True)
    meta={'fields':FIELDS,'frames':{},'periods':{k:[a//M,b//M] for k,(a,b) in INTERVALS.items()},'cases':CASES,'ci':{}}
    check=json.loads((section/'核验.json').read_bytes())['文件']
    flowcheck=json.loads((flow/'核验.json').read_bytes())['文件']
    perf=study/'aheadperf'
    assert digest(perf/'周区间.csv')==json.loads((perf/'核验.json').read_bytes())['文件']['周区间.csv']
    for key in ('combined','stats'):
        for e in read_csv(folder/key/'周区间.csv'):
            if e.get('方案') not in ('L逐分','L4') or e.get('对照')!='Q' or e.get('指标') not in ('顺向率差pp','顺向差pp'):continue
            mark='.'.join(e[x] for x in ('平台','偏移','分期','方案'))
            meta['ci'][mark]=[float(e[x]) for x in ('差额','下界','上界')]
    meta['lateCI']={}
    late=study/'clock-independent'
    assert digest(late/'迟五分区间.csv')==json.loads((late/'独立核验.json').read_bytes())['文件']['迟五分区间.csv']
    for path,book,metric in ((perf/'周区间.csv','ci','顺向率'),
            (study/'clock-independent/迟五分区间.csv','lateCI','迟五分等长率')):
        for e in read_csv(path):
            if e['指标']!=metric or e['对照']!='Q' or e['方案'] not in ('临价','L逐分'):continue
            if book=='ci' and e['方案']!='临价':continue
            mark='.'.join(e[x] for x in ('平台','偏移','分期','方案'))
            meta[book][mark]=[float(e[x]) for x in ('差额','下界','上界')]
    assert len(meta['ci'])==90 and len(meta['lateCI'])==60
    assert CASES[54]==(5,35)
    for v in VENUES:
        positions=[([], {}) for _ in range(5)]
        for c in COINS:
            paths,start=minute_files(v,c,raw)
            assert {x.name:digest(x) for x in paths}==original(v)['分钟'][c]
            tape=load_ticks(paths,start)
            for s,(rows,cases) in enumerate(positions):
                name=f'完整/{v}/{s}-{c}.csv.gz'
                dn=name.replace('.csv.gz','-flow.csv.gz')
                assert digest(section/name)==check[name]==flowcheck[name] and digest(flow/dn)==flowcheck[dn]
                dataset,examples=chart(section,flow,v,c,s,tape)
                assert not (cases.keys()&examples.keys())
                rows.extend(dataset);cases.update(examples)
            del tape
        for s,(rows,cases) in enumerate(positions):
            rows.sort(key=lambda r:(r[0],r[1]))
            payload=json.dumps([rows,cases],separators=(',',':')).encode()
            key=v+str(s)
            content=base64.b64encode(gzip.compress(payload,compresslevel=8,mtime=0)).decode()
            (dest/(key+'.txt')).write_text(content,encoding='ascii')
            meta['frames'][key]=dict(n=len(rows),cases=len(cases),sign=hashlib.sha256(payload).hexdigest())
            print(key,len(rows),len(cases),len(content),flush=True)
    assert sum(x['n'] for x in meta['frames'].values())==231239
    assert sum(x['cases'] for x in meta['frames'].values())==4632
    (dest/'目录.json').write_text(json.dumps(meta,separators=(',',':'),ensure_ascii=False),encoding='utf-8')
    print('CLOSE_PAGE_PACK_PASS',len(meta['ci']))


def export(assets,path):
    text=(CODE/'临收历史模板.html').read_text('utf8')
    parent=(CODE/'量价回放模板.html').read_text('utf8')
    css=parent.split('<style>',1)[1].split('</style>',1)[0]
    meta=(assets/'目录.json').read_text('utf8')
    chips=''
    for name,record in json.loads(meta)['frames'].items():
        body=(assets/(name+'.txt')).read_text('ascii')
        assert hashlib.sha256(gzip.decompress(base64.b64decode(body))).hexdigest()==record['sign']
        chips+=f'<script type="application/octet-stream" id="{name}">{body}</script>\n'
    code='\n'.join((CODE/f'临收历史{k}.js').read_text('utf8') for k in ('统计','交互'))
    doc=text.replace('/*COMMON*/',css).replace('/*INDEX*/',meta).replace('/*CODE*/',code).replace('<!--DATA-->',chips)
    with path.open('x',encoding='utf-8',newline='\n') as f:f.write(doc)
    print('CLOSE_PAGE_PASS',path.name,path.stat().st_size,digest(path))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--pack',type=Path);g.add_argument('--assets',type=Path)
    p.add_argument('--section',type=Path)
    p.add_argument('--folder',type=Path)
    p.add_argument('--flow',type=Path,help='临收桌面 --flow 的输出。默认同 --section')
    p.add_argument('--study',type=Path,default=Path('.'),help='含 aheadperf 与 clock-independent 的工作目录')
    p.add_argument('--raw',type=Path,default=RAW)
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    if args.pack:pack(args.pack,args.section,args.folder,args.flow or args.section,args.study,args.raw)
    else:export(args.assets,args.out)
