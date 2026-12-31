"""只连本机隔离的验证版，按历史快照核对临收主表、导出、真实分钟跳转及前后截止。"""
from __future__ import annotations
import argparse,io,csv,math
from collections import Counter
from playwright.sync_api import sync_playwright
from 量价服务核验 import APP,VER,W,M,DAY,local,request,host,dump,digest,Path


def access(x):
    t=x['closed'];data=x['closeTrial']
    assert data['version']=='chan-close-1.0' and x['indicatorVersion']==VER
    assert all(r['at']<=t for k in ('notices','paths','outcomes') for r in data[k])
    return data


def expected(x,plan,days,kind,side):
    data=access(x);end=x['closed'];start=end-days*DAY
    def hit(r):
        return (start<r['at']<=end and r['ready'] and (not kind or kind==(4 if r['follow'] else r['kind']))
                and (not side or side==r['side']))
    seq=sorted([r for r in data['notices'] if hit(r)],key=lambda r:(r['at'],r['key']),reverse=True)
    path={r['key']:r for r in data['paths']};res={r['key']:r for r in data['outcomes']}
    def link(r,t):return r['id'],r['follow'],r['extreme'],r['price'],t
    fs={link(r,r['at']) for r in seq if r['formal']}
    lead={}
    for r in seq:
        o=res.get(r['key'])
        if o and o['status']=='原极值确认':
            assert link(r,o['at']) in fs and r['at']<o['at']<=r['at']+240*M
            lead[r['key']]=(o['at']-r['at'])//M
    groups={'quick':[r for r in seq if r['quick']], 'trial':[r for r in seq if r[plan]],
        'extra':[r for r in seq if r[plan] and not r['quick']],'formal':[r for r in seq if r['formal']]}
    metrics={}
    for name in ('quick','trial','extra'):
        ids={r['key'] for r in groups[name]}
        early=[lead[k] for k in ids if k in lead]
        due=[r['key'] for r in groups[name] if r['at']+240*M<=end]
        metrics[name]=[(sum(path[j]['move']>0 for j in due),len(due)),(sum(k in lead for k in due),len(due))]
        metrics[name].extend((sum(k>=gate for k in early),len(fs)) for gate in (1,2,5,10))
    return groups,path,res,lead,metrics


def test(a,get,stats,out):
    l=a.locator
    def click(s):l(s).first.click()
    def wait():
        a.wait_for_selector('#loadline[hidden]',state='attached')
        a.wait_for_selector('#closeTrial')
        assert not l('#problem').is_visible()
    def choose(k,v):
        e=l('#close'+k)
        if e.input_value()!=str(v):e.select_option(str(v))
        assert l('#close'+k).input_value()==str(v)
    def at(t):
        click('#clockpick')
        a.fill('#dateinput',local(t).replace(' ','T'))
        click('#dateform button.primary')
        wait()
        a.wait_for_function('x=>document.getElementById("asof").innerText===x',arg=local(t))
    def checked(x,plan='trial',days=90,kind=0,side=0,export=()):
        for k,v in [('Plan',plan),('Range',days),('Kind',kind),('Side',side)]:choose(k,v)
        groups,path,res,lead,metrics=expected(x,plan,days,kind,side)
        for g in ('quick','trial'):
            text=l('[data-close-row="'+g+'"]').inner_text()
            for win,n in metrics[g]:
                assert f'{win} / {n}' in text,(text,metrics[g])
        for win,n in metrics['extra'][:2]:assert f'{win} / {n}' in l('.ct-extra').inner_text()
        stats['对照']+=1
        for key in export:
            choose('Scope',key)
            rows=groups[key]
            assert l('[data-close-key]').count()==len(rows)
            assert l('#closeCSV').is_disabled()==(not rows)
            if not rows:
                stats['空组']+=1
                continue
            with a.expect_download() as d:click('#closeCSV')
            raw=d.value.path().read_bytes()
            assert raw.startswith(b'\xef\xbb\xbf')
            payload=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            assert len(payload)==len(rows) and len(payload[0])==44
            stats['CSV批次']+=1;stats['明细']+=len(payload)
            for r,v in zip(rows,payload,strict=True):
                k=r['key'];o=res.get(k);p=path.get(k)
                assert v['编号']==r['id'] and int(v['发报UTC毫秒'])==r['at']<=x['closed']
                assert int(v['版本'])==r['version'] and int(v['主钟UTC毫秒'])==r['mainAt']
                assert int(v['来源可见UTC毫秒'])==r['seen']<=r['mainAt']<=r['at']
                assert v['试验版本']=='chan-close-1.0'
                assert int(v['原快验'])==r['quick'] and int(v['试验首报'])==r[plan] and int(v['正式点'])==r['formal']
                if r['measures']:
                    m=r['measures']
                    assert int(v['本柱已收分'])==m['used'] and r['at']==r['mainAt']+M*m['used']
                    assert 0<float(v['同长度量比'])<=1.5 and float(v['同长度量比'])==m['volumeRatio']
                if o:
                    assert int(v['处置UTC毫秒'])==o['at']<=x['closed'] and v['已见状态']==o['status']
                else:assert not v['处置UTC毫秒']
                assert v['有效提前分']==(str(lead[k]) if k in lead else '')
                if p:
                    assert int(v['取价完成UTC毫秒'])==p['at']==r['at']+30*M<=x['closed']
                    assert float(v['可见次开'])==p['entry'] and float(v['第30分收'])==p['finish']
                    assert math.isclose(float(v['有向bp']),10000*p['move'],abs_tol=1e-9)
                else:assert not (v['取价完成UTC毫秒'] or v['有向bp'] or v['可见次开'] or v['第30分收'])
                if not r['formal']:assert int(v['满期计分'])==(r['at']+240*M<=x['closed'])
        return groups
    a.wait_for_selector('body[data-ready=true]')
    wait()
    for coin in ('BTC','ETH'):
        if coin=='ETH':
            click('#symbol');click('[data-market="ETH-USDT-SWAP"]');wait()
        if l('#latest').is_visible():click('#latest');wait()
        click('#periods [data-tf="5"]');wait()
        x=get(request(coin,5))
        data=access(x)
        if coin=='BTC':a.screenshot(path=out/'五分钟入口.png')
        click('#closeTrial')
        a.wait_for_selector('#closeStudy')
        if coin=='BTC':a.screenshot(path=out/'临收对照.png')
        for plan in ('trial','last'):
            for days in (7,30,90):
                opts=('extra','quick','trial','formal') if days==90 else ('extra',)
                checked(x,plan,days,export=opts)
            for kind in (1,2,4,3):
                for side in (1,-1):checked(x,plan,90,kind,side,('extra',))
        src=checked(x,export=('extra',))['extra']
        first=next(r for r in src if r['at']+240*M<=x['closed'] and r['measures']['used']<4)
        target=first['at'];main=first['mainAt']
        link=f'[data-close-key="{first["key"]}"]'
        for w in (1366,1024,760,540,390):
            a.set_viewport_size({'width':w,'height':930})
            assert l('#popbody').evaluate('e=>e.scrollWidth<=e.clientWidth+1'),w
            stats['尺寸']+=1
            if w==390 and coin=='BTC':a.screenshot(path=out/'窄屏.png')
        a.set_viewport_size({'width':1440,'height':1020})
        click(link+' [data-minute-clock]')
        wait()
        a.wait_for_function('x=>document.getElementById("asof").innerText===x',arg=local(target))
        stats['分钟返回']+=1
        for j in (0,-1,1,4,29,30,239,240):
            t=target+j*M
            if j:at(t)
            cur=get(request(coin,1,t))
            assert cur['closed']==t
            click('#closeTrial')
            sub=checked(cur,export=('extra',))['extra']
            assert bool([r for r in sub if r['key']==first['key']])==(j>=0)
            if not j:
                text=l(link).inner_text()
                assert '待确认' in text and '顺向' not in text
                if coin=='BTC':
                    click(link+' summary')
                    a.screenshot(path=out/'截在试报分钟.png')
            if j==240:
                click(link+' [data-five-clock]');wait()
                a.wait_for_function('x=>document.getElementById("asof").innerText===x',arg=local(main))
                click('#closeTrial')
                before=checked(get(request(coin,5,main)),export=('extra',))['extra']
                assert all(r['at']<target for r in before)
                stats['主钟返回']+=1
            click('#close')
            stats['截至分钟']+=1
        print('TRIAL_UI',coin,stats,flush=True)
    click('#periods [data-tf="15"]')
    a.wait_for_selector('#loadline[hidden]',state='attached')
    assert not l('#closeTrial').count() and get(request('ETH',15))['closeTrial'] is None


def run(out,exe=APP):
    out.mkdir(exist_ok=False,parents=True)
    with host(exe,out/'ws') as (link,get),sync_playwright() as pw:
        br=pw.chromium.launch(headless=True,args=['--no-first-run','--disable-background-networking'])
        tab=br.new_page(viewport={'width':1440,'height':1020})
        tab.set_default_timeout(17000)
        issues=[];stats=Counter()
        tab.on('pageerror',lambda e:issues.append(str(e)))
        tab.on('console',lambda e:issues.append(e.text) if e.type=='error' else None)
        tab.on('response',lambda r:issues.append(str(r.status)+' '+r.url.split('/api/')[-1].split('#')[0]) if r.status>=400 else None)
        try:
            tab.goto(link)
            test(tab,get,stats,out)
            assert not issues,issues
            dump(out/'临收页面.json',dict(版本=VER,应用=digest(exe),核对=dict(stats),异常=issues))
            print('CLOSE_UI_PASS',stats)
        except Exception:
            print(issues)
            tab.screenshot(path=out/'现场.png')
            raise
        finally:br.close()


if __name__=='__main__':
    if not __debug__:raise RuntimeError('需开启断言')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--exe',type=Path,default=APP)
    run(**vars(p.parse_args()))
