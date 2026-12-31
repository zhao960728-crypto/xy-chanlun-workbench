"""把逐根量价记录、方案计分与窗口敏感性合成单文件，所有汇总均从本机实算结果读取。"""
from __future__ import annotations
import argparse,re,gzip,base64,json,hashlib
from pathlib import Path
import numpy as np
from 量价回放页 import CODE,HEAD,M,COINS,INTERVALS,digest
from 量价核算 import read_csv,zipped,TYPES,POINTS,MAIN,BOTH
from 近期窗口 import TIMES,SPAN
from 抢先估计 import STUDY

GROUPS=(BOTH,*COINS,*TYPES,*POINTS)
PLANS=('Q','L逐分','R10','R10L','EP1L','SB1','A12','临价','双风险','早价')
CELLS='满期 顺向 命中 正式点 提前覆盖 总提前分 共同正式 早10分且顺 丢失原覆盖 E抢先 L抢先'.split()
FIELDS='t coin kind branch regime band votes volGroup trendGroup win late outcome positive'.split()
RATES=('顺向率','确认率','覆盖率','全体平均早分钟','早10分且顺率')


def data_from_page(page):
    text=page.read_text(encoding='utf8')
    index=json.loads(re.search(r'^const INDEX=(\{.*\})$',text,re.M).group(1))
    assert index['keys']==HEAD
    assert index['intervals']=={k:[t//M for t in pair] for k,pair in INTERVALS.items()}
    streams={}
    n=0
    for slot,details in index['slots'].items():
        encoded=text.split(f'id="{slot}-meta">',1)[1].split('</script>',1)[0]
        a=gzip.decompress(base64.b64decode(encoded))
        assert hashlib.sha256(a).hexdigest()==details['meta']
        count=details['count']
        raw=np.frombuffer(a,dtype=np.uint8).reshape(len(HEAD),4,count).transpose(0,2,1).copy().view('<i4')[:,:,0]
        r=dict(zip(HEAD,raw,strict=True))
        assert np.all(np.diff(r['t'])>=0)
        r['win']=((r['finish'].astype(np.int64)-r['entry'])*r['kind']>0).astype(np.int32)
        r['positive']=(r['score']>0).astype(np.int32)
        assert (r['stop']>=6).all()
        streams[slot]=np.column_stack([r[x] for x in FIELDS]).tolist()
        n+=count
    assert n==226607
    return streams,index['intervals']


def key(x):
    return '/'.join([x['平台']+x['偏移'],x['分期'],x['分组'],x['方案']])


def load_plans(job,study):
    stats={};errors={};cnt=0
    for label,folder,files,ci in (
        ('本轮',job/'aheadperf',['时距.csv'],'周区间.csv'),
        ('错开',study/'pilot-phase/回放/核算',['总体.csv','分组.csv.gz'],'同周区间.csv'),
        ('额度',study/'safety-margin/回放/统计',['全体.csv','分组.csv.gz'],'周区间.csv')):
        for fn in files:
            for x in (zipped if fn.endswith('.gz') else read_csv)(folder/fn):
                if x['分期'] not in MAIN or x['分组'] not in GROUPS or x['方案'] not in PLANS:continue
                k=key(x)
                values=[int(x[z]) for z in CELLS]
                if k in stats:
                    assert stats[k]==values,(label,k,stats[k],values)
                    cnt+=1
                else:stats[k]=values
        for x in read_csv(folder/ci):
            if x['方案'] not in PLANS or x['对照']!='Q' or x['分期'] not in MAIN:continue
            if label=='额度' and x['方案']!='SB1':continue
            metric=x['指标'].replace('早十且顺率','早10分且顺率')
            if metric not in RATES:continue
            k=key(x|{'分组':BOTH})+'/'+metric
            assert k not in errors
            errors[k]=[float(x[z]) for z in ('差额','下界','上界')]
    assert len(stats)==10*3*len(PLANS)*len(GROUPS),(len(stats),PLANS,GROUPS)
    assert len(errors)==10*3*(len(PLANS)-1)*5,len(errors)
    assert cnt==2*4*10*3*len(GROUPS)
    print('核验同分母',cnt,'组',len(stats),'配对区间',len(errors))
    return stats,errors


def pack(job,study,page,path):
    streams,periods=data_from_page(page)
    impact,errors=load_plans(job,study)
    diag={'/'.join([x['平台']+x['偏移'],x['每块周']]):[float(x[k]) for k in
          ('末窗统计量','末窗从高向低名次','固定尾率','各止日尾率','跨所起点止日尾率','各阶段跨所起点止日尾率')]
          for x in read_csv(job/'scan11/尾部比较.csv') if x['类别']=='分型快验'}
    assert len(diag)==20
    manifest=dict(fields=FIELDS,cells=CELLS,groups=GROUPS,plans=PLANS,metrics=RATES,summary=impact,errors=errors,diagnosis=diag,
                  timepoints=(TIMES//M).tolist(),span=SPAN//M,periods=periods,streams=streams,source=digest(page))
    blob=json.dumps(manifest,separators=(',',':'),ensure_ascii=False).encode()
    with path.open('xb') as f:f.write(gzip.compress(blob,compresslevel=9,mtime=0))
    print('HISTORY_PACK_PASS',path.stat().st_size,digest(path))


def render(assets,page):
    html=(CODE/'稳定性模板.html').read_text('utf8')
    css=(CODE/'量价回放模板.html').read_text('utf8').split('<style>',1)[1].split('</style>',1)[0]
    m=assets.read_bytes()
    html=html.replace('/*COMMON*/',css).replace('/*PAYLOAD*/',base64.b64encode(m).decode('ascii')).replace('/*SHA*/',hashlib.sha256(gzip.decompress(m)).hexdigest())
    code='\n'.join((CODE/f'稳定性{x}.js').read_text('utf8') for x in ('统计','交互'))
    with page.open('x',encoding='utf8',newline='\n') as f:f.write(html.replace('/*CODE*/',code))
    print('STABLE_PAGE_PASS',page.name,page.stat().st_size,digest(page))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('pack');a.add_argument('job',type=Path);a.add_argument('page',type=Path);a.add_argument('pack',type=Path)
    a.add_argument('--studies',type=Path,default=STUDY)
    a=sub.add_parser('render');a.add_argument('pack',type=Path);a.add_argument('page',type=Path)
    opt=p.parse_args()
    if opt.command=='pack':pack(opt.job,opt.studies,opt.page,opt.pack)
    else:render(opt.pack,opt.page)
