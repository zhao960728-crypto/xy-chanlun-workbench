"""离线 HTML 黑盒验收。断网、客户分期、错相与整表导出均从用户界面操作。"""
from __future__ import annotations
import argparse,csv,io
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
from playwright.sync_api import sync_playwright
from 量价核算 import read_csv,zipped,digest,dump,VENUES,Q,FORM
from 量价底稿 import COINS

def f(v):return f'{float(v):,.0f}'

def run(job,page,out):
    out.mkdir(exist_ok=False,parents=True)
    clocks={(r['平台'],r['偏移'],r['分期']):r for r in read_csv(job/'perf2'/'整体时钟.csv')
            if r['方案']==Q and r['分组']=='全部'}
    formal={(r['平台'],r['偏移'],r['分期']):r for r in read_csv(job/'pathstudy'/'逐根路径.csv')
            if r['阶段']==FORM and r['分组']==r['档']=='全部' and r['分钟']=='30'}
    cases=[]
    cnt=Counter()
    issues=[]
    with sync_playwright() as pw:
        br=pw.chromium.launch(headless=True)
        a=br.new_page(viewport={'width':1440,'height':990},offline=True)
        a.on('request',lambda r:issues.append('外链') if not (r.url.startswith(('file:','blob:','data:'))) else None)
        a.on('console',lambda c:issues.append(c.text) if c.type=='error' else None)
        a.on('pageerror',lambda e:issues.append(str(e)))
        l=a.locator
        def ready():
            a.wait_for_selector('body[data-ready=true]')
            assert not issues,issues
        def choose(id,value):
            if l(id).input_value()!=str(value):
                l(id).select_option(str(value))
                ready()
                assert l(id).input_value()==str(value)
        def snap(name):a.screenshot(path=out/(name+'.png'))
        def check_width():
            assert a.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1')
            cnt['窗口']+=1
        def read_download():
            with a.expect_download() as dl:l('#download').click()
            raw=dl.value.path().read_bytes()
            assert raw[:3]==b'\xef\xbb\xbf'
            data=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            assert len(data)>0 and len(data[0])==48
            cnt['CSV批次']+=1;cnt['CSV记录']+=len(data)
            return data
        def stats():return [e.inner_text() for e in l('#stats .stat').all()]
        def snapshot(v,s,period,mode):
            choose('#period',period)
            choose('#stage',mode)
            code=v,str(s),period
            lines=stats()
            assert len(lines)==4
            if mode=='quick':
                r=clocks[code]
                for txt,(val,num,den) in zip(lines,[('顺向率','顺向','满期'),('确认率','命中','满期'),('覆盖率','提前覆盖','正式点'),('早10分且顺率','早10分且顺','共同正式')]):
                    assert f(r[num])+' / '+f(r[den]) in txt
                    assert abs(float(txt.splitlines()[1][:-1])-float(r[val]))<.00501,(code,txt)
            else:
                r=formal[code]
                assert f(r['顺向'])+' / '+f(r['样本']) in lines[0]
            cnt['分期状态']+=1
        def case_download(venue,s,period,stage):
            choose('#period',period);choose('#stage',stage)
            l('#go').click()
            a.wait_for_selector('#origin')
            result=read_download()
            head='快验' if stage=='quick' else FORM
            native=clocks[venue,str(s),period] if stage=='quick' else formal[venue,str(s),period]
            assert len(result)==int(native['满期' if stage=='quick' else '样本'])
            assert sum(int(r['顺向']) for r in result)==int(native['顺向'])
            if stage=='quick':
                assert sum(r['处置'].startswith('原极值确认') for r in result)==int(native['命中'])
            store={}
            for coin in COINS:
                path=job/'samples'/f'{venue}-{s}-{coin}-计价.csv.gz'
                for r in zipped(path):
                    if r['方案']==(Q if stage=='quick' else FORM):store[coin,r['记录']]=r
            for r in result:
                x=store[r['币种'],r['记录']]
                assert int(r['发报毫秒'])==int(x['发报']) and float(r['次开'])==float(x['次开'])
                assert abs(float(r['方向基点'])-float(x['方向bp']))<1e-6
                assert float(r['第六收'])==float(r['第6根收盘'])==float(x['终点'])
                assert int(x['顺向'])==int(r['顺向'])
            assert l('#cases button').count()==min(24,len(result))
            assert l('#current').inner_text().count('未满 6 根')==1
            a.click('#next');a.click('#prev');a.click('#older');a.click('#newer')
            first=result[0]
            assert first['编号'] in l('#reading .mono').inner_text()
            a.fill('#find',first['编号'])
            assert first['编号'] in l('#reading .mono').inner_text()
            a.fill('#find','不匹配的样本')
            assert l('#download').is_disabled() and not l('#origin').count()
            a.fill('#find','')
            for j in range(13):
                if j:a.click('#forth')
                text=l('#current').inner_text()
                assert ('未满 6 根' in text)==(j<6)
                assert (' bp' in text)==(j>=6)
                tick=int(first['发报毫秒'])+300000*j
                assert datetime.fromtimestamp(tick/1e3,timezone.utc).strftime('%Y-%m-%d %H:%M') in text
                assert l('#chartArea g').count()==12+j
                if stage=='quick':
                    x=store[first['币种'],first['记录']]
                    known=bool(x['处置时']) and int(x['处置时'])<=tick
                    assert ('尚待确认' in text)!=known
                else:assert '正式确认' in text
                if j==0 and stage=='quick' and venue=='OKX':snap('逐根起点')
                if j==6 and stage=='quick' and venue=='OKX':snap('逐根第六收')
                cnt['逐根截断']+=1
            a.click('#mature')
            assert '第 48 根' in l('#clockNote').inner_text()
            a.click('#back');assert '12 根' in l('#clockNote').inner_text()
            a.click('#origin');assert '未满 6 根' in l('#current').inner_text()
            a.keyboard.press('ArrowRight');assert l('#slider').input_value()=='1'
            a.click('#six');assert ' bp' in l('#current').inner_text()
            if stage=='quick':
                choose('#outcome','miss')
                assert '事后' in l('#sampleNote').inner_text()
                a.click('#mature');assert '原极值确认' not in l('#current').inner_text()
                assert all('原极值确认' not in r['处置'] for r in read_download())
                choose('#outcome','early')
                assert len(read_download())==int(native['早10分且顺'])
            cases.append(dict(平台=venue,偏移=s,分期=period,阶段=head,样本=len(result)))
            a.click('[data-view=overview]')
        try:
            a.goto(page.resolve().as_uri())
            ready()
            snap('量价总览')
            for width in (380,600,800,1024,1366):
                a.set_viewport_size(dict(width=width,height=850));check_width()
            a.set_viewport_size(dict(width=1440,height=990))
            for v in VENUES:
                choose('#venue',v)
                for s in range(5):
                    choose('#shift',s)
                    for period in ('长期','前推','近期'):
                        for stage in ('quick','formal'):snapshot(v,s,period,stage)
                choose('#shift',0)
                case_download(v,0,'前推','quick')
                case_download(v,0,'近期','formal')
                print(v,cnt,flush=True)
            a.click('#reset');ready()
            for axis in ('votes','volGroup','trendGroup','market','positive','band'):
                choose('#axis',axis)
                assert len(l('#bandTable tbody tr').all())>=5
                if axis=='positive':
                    assert '53.43%' in l('#bandTable').inner_text()
                l('#bandTable [data-go="group/0"]').first.click()
                assert l('#band').input_value()=='0'
                a.click('[data-view=overview]')
                cnt['量价分组']+=1
            a.click('#timing summary')
            assert l('#pace tbody tr').count()==3
            assert '1,025' in l('#pace tbody tr:nth-child(2)').inner_text()
            assert '504 / 1,025' in l('#pace tbody tr:nth-child(2)').inner_text()
            assert '0.00%' in l('#pace tbody tr:nth-child(3)').inner_text()
            check_width()
            l('#pace tbody tr:nth-child(2) button').click();ready()
            assert '656 / 1,353' in stats()[0]
            l('#pace tbody tr:nth-child(3) button').click();ready()
            assert '2,029 / 4,386' in stats()[0]
            choose('#stage','formal')
            assert l('#timing').is_hidden() and not l('#pace tbody tr').count()
            choose('#stage','quick')
            assert l('#timing').is_visible()
            cnt['确认节奏']=3
            a.click('#ranges summary')
            assert l('#windows tbody tr').count()==12
            a.click('#windows tbody tr:first-child button');ready()
            assert l('#period').input_value()=='自选' and '224 / 478' in stats()[0]
            a.click('#previousWindow');ready();assert l('#endDate').input_value()=='2026-09-01'
            a.fill('#startDate','2026-09-02');a.click('#applyDates');assert '保持不变' in l('#dateHint').inner_text()
            a.fill('#startDate','2023-01-01');a.click('#applyDates');ready()
            assert '2,685 / 5,739' in stats()[0]
            for field,val in [('coin','1'),('stage','turn'),('kind','4'),('side','-1'),('regime','0')]:
                choose('#'+field,val)
            a.click('#go')
            if l('#download').is_enabled():
                result=read_download()
                assert all(z['币种']=='ETH' and z['点型']=='跟随类二卖' and z['阶段']=='分型初现' and z['前六小时']=='震荡' for z in result)
                cnt['联合筛选']=len(result)
            choose('#regime','2')
            assert l('#download').is_disabled()
            a.click('#reset');ready();a.click('#go')
            for width in (380,600,800,1024,1366):
                a.set_viewport_size(dict(width=width,height=820));check_width()
            assert not issues
            dump(out/'离线验收.json',dict(页面=digest(page),样本=cases,检查=dict(cnt),错误=issues))
            print('OFFLINE_PASS',cnt)
        except Exception:
            print(issues)
            snap('排查')
            raise
        finally:br.close()

if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('job','page','out'):cli.add_argument(name,type=Path)
    run(**vars(cli.parse_args()))
