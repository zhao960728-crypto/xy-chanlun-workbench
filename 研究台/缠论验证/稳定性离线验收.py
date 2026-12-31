"""断网检查稳定性报告的原价窗口、量价分档、提前方案及下载文件。"""
from __future__ import annotations
from pathlib import Path
import argparse,csv,io
from collections import Counter
from playwright.sync_api import sync_playwright
from 量价核算 import read_csv,zipped,digest,dump


def run(job,page,out):
    out.mkdir(exist_ok=False,parents=True)
    errors=[];counts=Counter()
    windows={(r['平台'],r['偏移'],r['分支'],r['段末不含']):r for r in zipped(job/'scan11/滚动116天.csv.gz')}
    clock={(r['平台'],r['偏移'],r['分期'],r['分组'],r['方案']):r for r in read_csv(job/'aheadperf/时距.csv')}
    band={(r['平台'],r['偏移'],r['分期'],r['阶段'],r['分组'],r['档']):r
          for r in read_csv(job/'relatives/分档对照.csv') if r['模型']=='D3'}
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True)
        w=b.new_page(viewport={'width':1420,'height':1000},offline=True)
        w.on('pageerror',lambda e:errors.append(str(e)))
        w.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
        w.on('request',lambda r:errors.append('外链') if not r.url.startswith(('file:','data:','blob:')) else None)
        l=w.locator
        def choose(key,val):
            if l('#'+key).input_value()!=str(val):
                l('#'+key).select_option(str(val))
                assert l('#'+key).input_value()==str(val)
                counts['筛选']+=1
            assert not errors,errors
        def click(sel):
            l(sel).click()
            assert not errors,errors
        def viewport(width):
            w.set_viewport_size(dict(width=width,height=950))
            assert w.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width
            counts['窗口尺寸']+=1
        def snap(name):w.screenshot(path=out/(name+'.png'),animations='disabled')
        def export(name):
            with w.expect_download() as download:click('#'+name)
            raw=download.value.path().read_bytes()
            assert raw.startswith(b'\xef\xbb\xbf')
            items=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            assert all(None not in r and None not in r.values() for r in items)
            counts['导出']+=1;counts[name]+=len(items)
            return items
        def widths():
            for n in (320,375,440,580,681,760,960,961,1110,1340,1440):viewport(n)
        try:
            w.goto(page.resolve().as_uri())
            w.wait_for_selector('body[data-ready=true]',timeout=9000)
            assert not errors,errors
            snap('长期走势');widths()
            assert '39.32%' in l('#historyNote').inner_text()
            click('#peak');assert '2022-04-09' in l('#selectedTitle').inner_text()
            snap('前一次高位')
            click('#after');click('#before');click('#latest')
            assert l('#after').is_disabled()
            click('#legend button[data-line="0"]');click('#legend button[data-line="2"]')
            click('#peak');assert l('#legend button[data-line="0"]').get_attribute('aria-pressed')=='true'
            click('#spark');assert int(l('#slider').input_value()) in range(129,161)
            choose('cluster',4);click('#reset')
            for v in ('OKX','Binance'):
                choose('venue',v)
                for s in range(5):
                    choose('shift',s)
                    res=export('windows')
                    assert len(res)==296*4 and '2026-12-26' in res[-1]['UTC终点不含']
                    for row in res:
                        if row['阶段']=='全部快验':continue
                        k={'分型初现':'分型快验','反向延伸':'延伸快验','正式确认':'正式'}[row['阶段']]
                        x=windows[v,str(s),k,row['UTC终点不含']]
                        assert row['UTC开始']==x['段初'] and row['满期']==x['窗内'] and row['顺向']==x['窗内顺']
                        counts['滚动原值']+=1
            choose('coin',1);choose('side',-1);choose('family','二类');choose('regime',1)
            assert l('#cluster').is_disabled()
            click('#reset')
            click('[data-tab="1"]');snap('量价条件');widths()
            for v in ('OKX','Binance'):
                choose('venue',v)
                for s in range(5):
                    choose('shift',s)
                    for j,st in [(2,'快验'),(3,'正式')]:
                        choose('stage',j)
                        rows=export('grades')
                        assert len(rows)==21
                        for r in rows:
                            if r['条件']!='同类位置':continue
                            k=(v,str(s),'前推',st,'全部',{'未分档':'无','上档':'高','中档':'中','下档':'低'}[r['分组']])
                            if k not in band:
                                assert k[-1]=='无' and r['满期']==r['顺向']=='0'
                                counts['无冷启记录']+=1
                                continue
                            x=band[k]
                            assert x['分档数']==r['满期'] and x['顺向']==r['顺向']
                            counts['同类档']+=1
            click('[data-change="family"][data-val="类二"]');assert l('#family').input_value()=='类二'
            choose('coin',0);choose('stage',0);choose('regime',-1);choose('period','近期');choose('side',1)
            click('[data-change="shift"][data-val="2"]');assert l('#shift').input_value()=='2'
            viewport(390);snap('窄屏分档')
            click('#reset');viewport(1410);click('[data-tab="2"]')
            snap('方案对照');widths()
            click('#raw');assert l('#raw').get_attribute('aria-pressed')=='true'
            click('#raw')
            for i in range(10):
                l('#policyTable tbody button').nth(i).click()
                assert l('#selectedPlan').inner_text().startswith(l('#policyTable tbody button').nth(i).inner_text())
                counts['切换方案']+=1
            click('[data-change="plan"][data-val="临价"]')
            assert '量价同向补报' in l('#selectedPlan').inner_text()
            l('#policyCards').scroll_into_view_if_needed();snap('量价同向补报')
            for v in ('OKX','Binance'):
                choose('venue',v)
                for s in range(5):
                    choose('shift',s)
                    for period in ('长期','前推','近期'):
                        choose('period',period)
                        for row in export('methodsCSV'):
                            if row['方案'] in ('EP1L','SB1'):continue
                            ref=clock[v,str(s),period,'全部',row['方案']]
                            for field in ('满期','顺向','命中','正式点','提前覆盖','总提前分','共同正式','早10分且顺','丢失原覆盖','L抢先','E抢先'):
                                assert row[field]==ref[field],(row,ref)
                                counts['时钟字段']+=1
            for group in ('BTC','ETH','一卖','二买','类二卖','三类'):
                choose('subset',group)
                assert l('#planCI .empty').count()==1
            viewport(375);snap('窄屏方案')
            click('#reset');click('[data-tab="0"]')
            assert not errors
            links=l('a').evaluate_all("xs=>xs.map(x=>x.getAttribute('href'))")
            assert len(links)>=9
            dump(out/'稳定性离线验收.json',dict(页面=digest(page),验收=dict(counts),错误=errors,页内链接=links))
            print('STABLE_UI_PASS',counts)
        except Exception:
            print(errors,counts);snap('排查')
            raise
        finally:b.close()


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('job','page','out'):p.add_argument(k,type=Path)
    run(**vars(p.parse_args()))
