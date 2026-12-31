"""逐条核对三个临收方案的全库导出并在断网浏览器逐分截断回放。"""
from __future__ import annotations
import argparse,csv,io
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
from playwright.sync_api import sync_playwright
from 量价核算 import read_csv,zipped,digest,dump,VENUES
from 量价底稿 import COINS

def ts(t):return datetime.fromtimestamp(int(t)/1000,timezone.utc).strftime('%Y-%m-%d %H:%M')
def pct(n,d):return f'{100*int(n)/int(d):,.2f}%'
def eur(x):return f'{float(x):,.2f}'


def run(job,page,out,flow=None):
    out.mkdir(exist_ok=False,parents=True)
    cnt=Counter();issues=[];samples=[]
    clocks={(x['平台'],x['偏移'],x['分期'],x['方案']):x for x in
            read_csv(job/'lastminute/回放/combined/各时距.csv') if x['方案'] in ('Q','L逐分','L4')}
    native=job/'l4-release/closefull/完整'
    flow=(flow or job/'version-f/closefull')/'完整'
    clocks.update({(x['平台'],x['偏移'],x['分期'],x['方案']):x for x in
        read_csv(job/'aheadperf/时距.csv') if x['方案']=='临价' and x['分组']=='全部'})
    with sync_playwright() as pw:
        br=pw.chromium.launch(headless=True)
        a=br.new_page(viewport=dict(width=1440,height=1010),offline=True,accept_downloads=True)
        a.on('request',lambda r:issues.append('外链') if not r.url.startswith(('file:','blob:','data:')) else None)
        a.on('console',lambda c:issues.append(c.text) if c.type=='error' else None)
        a.on('pageerror',lambda e:issues.append(str(e)))
        l=a.locator
        def ready():
            a.wait_for_selector('body[data-ready=true]',timeout=10000)
            assert not issues,issues
        def choose(k,x):
            if l('#'+k).input_value()!=str(x):
                l('#'+k).select_option(str(x))
                ready()
                assert l('#'+k).input_value()==str(x)
        def snap(name):a.screenshot(path=out/(name+'.png'))
        def width():
            assert a.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1')
            cnt['视口']+=1
        def download():
            with a.expect_download() as d:l('#csv').click()
            raw=d.value.path().read_bytes()
            assert raw.startswith(b'\xef\xbb\xbf')
            data=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            assert data and len(data[0])==37 and not any(b in raw for b in (b'NaN',b'undefined',b'Infinity'))
            cnt['CSV批次']+=1;cnt['CSV行数']+=len(data)
            return data
        def cursor(r,m):
            if m in [0,30,35,240]:l(f'[data-minute="{m}"]').first.click()
            else:l('#run').evaluate('(el,k)=>{el.value=k;el.dispatchEvent(new Event("input"))}',m)
            assert l('#bars g').count()==6+min(m,35)
            end=int(r['发报UTC毫秒'])+60000*m
            assert ts(end) in l('#label').inner_text()
            titles=l('#bars g title').all_text_contents()
            assert titles[-1].startswith(ts(min(end,int(r['发报UTC毫秒'])+35*60000)))
            assert all(' · 量 ' in v for v in titles)
            assert '前 20 桶同期均量' in l('#lastBar').inner_text()
            v=l('#result div>b').all_text_contents()
            assert len(v)==7,v
            if r['量价同向入选']:
                assert l('[data-included]').get_attribute('data-included')==r['量价同向入选']
            else:assert not l('[data-included]').count()
            done=int(r['处置UTC毫秒'])<=end
            assert (r['处置'] in v[0])==done and ('待确认' in v[0])!=done,(m,v,r)
            assert v[1]==(eur(r['次开']) if m else '待下一分收盘')
            assert v[3]==(eur(r['第30分收']) if m>=30 else '尚未到达')
            for j,field,limit in ((4,'30分顺向',30),(5,'迟两分等长顺向',32),(6,'迟五分等长顺向',35)):
                assert v[j]==(['未顺向','顺向'][int(r[field])] if m>=limit else '尚未到达')
            cnt['逐分截断']+=1
        try:
            a.goto(page.resolve().as_uri());ready();snap('补报对照')
            for w in (320,375,448,600,820,961,1100,1340):
                a.set_viewport_size(dict(width=w,height=970));width()
            l('#lens').scroll_into_view_if_needed()
            for k in ('delta','old','trial','extra','turn','ext','formal'):
                choose('focus',k)
                assert l('#heat td[title]').count()==55 and l('#heat .focus').count()==1
                cnt['热图']+=1
            choose('focus','turn');snap('取价变动')
            for k,v in (('kind',4),('shift',2),('period','近期')):
                l(f'[data-go="{k}/{v}"] button').click();ready()
                assert l('#'+k).input_value()==str(v)
            choose('c',0);choose('side',-1);choose('plan',4);width()
            l('#reset').click();ready()
            assert l('#kind').input_value()=='0' and l('#plan').input_value()=='2'
            l('#playBtn').click();assert l('#count').inner_text().endswith('/ 161')
            l('#next').click();assert l('#cases button').first.get_attribute('data-index')=='18'
            l('#cases button').first.click();l('#prev').click();l('#cases button').first.click()
            a.keyboard.press('ArrowRight');assert l('#bars g').count()==7
            a.keyboard.press('ArrowLeft');assert l('#bars g').count()==6
            l('#search').fill('no-such-signal')
            assert l('#csv').is_disabled() and l('#random').is_disabled() and l('#cases button').count()==0
            l('#search').fill('跟随类二卖')
            assert all('跟随类二卖' in x for x in l('#cases button').all_text_contents())
            l('#search').fill('2026-08-22 04:17');assert l('#cases button').count()==1
            l('#random').click()
            for w in (320,390,535,760,980,1101,1440):
                a.set_viewport_size(dict(width=w,height=1030));width()
            l('[data-minute="30"]').click();snap('分钟量价')
            l('#overviewBtn').click()
            used=set()
            for venue in VENUES:
                choose('venue',venue)
                for shift in range(5):
                    choose('shift',shift)
                    pool=[x for symbol in COINS for x in zipped(native/venue/f'{shift}-{symbol}.csv.gz') if x['used']]
                    readings={(symbol,d['key']):d for symbol in COINS for d in zipped(flow/venue/f'{shift}-{symbol}-flow.csv.gz') if d['shift']}
                    for x in pool:x['flow']=readings.get((x['id'][:3],x['key']),{}).get('include','0')
                    for plan,name,field in ((2,'L逐分','trial'),(4,'L4','last'),(32,'临价','flow')):
                        choose('plan',plan)
                        for period in ('前推','近期','长期'):
                            choose('period',period)
                            s=clocks[venue,str(shift),period,name]
                            cards=l('#stats .stat>b').all_text_contents()
                            assert cards==[pct(s['顺向'],s['满期']),pct(s['命中'],s['满期']),pct(s['提前覆盖'],s['正式点']),eur(s['全体平均早分钟'])+' 分钟'],(cards,s)
                            assert '95%' in l('#ci').inner_text()
                            cnt['双所三方案']+=1
                        choose('period','全库');l('#playBtn').click()
                        expected={(x['id'],x['follow'],x['at']):x for x in pool if x[field]=='1'}
                        records=download()
                        for r in records:
                            k=(r['编号'],r['跟随层'],r['发报UTC毫秒'])
                            used.add((venue,shift,*k))
                            x=expected.pop(k)
                            assert r['平台']==venue and r['偏移分']==str(shift)
                            assert r['补报方案']=={2:'逐分试报',4:'仅余一分钟',32:'量价同向'}[plan]
                            d=readings.get((x['id'][:3],x['key']))
                            if d:
                                assert r['量价同向入选']==d['include']
                                for key,col in [('实际起点分','shift'),('方向读数','score'),('训练条数','samples'),('训练首条UTC毫秒','first'),
                                    ('训练末条UTC毫秒','last'),('15分强度','m15'),('60分强度','m60'),('240分强度','m240'),
                                    ('五分钟量比','volume'),('半小时量比','recent'),('三小时效率','slow')]:
                                    assert float(r[key])==float(d[col]) if d[col] else not r[key]
                                cnt['含量价判定']+=1
                            else:assert not r['量价同向入选'] and not r['方向读数']
                            assert r['币']==x['id'][:3] and r['已收分钟']==x['used']
                            assert r['版本']==x['version'] and r['主钟UTC毫秒']==x['mainAt']
                            assert r['极值UTC毫秒']==x['extreme'] and float(r['极值价'])==float(x['price'])
                            assert r['处置']==x['status'] and r['处置UTC毫秒']==x['end']
                            assert r['命中提前分钟']==(str((int(x['end'])-int(x['at']))//60000) if x['status']=='原极值确认' else '')
                            for j,t in (('次开','entry'),('第30分收','finish'),('发报收盘','close')):
                                assert float(r[j])==float(x[t])
                            for j,t in (('同长度量比','volumeRatio'),('距极值ATR','distance'),('边界余量ATR','margin')):
                                assert abs(float(r[j])-float(x[t]))<.0000051
                            assert int(r['30分顺向'])==int((float(x['finish'])-float(x['entry']))*int(x['side'])>0)
                        assert not expected
                        if shift==0 or plan in (2,32):
                            subset=[records[0]]
                            fail=next((x for x in records if x['处置']!='原极值确认'),None)
                            if fail:subset.append(fail)
                            for z in subset:
                                l('#search').fill(z['编号'])
                                matches=l('#cases button').all_text_contents()
                                which=next(i for i,f in enumerate(matches) if f.startswith(ts(z['发报UTC毫秒'])))
                                l('#cases button').nth(which).click()
                                lead=(int(z['处置UTC毫秒'])-int(z['发报UTC毫秒']))//60000
                                for m in sorted(set([0,1,5,29,30,31,32,34,35,240]+([lead-1,lead] if lead<=35 else []))):
                                    cursor(z,m)
                                cursor(z,0)
                                samples.append([venue,shift,plan,z['编号'],z['发报UTC毫秒'],z['处置']])
                        l('#overviewBtn').click()
            cnt['独立补报']=len(used)
            assert len(used)==4632 and cnt['CSV行数']==7414 and cnt['含量价判定']==6229 and not issues,(cnt,issues)
            dump(out/'临收离线验收.json',dict(页面=digest(page),样本=samples,检查=dict(cnt),错误=issues))
            print('CLOSE_OFFLINE_PASS',cnt)
        except Exception:
            print(issues,cnt)
            snap('排查')
            raise
        finally:br.close()


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('job','page','out'):cli.add_argument(name,type=Path)
    cli.add_argument('--flow',type=Path)
    run(**vars(cli.parse_args()))
