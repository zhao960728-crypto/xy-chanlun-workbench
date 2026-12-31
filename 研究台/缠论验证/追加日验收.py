"""对本轮只含一个完整追加日的双币回放逐帧核验。"""
import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

args=argparse.ArgumentParser(description=__doc__)
args.add_argument('html',type=Path)
args.add_argument('--screens',type=Path)
cli=args.parse_args()
if not __debug__:
    raise RuntimeError('请启用 Python 断言')
if cli.screens:
    cli.screens.mkdir(parents=True,exist_ok=False)
url=cli.html.resolve().as_uri()
with sync_playwright() as engine:
    browser=engine.chromium.launch(headless=True)
    doc=browser.new_page(viewport={'width':1380,'height':970})
    doc.set_default_timeout(8000)
    err=[]
    doc.on('pageerror',lambda e:err.append(str(e)))
    doc.on('request',lambda e:err.append('出网 '+e.url[:99]) if not e.url.startswith('file:') else None)
    def snap(name):
        if cli.screens:
            doc.screenshot(path=cli.screens/(name+'.png'),full_page=True)
    def mark():return int(doc.locator('#cursor').input_value())
    def goto(i):
        doc.goto(url+'#q'+str(i))
        doc.reload()
        assert not err,err
    def layout(w,h):
        doc.set_viewport_size(dict(width=w,height=h))
        doc.wait_for_timeout(90)
        assert doc.evaluate("""() => {
          const a=[document.body,...document.querySelectorAll('.chart,.control,.panel,.table,td,.tiles,.buttons')]
          return a.every(e=>e.clientWidth+1>=e.scrollWidth)
        }"""),w
    try:
        goto(1)
        assert doc.locator('#stamp').inner_text()=='12/26 14:35'
        assert doc.locator('#issued').inner_text()=='1'
        snap('首个快验')
        labels=doc.evaluate("cues")
        assert len(labels)==4 and labels[0]==mark()
        doc.click('#right')
        assert doc.locator('#hits').inner_text()=='1 / 1'
        assert doc.locator('#price').inner_text()=='—'
        snap('首次确认')
        doc.click('#left')
        assert doc.locator('#hits').inner_text()=='0 / 1'
        doc.click('#home')
        assert mark()==0 and doc.locator('#issued').inner_text()=='0'
        for i in range(4):
            doc.click('#next')
            assert mark()==labels[i]
        doc.click('#prev')
        assert mark()==labels[2]
        doc.keyboard.press('ArrowRight')
        assert mark()==labels[2]+1
        doc.keyboard.press('ArrowLeft')
        assert mark()==labels[2]
        doc.click('#last')
        assert mark()==253
        assert doc.locator('#hits').inner_text()=='4 / 4'
        assert doc.locator('#price').inner_text()=='2 / 4'
        assert doc.locator('#mature').inner_text()=='2 / 4'
        assert '-1.32 bp' in doc.locator('#mean').inner_text()
        assert doc.locator('#lines tr').count()==10
        snap('全部揭晓')
        doc.click('#only')
        assert doc.locator('#lines tr').count()==4
        for w,h in [(1440,860),(1130,750),(1000,810),(855,730),(768,680),(740,720),(715,650),(480,810),(390,822),(360,760),(320,640)]:
            layout(w,h)
            if w==390:snap('窄屏')
        layout(1280,860)
        doc.locator('#lines button').last.click()
        assert mark()==labels[0] and doc.locator('#hits').inner_text()=='0 / 1'
        doc.click('#all')
        doc.select_option('#speed','210')
        doc.click('#play')
        expect(doc.locator('#cursor')).not_to_have_value(str(labels[0]))
        doc.click('#play')
        assert mark()>labels[0]
        for i in range(1,5):
            goto(i)
            assert mark()==labels[i-1]
        print('CONTROLS_OK',labels,flush=True)
        stats=doc.evaluate("""() => {
          const seen={frames:0,displays:0,checks:0}
          const image=()=>['BTC','ETH'].map(c=>$('chart'+c).toDataURL()).join('~')
          const numbers=(a,n)=>n?a+' / '+n:'—'
          for(let i=0;i<=253;i++){
            seek(i)
            const time=log.start+i*300000
            const rows=log.signals.filter(r=>r.at<=time).reverse()
            const out=Array.from(document.querySelectorAll('#lines tr'))
            if(rows.length && out.length!==rows.length)throw Error('行数')
            const quick=rows.filter(r=>r.quick)
            const hits=quick.filter(r=>r.result && r.result.at<=time && r.result.status==='原极值确认')
            if($('hits').textContent!==numbers(hits.length,quick.length))throw Error('提前确认')
            for(const [k,n] of [['price',6],['mature',48]]){
              const a=quick.filter(r=>r.at+300000*n<=time)
              if($(k).textContent!==numbers(a.filter(r=>r.path.move>0).length,a.length))throw Error('快验分母')
            }
            for(const [j,row] of rows.entries()){
              const e=out[j].cells,age=(time-row.at)/300000
              if(+e[0].querySelector('button').dataset.i>i)throw Error('未来跳转')
              if(e[5].textContent!==(age===0?'待次根':px(row.path.entry,row.coin)))throw Error('次开提前')
              const status=e[4].innerText
              if(row.formal!==status.includes('当根确认'))throw Error('两层混写')
              if(!row.formal && (status.includes('已确认')!==(row.result.at<=time)))throw Error('确认提前')
              if(e[6].textContent!==(age<6?'还需 '+(6-age)+' 根':bp(row.path.move)))throw Error('方向价格提前')
              if((age>=48)!==(e[7].innerText==='满 48 根'))throw Error('满期提前')
              seen.displays++
            }
            if(i%12===0 || cues.some(k=>[0,1,5,6,48].includes(i-k))){
              const a=image(),txt=document.body.innerText
              const bs=log.bars
              log.bars=Object.fromEntries(Object.entries(bs).map(([coin,bars])=>[coin,bars.map(b=>b[0]>time?[b[0],...b.slice(1).map(x=>x*10)]:b)]))
              const original=log.signals
              log.signals=original.filter(r=>r.at<=time).map(r=>({...r,path:r.path?.at<=time?r.path:null,result:r.result?.at<=time?r.result:null}))
              repaint()
              if(a!==image()||txt!==document.body.innerText)throw Error('有未来数据进入视野 '+i)
              log.bars=bs;log.signals=original
              seen.checks++
            }
            seen.frames++
          }
          return seen
        }""")
        assert stats['frames']==254 and not err,(stats,err)
        print(stats,'TWO_MARKETS_CLOCK_OK')
    finally:
        browser.close()
