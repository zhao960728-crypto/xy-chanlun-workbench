"""隔离本机服务核验量价同向补报。逐分钟截止、过期响应、重试、历史可用性与 CSV 明细。"""
from __future__ import annotations
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from urllib.error import HTTPError
import argparse,csv,io,math
from playwright.sync_api import sync_playwright
from 量价服务核验 import APP,VER,host,request,dump,digest,local,M,W,DAY
from 临收页面验收 import access,expected

VERSION='chan-close-flow-1.0'
def route(coin,tf,t):return f'close-flow?market={coin}-USDT-SWAP&tf={tf}&at={t}'
def join(x,reply,stats,known=None):
    data=access(x);t=x['closed'];y=reply['trial']
    assert reply['version']==VERSION and reply['at']==t and reply['tf']==x['tf']
    assert reply['market']==x['quote']['id'] and reply['begin']<t
    assert data['first']==y['first'] and data['version']==y['version']
    assert [r for r in data['notices'] if t-90*DAY<r['at']<=t]==y['notices']
    keys={r['key'] for r in y['notices']}
    for k in ('outcomes','paths'):
        assert [r for r in data[k] if r['key'] in keys and r['at']<=t]==y[k]
    items={r['key']:r for r in reply['items']}
    assert len(items)==len(reply['items'])
    tagged=[]
    for r in y['notices']:
        at=r['at']
        assert at<=t
        item=items.pop(r['key'],None)
        assert bool(item)==(r['trial'] or r['quick'])
        if not item:
            tagged.append(dict(**r,flow=False,decision=None))
            continue
        d=item['reading'];use=item['include']
        assert (d is None)==r['quick']
        if known is not None:
            lookup=known[(at,r['id'],r['follow'])]
            assert int(lookup['version'])==r['version'] and int(lookup['selected'])==use
            if d:
                assert d['samples']==int(lookup['samples'])
                assert d['score']==(float(lookup['score']) if lookup['score'] else None)
        if d is not None:
            n=d['samples'];z=datetime.fromtimestamp(at/1000,timezone.utc)
            q=z.replace(month=(z.month-1)//3*3+1,day=1,hour=0,minute=0,second=0)
            assert int(q.timestamp()*1000)==d['quarter']
            assert d['shift']==at//M%5 and r['trial'] and r['measures']
            assert (d['score'] is None)==(n<17280)
            assert use==(d['score'] is not None and d['score']>0)
            if n:
                assert reply['begin']<=d['first']<=d['last']<d['quarter']-DAY-240*M
                assert (n-1)*W==d['last']-d['first']
            else:assert d['first']==d['last']==None
            if m:=d['measures']:
                for h in (15,60,240):
                    assert m[f'closed{h}']==(at//M//h*h+d['shift'])*M<=at
                    assert -1.0000001<=m[f'move{h}']<=1.0000001
            stats['判定比对']+=1
        elif r['trial']:assert use
        tagged.append(dict(**r,flow=use,decision=d))
    assert not items
    stats['时钟快照']+=1
    return dict(x,closeTrial=dict(y,notices=tagged),flow=reply)

def sourcecheck(coin,get,stats,out,ref):
    # 向前按 90 天窗口扫完本地历史，检查左闭合度、同号去重和本地离线对照。
    x=get(request(coin,5));end=x['closed']
    known=None
    if ref:
        with (ref/(coin+'-local.csv')).open(encoding='utf-8-sig') as f:
            known={(int(r['at']),r['id'],int(r['follow'])):r for r in csv.DictReader(f)}
    data={};seen={};at=end
    while True:
        z=get(request(coin,5,at,40));a=get(route(coin,5,at))
        y=join(z,a,stats,known)
        assert dict(a,tf=1)==get(route(coin,1,at))
        stats['周期相符']+=1
        for r in y['closeTrial']['notices']:
            if not (r['quick'] or r['trial']):continue
            assert r['key'] not in data
            data[r['key']]=r
        at-=90*DAY
        if at<a['begin']+W:break
    extras=[]
    for k,r in sorted(data.items()):
        key=r['id'],r['follow']
        if r['decision']:
            extras.append(r)
            if (r['decision']['score'] or 0)<=0:continue
        assert r['flow']==(key not in seen)
        seen.setdefault(key,r['at'])
    for r in data.values():
        if r['quick']:assert seen[r['id'],r['follow']]<=r['at']
    for r in extras:
        t=r['at']
        for a in (t-M,t):
            y=get(route(coin,1,a))
            assert all(v['at']<=a for g in ('notices','paths','outcomes') for v in y['trial'][g])
            hit=[b for b in y['items'] if b['key']==r['key']]
            if a<t:assert not hit
            else:
                assert len(hit)==1 and hit[0]['reading']==r['decision'] and hit[0]['include']==r['flow']
                assert not any(b['key']==r['key'] for g in ('outcomes','paths') for b in y['trial'][g])
            stats['前一分钟及当刻']+=1
    for tf,t in [(15,end),(5,end-M),(1,end+DAY),(1,end-1),(1,-M)]:
        try:get(route(coin,tf,t))
        except HTTPError as e:assert e.code==400
        else:raise AssertionError('未拒绝无效时刻或周期')
        stats['拒绝无效请求']+=1
    stats['本地首次L']+=len(extras)
    stats['本地正向']+=sum(r['flow'] for r in extras)
    stats['本地不足']+=sum(r['decision']['score']==None for r in extras)
    stats['本地可见冷启']+=sum(r['ready'] and r['decision']['score']==None for r in extras)
    return end,extras

def test(a,get,stats,out,ref):
    l=a.locator
    def click(s):l(s).first.click()
    def wait(t=None):
        a.wait_for_selector('#loadline[hidden]',state='attached')
        a.wait_for_selector('#closeTrial')
        if t is not None:a.wait_for_function('x=>document.getElementById("asof").innerText===x',arg=local(t))
        assert not l('#problem').is_visible()
    def jump(t):
        click('#clockpick')
        a.fill('#dateinput',local(t).replace(' ','T'))
        click('#dateform button.primary');wait(t)
    def choose(k,v):
        id='#close'+k
        if l(id).input_value()!=str(v):l(id).select_option(str(v))
        if k=='Plan' and v=='flow':a.wait_for_selector('[data-flow-count]')
        assert l(id).input_value()==str(v)
    def collect(c,tf,t):
        tag=join(get(request(c,tf,t)),get(route(c,tf,t)),stats)
        click('#closeTrial')
        assert l('#closePlan').input_value()=='trial'
        choose('Plan','flow')
        return tag
    def verify(x,days=90,kind=0,side=0,scopes=()):
        for k,v in [('Range',days),('Kind',kind),('Side',side)]:choose(k,v)
        groups,path,res,lead,metrics=expected(x,'flow',days,kind,side)
        groups['decisions']=expected(x,'trial',days,kind,side)[0]['extra']
        assert int(l('[data-flow-count]').get_attribute('data-flow-count'))==len(groups['decisions'])
        for g in ('quick','trial'):
            text=l('[data-close-row="'+g+'"]').inner_text()
            for win,n in metrics[g]:assert f'{win} / {n}' in text,(text,win,n)
        for win,n in metrics['extra'][:2]:assert f'{win} / {n}' in l('.ct-extra').inner_text()
        stats['核对组']+=1
        for name in scopes:
            choose('Scope',name)
            rows=groups[name]
            assert l('[data-close-key]').count()==len(rows)
            assert l('#closeCSV').is_disabled()==(not rows)
            if not rows:
                stats['空明细']+=1
                continue
            with a.expect_download() as c:click('#closeCSV')
            raw=c.value.path().read_bytes()
            assert raw.startswith(b'\xef\xbb\xbf') and b'NaN' not in raw and b'undefined' not in raw and b'Infinity' not in raw
            data=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            assert len(rows)==len(data) and len(data[0])==64
            stats['CSV批次']+=1;stats['CSV条数']+=len(data)
            for r,v in zip(rows,data,strict=True):
                at=r['at'];k=r['key'];d=r['decision']
                assert v['试验版本']=='chan-close-1.0' and v['量价方案版本']==VERSION
                assert v['编号']==r['id'] and int(v['发报UTC毫秒'])==at<=x['closed'] and int(v['版本'])==r['version']
                assert int(v['试验首报'])==r['flow'] and int(v['原快验'])==r['quick']
                assert int(v['本地起点UTC毫秒'])==x['flow']['begin']
                if not r['formal']:assert int(v['满期计分'])==(at+240*M<=x['closed'] and (not d or r['flow']))
                if d:
                    for field,key in [('实际偏移分','shift'),('训练季初UTC毫秒','quarter'),('训练样本','samples'),
                           ('训练首条UTC毫秒','first'),('训练末条UTC毫秒','last'),('原方向读数','score')]:
                        assert (float(v[field]) if v[field] else None)==d[key]
                    assert v['判定']==('同向补报' if r['flow'] else '训练不足' if d['score']==None else '方向相反' if d['score']<0 else '读数为零')
                    assert ('未入选' in v['类型'])!=r['flow']
                    for n in (15,60,240):
                        assert int(v[f'{n}分已收UTC毫秒'])==d['measures'][f'closed{n}']
                        assert float(v[f'{n}分强度'])==d['measures'][f'move{n}']
                else:assert not v['原方向读数'] and not v['判定']
                assert v['有效提前分']==(str(lead[k]) if k in lead else '')
                if k in res:assert int(v['处置UTC毫秒'])==res[k]['at']<=x['closed']
                else:assert not v['处置UTC毫秒']
                if k in path:
                    p=path[k]
                    assert int(v['取价完成UTC毫秒'])==p['at']==at+30*M<=x['closed']
                    assert float(v['可见次开'])==p['entry'] and float(v['第30分收'])==p['finish']
                    assert math.isclose(float(v['有向bp']),p['move']*1e4,abs_tol=1e-9)
                else:assert not v['取价完成UTC毫秒'] and not v['有向bp'] and not v['第30分收']
        return groups
    a.wait_for_selector('body[data-ready=true]');wait()
    requests=[]
    a.on('request',lambda req:requests.append(req.url) if '/api/close-flow?' in req.url else None)
    for coin in ('BTC','ETH'):
        if coin=='ETH':click('#symbol');click('[data-market="ETH-USDT-SWAP"]');wait()
        if l('#latest').is_visible():click('#latest');wait()
        click('#periods [data-tf="5"]');wait()
        end,allL=sourcecheck(coin,get,stats,out,ref)
        n=len(requests)
        click('#closeTrial');choose('Plan','last');choose('Plan','trial')
        assert len(requests)==n
        click('#close')
        x=collect(coin,5,end)
        for days in (7,30,90):verify(x,days,scopes=('decisions','extra'))
        for k in (1,2,4,3):
            for side in (-1,1):verify(x,90,k,side,('decisions',))
        g=verify(x,scopes=('formal','quick','trial','extra','decisions'))
        choose('Plan','last')
        assert l('#closeScope').input_value()=='extra'
        choose('Plan','flow');choose('Scope','decisions')
        assert len(requests)==n+1
        row=next(r for r in g['extra'] if r['at']+240*M<=end)
        target=row['at'];query=f'[data-close-key="{row["key"]}"]'
        click(query+' summary')
        for width in (1366,1024,768,540,390,350):
            a.set_viewport_size({'width':width,'height':980})
            assert l('#popbody').evaluate('e=>e.scrollWidth<=e.clientWidth+1'),width
            if width in (1366,390) and coin=='BTC':
                a.screenshot(path=out/f'判定{width}.png')
            stats['尺寸']+=1
        a.set_viewport_size({'width':1380,'height':1050})
        click(query+' [data-minute-clock]');wait(target)
        for n in (0,-1,1,29,30,239,240):
            t=target+n*M
            if n:jump(t)
            x=collect(coin,1,t);z=verify(x,scopes=('extra','decisions'))
            assert any(r['at']==target for r in z['extra'])==(n>=0)
            if not n:
                assert '待确认' in l(query).inner_text() and '顺向' not in l(query).inner_text()
                click(query+' summary')
                if coin=='BTC':a.screenshot(path=out/'回到试报当分.png')
            click('#close');stats['回放边界']+=1
        cold=next(r for r in allL if r['decision']['score']==None and r['ready'])
        jump(cold['at'])
        verify(collect(coin,1,cold['at']),scopes=('decisions',))
        assert '训练不足' in l(f'[data-close-key="{cold["key"]}"]').inner_text()
        if coin=='BTC':a.screenshot(path=out/'样本不足.png')
        click('#close')
        print('VERIFIED',coin,stats,flush=True)
    # 在本机测试页模拟旧的返回值、切换请求和弹框关闭。恢复真实接口后必须可重新尝试。
    click('#closeTrial')
    a.evaluate("""()=>{const use=window.fetch.bind(window);window.orig=use;window.fetch=async(...args)=>{
      if(!String(args[0]).includes('api/close-flow?'))return use(...args);
      const r=await use(...args),d=await r.json();d.at+=60000;return new Response(JSON.stringify(d))}}""")
    l('#closePlan').select_option('flow')
    a.wait_for_selector('#closeRetry')
    assert not l('#closeCSV').count() and '不一致' in l('#closeStudy').inner_text()
    a.evaluate('()=>{window.fetch=window.orig}');click('#closeRetry');a.wait_for_selector('[data-flow-count]')
    click('#close')
    a.evaluate("""()=>{window.fetch=async(...args)=>{
       const r=await window.orig(...args);if(String(args[0]).includes('api/close-flow?'))
         await new Promise(resolve=>window.release=resolve);return r}}""")
    for mode in ('switch','dismiss'):
        a.evaluate('window.release=undefined')
        click('#closeTrial');l('#closePlan').select_option('flow')
        a.wait_for_function("()=>typeof window.release==='function'")
        if mode=='switch':choose('Plan','last')
        else:click('#close')
        a.evaluate('window.release()')
        a.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
        if mode=='switch':
            assert l('#closePlan').input_value()=='last' and not l('[data-flow-count]').count()
            click('#close')
        else:assert not l('#popup').is_visible()
    a.evaluate('()=>{window.fetch=window.orig}')
    stats['延迟与恢复']+=3

def run(out,exe,ref):
    out.mkdir(parents=True,exist_ok=False)
    stats=Counter();issues=[]
    with host(exe,out/'ws') as (link,get),sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,args=['--disable-background-networking','--no-first-run'])
        tab=browser.new_page(viewport={'width':1380,'height':1050})
        tab.set_default_timeout(22000)
        tab.on('pageerror',lambda e:issues.append(str(e)))
        tab.on('console',lambda e:issues.append(e.text) if e.type=='error' else None)
        tab.on('response',lambda r:issues.append(str(r.status)+' '+r.url.split('/api/')[-1].split('#')[0]) if r.status>=400 else None)
        try:
            tab.goto(link);test(tab,get,stats,out,ref)
            assert not issues,issues
            dump(out/'临价页面.json',dict(版本=VER,应用=digest(exe),核对=dict(stats),异常=issues))
            print('CLOSE_FLOW_UI_PASS',stats)
        except Exception:
            print(issues)
            tab.screenshot(path=out/'现场.png')
            raise
        finally:browser.close()

if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path);p.add_argument('--exe',type=Path,default=APP)
    p.add_argument('--ref',type=Path,help='复核本次 2025-08-18 起的固定本地切片时传入独立对照')
    run(**vars(p.parse_args()))
