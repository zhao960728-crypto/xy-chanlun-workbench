"""在隔离的本机研究台进程里逐个检查盘面时钟。可用 --old 指定旧可执行文件作字段对照。"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime,timezone,timedelta
import hashlib,json,os,subprocess,urllib.request
from 分型底稿 import ROOT,digest,dump

APP=ROOT/'XY交易研究台.exe'
VER='board-2.13.2'
M,W,DAY=60000,300000,86400000
ZONE=timezone(timedelta(hours=8))
def local(t):return datetime.fromtimestamp(t/1000,ZONE).strftime('%Y-%m-%d %H:%M')

@contextmanager
def host(exe,ws):
    ws.mkdir(parents=True,exist_ok=False)
    old=dict(osc='rsi',compare='macd',ema=True,ema20=True,ema50=True,ema200=False,boll=True,
             channel=False,chan=True,pens=True,segments=True,zones=False,points=True,preview=True,volumeMean=False)
    profile=ws/'board-display-v1.json'
    profile.write_text(json.dumps(old),encoding='utf8')
    before=profile.read_bytes()
    with subprocess.Popen([str(exe.resolve()),'--workspace',str(ws.resolve()),'--serve'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW,cwd=ROOT) as p:
        try:
            link=p.stdout.readline().decode().strip()
            if not link.startswith('http://127.0.0.1:'):raise RuntimeError('研究台本机测试进程启动失败')
            url,ticket=link.split('#')
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def get(route):
                req=urllib.request.Request(url+'api/'+route,headers={'X-XY-Session':ticket})
                with opener.open(req,timeout=120) as r:return json.loads(r.read())
            assert get('info')['board']=={**old,'selected':False,'quick':False,'priceWatch':False}
            assert before==profile.read_bytes()
            yield link,get
        finally:
            if p.poll() is None:
                p.stdin.write(b'\n')
                p.stdin.flush()
                try:p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    p.terminate()
                    raise
            assert p.returncode==0

def request(coin,tf=5,at=0,limit=240):
    return f'chart?market={coin}-USDT-SWAP&tf={tf}&limit={limit}&at={at}'

def validate(x,store):
    last=x['closed']
    if x['tf']!=5:
        assert x.get('priceFlow')==None
        return 0
    log=x['priceLog'];fl=x['priceFlow']
    assert fl['version']=='chan-flow-1.0'
    for col in ('notices','outcomes','paths'):
        assert all(t['at']<=last for t in log[col])
    keys={v['key']:v for v in log['notices'] if v['quick'] or v['formal']}
    assert list(keys)==[a['key'] for a in fl['items']]
    paths={v['key']:v for v in log['paths']}
    for a in fl['items']:
        r=keys[a['key']]
        t=a['at']
        assert t==r['at']<=last and r['seen']<=t and r['extreme']+W<=t
        if r['quick']:assert r['extension'] in (True,False) and not r['formal']
        assert (a['key'] in paths)==(last>=t+6*W)
        if a['key'] in paths:assert paths[a['key']]['at']==t+6*W
        k=x['quote']['id'],a['key']
        assert store.setdefault(k,(r,a))==(r,a)
        d=datetime.fromtimestamp(t/1000,timezone.utc)
        q=datetime(d.year,(d.month-1)//3*3+1,1,tzinfo=timezone.utc)
        assert a['quarter']==int(q.timestamp()*1000) and a['since']==int(q.replace(year=q.year-2).timestamp()*1000)
        if a['measures']:
            m=a['measures']
            for n in (15,60,240):
                assert m['closed'+str(n)]==t//(n*M)*(n*M) and -1.00000001<=m['move'+str(n)]<=1.00000001
        if a['score']==None:
            assert a['prior']==a['through']==a['limit']==None and a['marketBand']==a['peerBand']=='未分档'
            continue
        h=a['prior']
        assert a['through']+DAY+48*W<a['quarter']<=t and a['through']>=a['since']
        assert h['last']==None or h['last']+DAY+48*W<a['quarter'] and h['last']>=a['since']
        def band(l,u):
            return '上档' if a['score']>u else '下档' if a['score']<l else '中档'
        assert a['marketBand']==band(-a['limit'],a['limit']) and 0<=h['positive']<=h['count']
        assert a['peerBand']==('未分档' if h['count']<60 else band(h['low'],h['high']))
        if h['count']>=60:assert 0<=h['inBandPositive']<=h['inBand']<=h['count']
    return len(keys)

def suite(exe,ws,old=False):
    result={}
    memo={}
    with host(exe,ws) as (_,get):
        info=get('info')
        for coin in ('BTC','ETH'):
            for tf in info['periods']:
                times=[0,1788220800000]
                if tf==5:
                    times+=[1767225600000,1759276800000,1790812800000]
                    # 已知一次快验在三根后撤销。另一个是正常命中。检查前一根、当根及满期边界。
                    for t in (1798038300000,1798208700000):
                        times+=[t+k*W for k in (-1,0,1,2,3,5,6,47,48)]
                if tf==1:times+=[1798038300000+k*M for k in (-1,1,3,5,32)]
                for t in times:
                    req=request(coin,tf,t)
                    x=get(req)
                    n=0 if old else validate(x,memo)
                    assert x.pop('indicatorVersion')==('board-2.12.5' if old else VER)
                    if tf==5 and t in (1798038300000,1798038300000+W*3) and coin=='BTC':
                        log=x['priceLog']
                        notice=next(r for r in log['notices'] if r['at']==1798038300000 and r['quick'])
                        outcomes=[r for r in log['outcomes'] if r['key']==notice['key']]
                        assert (outcomes==[])==(t==1798038300000)
                        if outcomes:assert outcomes[0]['status']=='撤销'
                    x.pop('priceFlow',None)
                    x.pop('closeTrial',None)
                    h=hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
                    result[req]=(h,n)
            print('OLD' if old else VER,coin,'charts',len(result),'unique',len(memo),flush=True)
    return result,len(memo)

def run(out,exe=APP,old=None):
    out.mkdir(exist_ok=False,parents=True)
    prev=suite(old,out/'old',True)[0] if old else None
    current,n=suite(exe,out/'current')
    if prev:
        assert current.keys()==prev.keys()
        diff=[k for k in current if current[k][0]!=prev[k][0]]
        assert not diff,diff
    stats=dict(版本=VER,文件=digest(exe),旧版=digest(old) if old else None,
        盘面对照=len(current),各时刻量价条数=sum(v[1] for v in current.values()),去重量价=n)
    dump(out/'服务验收.json',dict(**stats,对照=current))
    print('PASS',stats)

if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    cli.add_argument('--exe',type=Path,default=APP)
    cli.add_argument('--old',type=Path)
    run(**vars(cli.parse_args()))
