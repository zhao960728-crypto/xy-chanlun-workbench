"""隔离工作区及无界面浏览器的量价页面验收。对照原始盘面接口，穿过快验到处置、定价与满期的边界。"""
from __future__ import annotations
import argparse,csv,io,json,math,re
from collections import Counter,defaultdict
from datetime import datetime,timezone
from playwright.sync_api import sync_playwright
from 量价服务核验 import APP,VER,W,M,DAY,local,request,host,dump,digest,Path

def section(row,axis):
    if axis=='peer':return row['peerBand']
    if axis=='market':return row['marketBand']
    m=row['measures']
    if not m:return '未分档'
    if axis=='votes':return str(sum(m['move'+str(k)]>0 for k in (15,60,240)))+' 周期同向'
    if axis=='strength':
        a=m['efficiency6']
        return '顺向较强' if a>=.35 else '逆向较强' if a<=-.35 else '拉锯'
    if axis=='volume':
        a=m['volumeRatio']
        return '未分档' if a is None else '放量' if a>=1.5 else '缩量' if a<.75 else '常量'
    raise ValueError(axis)

def index(rows):return {r['key']:r for r in rows}

def expected(x,source,axis='peer',kind=0,side=0,days=90):
    closed=x['closed']
    start=closed-days*DAY
    log=x['priceLog']
    flow=index(x['priceFlow']['items'])
    path=index(log['paths'])
    change=index(log['outcomes'])
    signal=[r for r in log['notices'] if start<r['at']<=closed and
            (not kind or (4 if r['follow'] else r['kind'])==kind) and (not side or r['side']==side)]
    key=lambda r,t:(r['id'],r['follow'],r['extreme'],r['price'],t)
    formal={key(r,r['at']) for r in signal if r['formal']}
    def accept(r):
        if source=='formal':return r['formal']
        return r['quick'] and (source=='quick' or (source=='extension')==r['extension'])
    items=[r for r in reversed(signal) if accept(r)]
    out={}
    for tag in ['全部']+sorted(set(section(flow[r['key']],axis) for r in items)):
        group=[r for r in items if tag=='全部' or section(flow[r['key']],axis)==tag]
        mat=[r for r in group if r['at']+48*W<=closed and r['key'] in path]
        good=sum(path[r['key']]['move']>0 for r in mat)
        hit=lambda r:change.get(r['key'],{}).get('status')=='原极值确认'
        cov={key(r,change[r['key']]['at']) for r in group if hit(r)}.intersection(formal)
        out[tag]=(group,len(mat),good,sum(hit(r) for r in mat),len(cov),len(formal))
    return out,flow,path,change

def verify(a,get,out,stats):
    l=a.locator
    def wait():
        a.wait_for_selector('#loadline[hidden]',state='attached')
        assert not l('#problem').is_visible()
    def click(s):l(s).first.click()
    def select(k,v):
        el=l('[data-flow-filter="'+k+'"]')
        if el.input_value()!=str(v):el.select_option(str(v))
        assert el.input_value()==str(v)
    def fetch(x,source,axis='peer',kind=0,side=0,days=90):
        for k,v in [('source',source),('axis',axis),('kind',kind),('side',side),('range',days)]:select(k,v)
        base,flow,path,change=expected(x,source,axis,kind,side,days)
        localtext={b.get_attribute('data-flow-group'):b.inner_text() for b in l('[data-flow-group]').all()}
        for tag,text in localtext.items():
            group,n,good,hit,covered,total=base.get(tag,([],0,0,0,0,base['全部'][-1]))
            assert f'{len(group)} 条提示' in text and f'{good} / {n} 顺向' in text,(text,tag,n,good)
            if source=='quick':
                turns=sum(not r['extension'] and r['at']+48*W<=x['closed'] for r in group)
                assert f'分型 {turns}/{n}' in text
            if source!='formal':
                assert f'{covered} / {total} 覆盖' in text,(text,tag,covered,total)
                if n:
                    pct=float(re.search(r'([\d.]+)%\s*原极值确认',text).group(1))
                    assert abs(pct-100*hit/n)<.0500001
            stats['分档']+=1
        assert set(base)<=set(localtext)
        assert f'{base["全部"][2]}/{base["全部"][1]}' in l('.flow-overview').inner_text()
        pairs=defaultdict(lambda:[[],[]])
        keys=[k for k in localtext if k not in ('全部','未分档')]
        for i,k in enumerate((keys[0],keys[-1])):
            for r in base.get(k,([],))[0]:
                if r['at']+48*W>x['closed']:continue
                key=(4 if r['follow'] else r['kind'],r['side'],r['extension'],datetime.fromtimestamp(r['at']/1000,timezone.utc).year)
                pairs[key][i].append(int(path[r['key']]['move']>0))
        both=[a for a in pairs.values() if a[0] and a[1]]
        desc=l('.flow-match').inner_text()
        assert f'可比 {len(both)} 组' in desc
        if both:
            total=delta=0
            for h,g in both:
                w=1/(1/len(h)+1/len(g))
                total+=w
                delta+=w*(sum(h)/len(h)-sum(g)/len(g))
            show=float(re.search(r'([-+\d.]+) 个百分点',desc).group(1))
            assert abs(100*delta/total-show)<.005001,desc
        else:assert '暂无两端' in desc
        stats['同条件差值']+=1
        return base,flow,path,change
    def exported(x,source,axis='peer',band='全部',result='all'):
        base,flow,path,change=fetch(x,source,axis)
        click(f'[data-flow-group="{band}"]')
        select('result',result)
        def include(r):
            p=path.get(r['key'])
            if result=='down':return p and p['move']<=0
            if result=='up':return p and p['move']>0
            if result=='miss':return r['at']+48*W<=x['closed'] and change.get(r['key'],{}).get('status')!='原极值确认'
            if result=='open':return r['at']+48*W>x['closed']
            return True
        rows=[r for r in base[band][0] if include(r)]
        if not rows:
            assert l('#flowCsv').is_disabled() and l('.price-case').count()==0
            return []
        with a.expect_download() as d:click('#flowCsv')
        dl=d.value
        body=dl.path().read_bytes()
        assert body.startswith(b'\xef\xbb\xbf')
        rec=list(csv.DictReader(io.StringIO(body.decode('utf-8-sig'))))
        assert len(rec)==len(rows) and len(rec[0])==41
        for r,y in zip(rows,rec,strict=True):
            k=r['key'];v=flow[k];m=v['measures'];p=path.get(k);o=change.get(k)
            assert y['合约']==x['quote']['id'] and int(y['发报UTC毫秒'])==r['at'] and y['编号']==r['id']
            assert y['同类位置']==v['peerBand'] and y['普通行情档']==v['marketBand']
            assert y['当前分组']==section(v,axis)
            if m:
                for j,name in ((15,'15分截止'),(60,'1小时截止'),(240,'4小时截止')):
                    assert int(y[name])==m['closed'+str(j)]
            if p:
                assert float(y['可见次开'])==p['entry'] and float(y['可见第六收'])==p['finish']
                assert math.isclose(float(y['已知方向bp']),p['move']*1e4,abs_tol=1e-9)
            else:assert y['可见次开']==y['可见第六收']==y['已知方向bp']==''
            assert (y['已满期']=='是')==(r['at']+48*W<=x['closed'])
            if o:assert y['截至处置']==o['status']
            elif r['formal']:assert y['截至处置']=='正式确认'
            if o and o['status']=='原极值确认':assert int(y['有效提前分钟'])==(o['at']-r['at'])//M
            else:assert y['有效提前分钟']==''
        stats['导出批次']+=1;stats['导出条数']+=len(rows)
        return rec
    def at(t):
        click('#clockpick')
        a.fill('#dateinput',local(t).replace(' ','T'))
        click('#dateform button.primary')
        wait()
        a.wait_for_function('s=>document.getElementById("asof").innerText===s',arg=local(t))
    a.wait_for_selector('body[data-ready=true]')
    a.wait_for_selector('#flowReview')
    for coin in ('BTC','ETH'):
        if coin=='ETH':
            click('#symbol');click('[data-market="ETH-USDT-SWAP"]');wait()
        if l('#latest').is_visible():click('#latest');wait()
        x=get(request(coin))
        if coin=='BTC':a.screenshot(path=out/'五分钟盘面.png')
        click('#flowReview');a.wait_for_selector('.flow-study')
        for source in ('quick','formal','turn','extension'):
            for axis in ('peer','market','votes','volume','strength'):
                fetch(x,source,axis)
            for kind in (1,2,4,3):
                for side in (1,-1):fetch(x,source,'peer',kind,side,30)
        for src,axis,band,result in [('formal','market','全部','down'),('turn','volume','全部','all'),
            ('extension','strength','全部','up'),('quick','peer','上档','all'),('quick','peer','全部','miss'),
            ('quick','peer','全部','all')]:
            exported(x,src,axis,band,result)
        allrows=expected(x,'quick')[0]['全部'][0]
        assert len(allrows)>30 and l('.price-case').count()==30
        while l('#flowMore').count():click('#flowMore')
        assert [int(v) for v in l('.price-case').evaluate_all('els=>els.map(e=>e.dataset.key)')]==[r['key'] for r in allrows]
        stats['翻页记录']+=len(allrows)
        select('range','chart')
        assert '仅图内' in l('[data-flow-filter=range] option:checked').inner_text()
        select('range',90)
        for mode in ('quickAll','watch','both52','phaseAll','waitTier'):
            click('[data-price-mode="'+mode+'"]')
            a.wait_for_selector('[data-price-mode="'+mode+'"][aria-pressed=true]')
            click('[data-price-mode=flow]')
        if coin=='BTC':
            for w in (380,600,800,1024,1366):
                a.set_viewport_size({'width':w,'height':850})
                l('#popbody').evaluate('e=>e.scrollTop=0')
                assert l('#popbody').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
                stats['宽度']+=1
                if w==380:a.screenshot(path=out/'窄屏.png')
            a.set_viewport_size({'width':1440,'height':980})
            l('#popbody').evaluate('e=>e.scrollTop=0')
            a.screenshot(path=out/'分组.png')
            click('.flow-card .flow-model summary')
            l('#popbody').evaluate('e=>e.scrollTop=e.querySelector(".flow-card").offsetTop-100')
            a.screenshot(path=out/'当刻读数.png')
        click('.flow-card button[data-event]');wait()
        t=allrows[0]['at']
        a.wait_for_function('s=>document.getElementById("asof").innerText===s',arg=local(t))
        click('#flowReview')
        assert l('.flow-card button').first.get_attribute('data-event')==str(t)
        click('#close')
        click('#periods [data-tf="15"]');wait()
        assert l('#flowReview').count()==0
        click('#periods [data-tf="5"]');wait()
        actions=index(x['priceLog']['outcomes'])
        # 从真实快验中抽已命中的样本做边界核验。原始候选首次出现可能比快验更早。
        success=next(r['at'] for r in allrows if r['at']+48*W<=x['closed'] and
                     actions.get(r['key'],{}).get('status')=='原极值确认')
        for time in ([1798038300000,success] if coin=='BTC' else [success]):
            for k in (-1,0,1,3,5,6,47,48):
                t=time+k*W
                at(t)
                click('#flowReview')
                snap=get(request(coin,5,t))
                rows=exported(snap,'quick')
                current=[r for r in rows if int(r['发报UTC毫秒'])==time]
                assert bool(current)==(k>=0),(coin,time,k,rows[0])
                if current:
                    for r in current:
                        assert bool(r['已知方向bp'])==(k>=6) and (r['已满期']=='是')==(k>=48)
                        if k==0:assert r['截至处置']=='待确认'
                        if time==1798038300000 and k>=3:assert r['截至处置']=='撤销'
                    if time==success and k==48:assert any(r['截至处置']=='原极值确认' for r in current)
                click('#close')
                stats['截断时刻']+=1
        print('UI_PASS',coin,stats,flush=True)

def run(out,exe=APP):
    out.mkdir(parents=True,exist_ok=False)
    with host(exe,out/'ws') as (link,get),sync_playwright() as p:
        br=p.chromium.launch(headless=True,args=['--no-first-run','--disable-background-networking'])
        a=br.new_page(viewport={'width':1440,'height':980})
        a.set_default_timeout(17000)
        errors=[]
        stats=Counter()
        a.on('pageerror',lambda e:errors.append(str(e)))
        a.on('console',lambda e:errors.append(e.text) if e.type=='error' else None)
        a.on('response',lambda r:errors.append(str(r.status)+' '+r.url.split('/api/')[-1].split('#')[0]) if r.status>=400 else None)
        try:
            a.goto(link)
            verify(a,get,out,stats)
            assert not errors,errors
            dump(out/'页面验收.json',dict(版本=VER,应用=digest(exe),核对=dict(stats),异常=errors))
        except Exception:
            print(errors)
            a.screenshot(path=out/'排查.png')
            raise
        finally:br.close()

if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    cli.add_argument('--exe',type=Path,default=APP)
    run(**vars(cli.parse_args()))
