"""从 CSV 与实时 DOM 分别核对离线总览。联动只在本地浏览，浏览器断网运行。"""
from __future__ import annotations
import argparse,json
from pathlib import Path
from playwright.sync_api import sync_playwright
from 分型样本 import digest,read_csv,dump

TABLE=r"""v=>{
 selectVenue(v)
 let n=0,j=0,links=0
 const ok=(v,m)=>{if(!v)throw Error(m)}
 function match(cell,wins,total){
  ok(cell.querySelector('small').textContent===wins+' / '+total,'分子与分母')
  ok(cell.querySelector('b').textContent===(total?(wins*100/total).toFixed(2)+'%':'—'),'比例')
 }
 const tags=['q','d','r','e','f']
 for(const [k,plans] of Object.entries(D.clocks)){
  const [v0,t,b,s]=k.split('/')
  if(v0!==v)continue
  $('window').value=t;$('kind').value=b;$('regime').value=s
  plan=n%5;compare()
  const rows=[...$('table').tBodies[0].rows]
  ok(rows.length===5&&rows[plan].classList.contains('chosen'),'方案行')
  for(const [i,p] of D.plans.entries()){
   const r=plans[p],z=rows[i].cells
   ok(z.length===9,'栏数')
   match(z[1],r[1],r[0]);match(z[3],r[2],r[0]);match(z[4],r[3],r[4])
   match(z[7],r[7],r[0]);match(z[8],r[8],r[0])
   for(const id of [5,6])ok(z[id].textContent===(r[id]===null?'—':r[id].toFixed(2)+' 分'),'提前和等待')
   j++
  }
  const query=new URLSearchParams($('replay').hash.slice(1))
  ok(query.get('venue')===v&&query.get('plan')===tags[plan]&&query.get('window')===t,'筛选跳转')
  if(s!=='全部')ok(query.get('state')===s,'行情跳转')
  if(b!=='全部')ok((query.get('kind').replace(/^([一二三])类$/,'$1')+(query.get('side')==='1'?'买':'卖'))===b,'点型跳转')
  const tiles=$('matrix').querySelectorAll('button')
  ok(tiles.length===24,'行情格')
  for(const tile of tiles){
   const gid=[v,t,tile.dataset.kind,tile.dataset.s].join('/')
   const r=D.clocks[gid][D.plans[plan]],q=D.clocks[gid]['原快验']
   const rate=r[0]&&q[0]?r[1]*100/r[0]-(plan?q[1]*100/q[0]:0):null
   const shown=tile.querySelector('b').textContent
   ok(rate===null?shown==='—':Math.abs(parseFloat(shown)-rate)<.05001,'格差值')
   ok(tile.classList.contains('thin')===(Math.min(q[0],r[0])<30),'不足 30')
  }
  ok(!/undefined|NaN|Infinity/.test($('analysis').textContent),'异常值')
  const cards=$('offsets').querySelectorAll('article')
  const active=D.plans[plan]
  ok(cards.length===5,'五起点')
  for(const [i,r] of [plans[active],...D.shifted[k][active]].entries()){
   const c=cards[i],rate=(a,b)=>b?(100*a/b).toFixed(2)+'%':'—'
   ok(c.querySelector('b').textContent===rate(r[1],r[0]),'错开率')
   ok(c.querySelector('small').textContent.startsWith(r[1]+' / '+r[0]+' 顺向'),'错开量')
   const q=i?D.shifted[k]['原快验'][i-1]:plans['原快验']
   const d=r[0]&&q[0]?100*r[1]/r[0]-100*q[1]/q[0]:null
   ok(c.querySelector('.vs').textContent===(plan?(d===null?'—':(d>0?'+':'')+d.toFixed(2)):''),'错开差')
   ok(c.querySelectorAll('small')[1].textContent==='确认 '+rate(r[2],r[0])+'　覆盖 '+rate(r[3],r[4]),'错开确认和覆盖')
  }
  for(const [j,duration] of D.leadMinutes.entries()){
   $('leadMin').value=duration; $('leadMin').onchange()
   const leads=[...$('leadBars').children]
   ok(leads.length===5&&leads[plan].getAttribute('aria-pressed')==='true','覆盖时长方案')
   for(const [i,p] of D.plans.entries()){
    const r=D.leads[k][p],e=leads[i]
    ok(e.querySelector('small').textContent===r[j+2]+' / '+r[0],'提前分母')
    ok(e.querySelector('b').textContent===(r[0]?(100*r[j+2]/r[0]).toFixed(2)+'%':'—'),'提前比例')
    const bars=e.querySelectorAll('i')
    ok(bars.length===2&&Math.abs([...bars].reduce((s,b)=>s+parseFloat(b.style.width),0)-(r[0]?100*r[1]/r[0]:0))<.002,'提前长度')
   }
  }
  ok(!/undefined|NaN|Infinity/.test($('analysis').textContent),'提前值异常')
  const sum=D.combined[k][active]
  ok($('completed').textContent.includes(sum[7]+' / '+sum[6]+' · '),'补位顺向')
  ok($('completed').textContent.includes(sum[3]+' / '+sum[2]+' · '),'仅正式')
  $('leadMode').value='joint'
  for(const [j,m] of D.leadMinutes.entries()){
   $('leadMin').value=m; $('leadMode').onchange()
   const bar=[...$('leadBars').children]
   ok(bar.length===5&&bar[plan].getAttribute('aria-pressed')==='true','提前且顺向选择')
   for(const [i,name] of D.plans.entries()){
    const a=D.ontime[k][name],at=1+j*3,n=a[0],b=bar[i],shown=x=>n?(100*x/n).toFixed(2)+'%':'—'
    ok(b.querySelector('small').textContent===a[at+1]+' / '+n,'共同正式分母')
    ok(b.querySelector('b').textContent===shown(a[at+1]),'两项同时比例')
    ok(b.querySelectorAll('small')[1].textContent==='迟 2 分等长 '+shown(a[at+2]),'迟两分仍达标')
    const strips=b.querySelectorAll('i')
    ok(strips.length===2&&Math.abs(parseFloat(strips[0].style.width)-(n?100*a[at+1]/n:0))<.002,'同时比例条')
    ok(Math.abs(parseFloat(strips[1].style.width)-(n?100*(a[at]-a[at+1])/n:0))<.002,'提前未顺向条')
   }
   ok(!/undefined|NaN|Infinity/.test($('analysis').textContent),'共同正式值异常')
  }
  $('leadMode').value='lead';$('leadMode').onchange()
  n++;links++
 }
 let allrows=0
 for(const m of ['W3','上限15分','W2']){
  $('trial').value=m;$('trial').onchange()
  const soon=$('sooner').tBodies[0].rows
  ok(soon.length===4&&soon[3].cells[0].textContent==='近期'&&soon[0].cells[0].textContent===(m==='W3'?'2023起':'长期'),'提前表')
  for(const row of soon){
   const t=row.cells[0].textContent
   const c=D.trials[v+'/'+t+'/收盘越界'],r=m==='W2'?D.study[v+'/'+t]:D.trials[v+'/'+t+'/'+m]
   match(row.cells[1],c[1],c[0]);match(row.cells[2],r[1],r[0]);match(row.cells[6],r[2],r[0]);match(row.cells[7],r[3],r[4])
   ok(row.cells[4].textContent===r[6].toFixed(2)+' 分','试验等待')
   allrows++
  }
 }
 return {组:n,方案:j,格:n*24,筛选链接:links,错开卡:n*5,提前表:allrows,提前条:n*25,同时达标条:n*25,全提示组:n}
}"""
CURVE=r"""v=>{
 selectVenue(v)
 const ok=(v,m)=>{if(!v)throw Error(m)}
 let n=0,shifts=0,top=0
 for(const [k,series] of Object.entries(D.shifts)){
  const [v0,t,b,p]=k.split('/')
  if(v0!==v)continue
  $('term').value=t;$('branch').value=b;$('point').value=p
  sectionOne()
  const hold=D.leads[[v,t,p,'全部'].join('/')][b]
  ok($('branchLead').textContent.includes(hold[3]+' / '+hold[0]+'（'),'分支提前至少10分钟')
  const rows=$('phase').querySelectorAll('.phaseRow')
  for(const [i,e] of series.entries()){
   ok(rows[i].querySelector('small').textContent===e[1]+' / '+e[0]+' 次','偏移数')
   ok(rows[i].querySelector('b').textContent===(e[0]?(100*e[1]/e[0]).toFixed(2)+'%':'—'),'偏移比例')
   shifts++
  }
  const query=new URLSearchParams($('look').hash.slice(1))
  ok(query.get('venue')===v&&query.get('window')===t&&query.get('branch')===b&&query.get('plan')==='q','分支跳转')
  for(const el of $('byTerm').children){
   const a=D.shifts[[v,el.dataset.t,b,p].join('/')][0]
   ok(el.querySelector('small').textContent===a[1]+' / '+a[0]+' 次','分期数')
   top++
  }
  for(const [j,m] of D.minutes.entries()){
   $('horizon').value=m;plot()
   const raw=D.paths[k]
   const terms=$('summary').querySelectorAll('b')
   for(let i=0;i<3;i++){
    const s=terms[i].textContent
    if(series[0][0])ok(s===(raw[j][i]*100/series[0][0]).toFixed(2)+'%','同向和价格差')
    else ok(s==='—','空组')
   }
   ok($('trajectory').querySelectorAll('circle').length===(series[0][0]?39:0),'图点数')
   ok(!/NaN|Infinity|undefined/.test($('trajectory').innerHTML),'坐标')
   n++
  }
 }
 return {观测点:n,起点:shifts,历史分格:top}
}"""


def run(job,target,dest):
    dest.mkdir(parents=True,exist_ok=False)
    errors=[];external=[]
    report={'页面字节':target.stat().st_size,'页面哈希':digest(target)}
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(viewport=dict(width=1440,height=960),offline=True)
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('request',lambda r:external.append(r.url) if not r.url.startswith('file:') else None)
        page.on('console',lambda m:errors.append(m.text[:150]) if m.type=='error' else None)
        page.set_default_timeout(24000)
        page.goto(target.resolve().as_uri())
        page.wait_for_selector('#matrix button')
        page.screenshot(path=dest/'总览.png',full_page=True)
        data=page.evaluate('D')
        assert all(digest(job/k)==v for k,v in data['sources'].items())
        n=0
        for r in read_csv(job/'compare5/分格明细.csv'):
            key='/'.join(r[k] for k in ('平台','分期','点型','行情'))
            printed=data['clocks'][key][r['方案']]
            for field,value in zip(data['fields'],printed,strict=True):
                assert (float(r[field]) if r[field] else None)==value,(key,field,value,r[field])
                n+=1
        assert n==5040*18
        report['表格字段']=n
        assert data['joint']=={'OKX':[49,37,36,35],'Binance':[50,39,38,36]}
        m=0
        for v in ('OKX','Binance'):
            for i in range(1,5):
                for r in read_csv(job/('w1'+v[0])/(str(i)+'-分格.csv')):
                    key='/'.join(r[k] for k in ('平台','分期','点型','行情'))
                    printed=data['shifted'][key][r['方案']][i-1]
                    for field,value in zip(data['fields'],printed,strict=True):
                        assert (float(r[field]) if r[field] else None)==value,(key,field,value,r[field])
                        m+=1
            for r in read_csv(job/('w2'+v[0]+'-full')/'主表.csv'):
                if r['方案']!='W2':continue
                printed=data['study'][v+'/'+r['分期']]
                for field,value in zip(data['fields'],printed,strict=True):
                    assert (float(r[field]) if r[field] else None)==value
                    m+=1
        assert m==(4*5040+28)*18
        report['错开与提前字段']=m
        l=0
        for r in read_csv(job/'leads/提前时长.csv'):
            key='/'.join(r[k] for k in ('平台','分期','点型','行情'))
            printed=data['leads'][key][r['方案']]
            for field,value in zip(data['leadFields'],printed,strict=True):
                assert (float(r[field]) if r[field] else None)==value,(key,field,value,r[field])
                l+=1
        assert l==7056*11
        report['提前时长字段']=l
        for name,field,cols in (('提前且顺向','ontime','common'),('正式补位','combined','full')):
            n=0
            for r in read_csv(job/'l2'/(name+'分格.csv')):
                if int(r['偏移分钟']):continue
                key='/'.join(r[k] for k in ('平台','分期','点型','行情'))
                actual=data[field][key][r['方案']]
                assert actual==[int(r[k]) for k in data[cols]]
                n+=len(actual)
            assert n==5040*(16 if name=='提前且顺向' else 8)
            report[name+'字段']=n
        z=0
        for src in ('w3','w4B','w4O'):
            for r in read_csv(job/src/'主表.csv'):
                if r['方案'] not in ('W3','收盘越界','上限15分') or r.get('偏移分钟','0')!='0':continue
                key='/'.join(r[k] for k in ('平台','分期','方案'))
                for field,value in zip(data['fields'],data['trials'][key],strict=True):
                    assert (float(r[field]) if r[field] else None)==value
                    z+=1
        assert z==(15+14)*2*2*18
        report['等待试验字段']=z
        for v in ('OKX','Binance'):
            report[v]=dict(**page.evaluate(TABLE,v),**page.evaluate(CURVE,v))
            print(v,report[v],flush=True)
        page.reload()
        page.wait_for_selector('#matrix button')
        report['屏宽']=[]
        for w in [320,360,390,412,525,535,536,630,765,766,850,950,951,1024,1150,1280,1440]:
            page.set_viewport_size(dict(width=w,height=880))
            page.wait_for_timeout(60)
            assert page.evaluate('document.body.scrollWidth<=innerWidth+1'),w
            assert page.evaluate('Array.from(document.querySelectorAll(".tiles button, #byTerm button, #leadBars button")).every(x=>x.scrollWidth<=x.clientWidth+1)'),w
            report['屏宽'].append(w)
            if w==390:page.screenshot(path=dest/'小屏.png',full_page=True)
            page.select_option('#leadMode','joint')
            assert page.evaluate('document.body.scrollWidth<=innerWidth+1'),w
            assert page.evaluate('Array.from(document.querySelectorAll("#leadBars button")).every(x=>x.scrollWidth<=x.clientWidth+1)'),w
            assert page.locator('#leadBars [aria-pressed=true] small').first.inner_text()=='1343 / 9976'
            if w in (1440,390):page.locator('#leadBars').locator('..').screenshot(path=dest/f'提前且顺向{w}.png')
            page.select_option('#leadMode','lead')
        assert page.locator('#leadMin').input_value()=='10'
        assert page.locator('#leadBars [aria-pressed=true] b').inner_text()=='24.68%'
        page.select_option('#leadMin','15')
        assert page.locator('#leadBars [aria-pressed=true] b').inner_text()=='7.08%'
        page.click('#leadBars [data-lead="2"]')
        assert page.locator('#table .chosen button').inner_text()=='分钟反转'
        assert page.locator('#leadBars [aria-pressed=true] b').inner_text()=='30.32%'
        page.select_option('#leadMin','10')
        page.click('#leadBars [data-lead="3"]')
        page.click('[data-venue=Binance]')
        assert page.locator('#leadBars [aria-pressed=true] b').inner_text()=='24.39%'
        page.select_option('#leadMode','joint')
        assert page.locator('#leadBars [aria-pressed=true] small').first.inner_text()=='1371 / 10031'
        page.select_option('#leadMin','5')
        assert page.locator('#leadBars [aria-pressed=true] small').first.inner_text()=='4674 / 10031'
        page.select_option('#leadMode','lead')
        page.select_option('#horizon','120')
        assert page.locator('#summary b').first.inner_text()=='46.00%'
        page.locator('#trajectory').click(position=dict(x=page.evaluate('plotX[7]'),y=100))
        assert page.locator('#horizon').input_value()=='30' and page.locator('#summary b').first.inner_text()=='78.00%'
        page.select_option('#trial','W3')
        assert page.locator('#sooner tbody tr').first.locator('td').first.inner_text()=='2023起'
        page.select_option('#trial','上限15分')
        assert '4600 / 9390' in page.locator('#sooner tbody tr').first.inner_text()
        page.click('#byTerm [data-t="2024年"]')
        assert page.locator('#term').input_value()=='2024年'
        page.select_option('#window','近期')
        page.click('#matrix [data-kind=三卖][data-s=震荡]')
        assert page.locator('#regime').input_value()=='震荡'
        page.click('#table [data-row="2"] button')
        assert page.locator('#table .chosen button').inner_text()=='分钟反转'
        page.click('#all')
        assert page.evaluate("val('kind')===val('regime')&&val('regime')==='全部'")
        page.click('#table [data-row="3"] button')
        page.select_option('#window','长期')
        page.click('#matrix [data-kind=三卖][data-s=震荡]')
        page.click('#replay')
        page.wait_for_selector('#compare tbody tr')
        assert page.evaluate("venue==='Binance'&&ref==='e'&&val('window')==='长期'&&cases.length>0&&cases.every(x=>x.state==='震荡'&&x.point==='三卖')")
        report['越界跳转']=page.evaluate('cases.length')
        page.goto(target.resolve().as_uri())
        page.click('#look')
        page.wait_for_selector('#compare tbody tr')
        assert page.evaluate("venue==='OKX'&&ref==='q'&&val('window')==='近期'&&cases.filter(x=>belongs(x.at,meta.windows['近期'],true)).length===49&&cases.every(x=>x.branch==='分型快验'&&x.point==='三卖')")
        report['分型跳转']=page.evaluate('cases.length')
        page.goto(target.resolve().as_uri()+'#timely')
        page.wait_for_selector('#leadBars button')
        assert page.locator('#leadMode').input_value()=='joint'
        assert page.locator('#leadBars [aria-pressed=true] small').first.inner_text()=='1343 / 9976'
        assert '顺向' in page.locator('#leadTitle').inner_text()
        page.select_option('#leadMode','lead')
        assert page.locator('#leadBars [aria-pressed=true] b').inner_text()=='24.68%'
        assert '顺向' not in page.locator('#leadTitle').inner_text()
        browser.close()
    assert not external and not errors,(external,errors)
    report.update(外网请求=external,页面错误=errors)
    dump(dest/'研究总览核验.json',report)
    print('PASS',report['表格字段'],len(report['屏宽']))


if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for k in ('job','target','dest'):cli.add_argument(k,type=Path)
    run(**vars(cli.parse_args()))
