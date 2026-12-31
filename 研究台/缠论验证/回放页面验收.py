"""离线逐根回放页的端到端检验。默认不写入文件。"""
import argparse
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

cli=argparse.ArgumentParser(description=__doc__)
cli.add_argument('report',type=Path,help='打开方向核验.html')
cli.add_argument('--screens',type=Path,help='可选的全新截图目录')
args=cli.parse_args()
doc=args.report.resolve(strict=True)
if not __debug__:
    raise RuntimeError('请启用 Python 断言')
if args.screens:
    args.screens.mkdir(parents=True,exist_ok=False)
errors=[]
with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1000})
    page.set_default_timeout(20000)
    page.on('console',lambda c:errors.append(c.text) if c.type=='error' else None)
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('request',lambda r:errors.append(r.url) if r.url.startswith('http') else None)
    page.goto(doc.as_uri())
    l=page.locator;click=page.click
    def snap(name):
        if args.screens:
            page.screenshot(path=args.screens/(name+'.png'),full_page=True)
    def wait():
        page.wait_for_function('!!active && !document.getElementById("scene").hidden')
        assert not errors,errors
    def view(w,h):
        page.set_viewport_size(dict(width=w,height=h));page.wait_for_timeout(30)
        assert page.evaluate('() => document.body.scrollWidth<=document.documentElement.clientWidth+1'),(w,h)
    try:
        assert '52.80%' in l('#kpis').inner_text() and '537 / 1034' in l('#levels').inner_text()
        assert '350 / 722' in l('#branches').inner_text() and '1058 / 2256' in l('#branches').inner_text()
        assert '429 / 809' in l('#fixed').inner_text() and '597 / 1161' in l('#fixed').inner_text()
        snap('report-pc')
        click('#latest')
        assert '44.96%' in l('#kpis').inner_text()
        assert '70 / 107' in l('#branches').inner_text() and '154 / 371' in l('#branches').inner_text()
        l('#branches').scroll_into_view_if_needed()
        snap('branch-groups')
        assert '67 / 115' in l('#fixed').inner_text() and '104 / 181' in l('#fixed').inner_text()
        click('#december')
        assert '28.57%' in l('#kpis').inner_text()
        assert '10 / 16' in l('#fixed').inner_text() and '均值为负' in l('#fixedNote').inner_text()
        page.select_option('#source','币安十二月')
        assert '23.08%' in l('#kpis').inner_text()
        assert '21 / 34' in l('#branches').inner_text()
        assert '9 / 20' in l('#fixed').inner_text()
        for w,h in [(1440,920),(990,690),(850,710),(710,670),(480,780),(390,880),(320,640)]:
            view(w,h)
            if w==390:snap('report-small')
        view(1400,945)
        click('[data-stage=watch]');wait()
        counts=page.evaluate("""async()=>{
          const seen={groups:0,checks:0,frames:0,rec:0,withdrawn:0,revised:0}
          for (const [src,key] of Object.entries(DB)){
            $('source').value=src; phases()
            for(const scope of Object.keys(key.meta)){
              $('period').value=scope
              $('group').value='全部'
              $('layer').value='watch'
              await load()
              if(!active)throw Error('缺少案例 '+src+scope)
              seen.rec+=cases.length
              const visible=()=>document.getElementById('checks').innerText
              const ids=new Set([0,cases.length-1,cases.findIndex(r=>r.result==='撤销'),cases.findIndex(r=>r.originVersion!==r.version)])
              for(const ix of ids){
                if(ix<0)continue
                pick(ix)
                const r=active
                if(near.some(p=>!range().some(([a,b])=>a<=p.at&&p.at<=b-48*W)))throw Error("关联超出当前区间")
                if(r.result==='撤销')seen.withdrawn++
                if(r.originVersion!==r.version)seen.revised++
                if(visible().includes('原极值确认') || visible().includes('撤销'))throw Error('发报提前')
                const first=$('candles').toDataURL()
                for(const n of [0,1,5,6,47,48,0]){
                  step(n)
                  const v=visible()
                  if(v.includes('尚未揭晓')!==(n<6) || v.includes('等待下根')!==(n===0) ||
                    v.includes('已满 48 根')!==(n===48) || v.includes(r.result)!==(r.resolved<=r.at+n*W))throw Error([src,scope,n,r.id,v])
                  seen.frames++
                }
                if(first!==$('candles').toDataURL())throw Error('退回画面不一致')
                const prior=series
                series=prior.map((b,i)=>i>20?b.map(x=>x*10):b)
                step(0)
                if(first!==$('candles').toDataURL())throw Error('后续价格进入初始缩放')
                series=prior
              }
              for(const stage of Object.keys(allStages)){
                $('layer').value=stage
                for(const group of Object.keys(key.meta[scope].table)){
                  $('group').value=group
                  await load()
                  seen.groups++
                  if(cases.length!==selected()[stage].提示 || (!active && cases.length))throw Error('分组数不符 '+[src,scope,stage,group])
                  if(!cases.length)continue
                  if(stage==='quickExt' || stage==='quickTurn'){
                    const row=selected()[stage], lead=[]
                    let hits=0,move=0
                    for(const m of cases){
                      if(m.origin!==m.at || !m.layers.includes('quick') || m.extension!==(stage==='quickExt'))
                        throw Error("分支必须取快验首报")
                      const entry=m.bars.slice(0,85).reduce((a,b)=>a+b,0)
                      const end=m.bars.slice(0,108).reduce((a,b)=>a+b,0)
                      const dx=(end-entry)/entry*m.side
                      hits+=dx>0
                      move+=dx*1e4
                      if(m.result==='原极值确认')lead.push((m.resolved-m.at)/W)
                    }
                    lead.sort((a,b)=>a-b)
                    const med=lead.length?(lead[Math.floor((lead.length-1)/2)]+lead[Math.floor(lead.length/2)])/2:null
                    if(lead.length!==row.结构命中 || med!==row.命中早P50 || hits!==row.六根顺向数 ||
                       Math.abs(move/cases.length-row.均值bp)>.000051)throw Error("首报提前、确认或价格错误")
                  }
                  if(stage.endsWith('52')){
                    const row=selected()[stage]
                    let hits=0,move=0
                    for(const m of cases){
                      if(!m.split || !m.layers.includes('formal'))throw Error("双段必须在正式确认")
                      if(stage==='both52' && !(m.split.earlier>0&&m.split.later>0))throw Error("分段方向错误")
                      if(stage==='annual52' && !(m.split.annual>0))throw Error("全年方向错误")
                      const entry=m.bars.slice(0,85).reduce((a,b)=>a+b,0)
                      const end=m.bars.slice(0,108).reduce((a,b)=>a+b,0)
                      const dx=(end/entry-1)*m.side
                      hits+=dx>0
                      move+=dx*1e4
                    }
                    if(hits!==row.六根顺向数 || Math.abs(move/cases.length-row.均值bp)>.000051)throw Error("双段顺向或均值错误")
                  }
                  const r=active,price6=(series[26][3]/series[21][0]-1)*r.side*10000
                  step(6)
                  if(!visible().includes(signed(price6)+' bp'))throw Error('卖买方向读取异常')
                  if(visible().includes('已正式确认')!==r.layers.includes('formal'))throw Error('正式与预判')
                  step(0)
                  if(!visible().includes('尚未揭晓'))throw Error('退回仍然有路径')
                  seen.checks++
                }
              }
            }
          }
          return seen
        }""")
        print(counts,flush=True)
        assert counts['withdrawn']>0 and counts['revised']>0
        assert counts['groups'] == 22*13*11
        # 连续切换大区间再返回汇总，较慢的异步解压不能改写当前时点。
        page.evaluate("""async()=>{
          const first = openExample('d')
          const next = openExample('a')
          change(false)
          await Promise.all([first,next])
          if (active || cases.length || replay) throw Error("切换后旧状态仍在")
          await openExample('c')
          if (active?.at!==1796826600000 || frame!==0) throw Error("切换到新样本失败")
        }""")
        page.select_option('#layer','watch')
        page.select_option('#group','全部')
        wait()
        page.keyboard.press('Escape')
        click('#end');assert '已满 48 根' in l('#checks').inner_text()
        click('#reset');assert '等待下根' in l('#checks').inner_text()
        page.select_option('#speed','160')
        click('#run')
        expect(l('#cursor')).not_to_have_value('0')
        click('#run')
        assert int(l('#cursor').input_value())>=1
        click('#reset');page.keyboard.press('ArrowRight');assert l('#cursor').input_value()=='1'
        click('#next');assert l('#cursor').input_value()=='0'
        click('#prev');click('#random')
        for w,h in [(850,650),(715,550),(390,822),(320,600)]:
            view(w,h)
        view(1350,930)
        page.select_option('#source','OKX仓库');page.select_option('#period','仓库已见末段')
        page.select_option('#layer','watch'); wait()
        page.evaluate("pick(cases.findIndex(r=>r.at===1798038900000))")
        assert page.evaluate("active.at")==1798038900000
        snap('withdraw0')
        click('#forward');assert '撤销' in l('#checks').inner_text()
        snap('withdraw1')
        click('#six');assert '-19.24 bp' in l('#checks').inner_text()
        snap('withdraw6')
        for key,at in [('a',1798038900000),('b',1797865200000),('c',1796826600000),('d',1751379900000)]:
            click('#sumtab')
            click(f'[data-example="{key}"]')
            page.wait_for_function("at=>active?.at===at",arg=at)
            assert page.evaluate("frame")==0
            assert '尚未揭晓' in l('#checks').inner_text()
            assert page.evaluate("near.filter(p=>p.at<=active.at).length") == l('[data-related]').count()
            if key=='a':
                assert '撤销' not in l('#chronicle').inner_text() and '撤销' not in l('#checks').inner_text()
                click('#forward')
                assert '撤销' in l('#checks').inner_text()
            if key=='b':
                assert '快验' in l('#chronicle').inner_text()
                assert '双段同向' in l('#chronicle').inner_text()
                assert '前 26 周' in l('#evidence').text_content()
                snap('formal-chain')
                l('[data-related]').first.click()
                page.wait_for_function("active.at===1797864300000")
                assert '正式同向' not in l('#chronicle').inner_text() and '已正式确认' not in l('#checks').inner_text()
                assert '双段同向' not in l('#chronicle').inner_text()
                assert l('[data-related]').count()==1
                click('#six')
                assert '正式同向' in l('#chronicle').inner_text()
                click('#reset')
                assert '正式同向' not in l('#chronicle').inner_text()
            if key=='d': assert '换版' in l('#checks').inner_text()
        page.goto(doc.as_uri()+'#c')
        page.reload();page.wait_for_function("active?.at===1796826600000")
        assert not errors,errors
        print('OFFLINE_TEST_OK four examples and release timing',flush=True)
    except Exception:
        print(errors,flush=True);snap('report-err');raise
    finally:
        browser.close()
