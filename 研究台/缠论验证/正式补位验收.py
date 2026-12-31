"""检查六种时点的分母、分期、逐条展开和窄屏显示。只打开本地生成物。"""
import argparse
import csv
from pathlib import Path
from playwright.sync_api import sync_playwright

def check(page, items):
    tests = page.evaluate("""() => {
      const stats = [], total = {views:0, decisions:0, rows:0, panels:0}
      for (const name of ['OKX','Binance']) {
        document.getElementById(name==='OKX'?'okx':'bn').click()
        for (const win of periods) for (const slice of groups){
          $('period').value=win
          $('group').value=slice
          $('group').dispatchEvent(new Event('change'))
          if ($('modes').children.length!==6) throw Error('selectors')
          for(const button of $('modes').children){
            button.click()
            const pressed = document.querySelectorAll('#modes button[aria-pressed=true]')
            if(pressed.length!==1||pressed[0]!==button) throw Error('selection')
            const labels=[...document.querySelectorAll('#stats strong')].map(e=>e.innerText)
            const cells=[...document.querySelectorAll('#stats small')].map(e=>e.innerText)
            if(!labels.every(s=>s&&!/NaN|null|undefined/.test(s)))throw Error(labels)
            stats.push([name,win,slice,button.dataset.mode,labels,cells])
            if (!$('pager').hidden){
              const valid=active.filter(x=>x.f&&x.f!==x.c)
              for(const {f,c} of valid){
                if(f.编号!==c.编号||f.跟随!==c.跟随||f.极值开盘UTC!==c.极值开盘UTC||
                   f.原极值!==c.原极值||f.收盘UTC<=c.收盘UTC||c.处置!=='原极值确认') throw Error('pair')
              }
              total.decisions+=valid.length
              total.rows+=list.length
              if(active.length!==list.length||$('examples').childElementCount!==Math.min(8,active.length))throw Error('paging')
              total.panels++
            }
            total.views++
          }
        }
      }
      return {stats,total}
    }""")
    assert len(items)==len(tests['stats'])==len({tuple(r[:4]) for r in tests['stats']})==1512
    for name,win,group,method,labels,cells in tests['stats']:
        row=items[name,win,group,method]
        for val,k in zip(labels[:3],('顺向率','预判准确率','平均提前分钟')):
            if row[k]:
                assert abs(float(row[k])-float(val.rstrip('%').split()[0])) < .0051,(row,val,k)
            else:
                assert val=='—'
        assert float(labels[3].split()[0])==float(row['提示延迟中位'])*5
        for cell,a,b in zip(cells,['六根顺向','原极值确认','提前覆盖'],['满期总数','满期早报','全部正式']):
            if int(row[b])==0:
                assert cell=='无满期早报'
            else:
                assert cell.replace(',','').startswith(row[a]+' / '+row[b]+' '),(cell,row)
    print('CLOCKS_TABLE_OK',tests['total'])


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('page',type=Path)
    cli.add_argument('--screens',type=Path)
    args=cli.parse_args()
    if not __debug__:
        raise ValueError('请启用断言')
    if args.screens:
        args.screens.mkdir(parents=True,exist_ok=False)
    expected={}
    for name in ['分组','总表']:
        with (args.page.parent/(name+'.csv')).open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f):
                expected[row['平台'],row['分期'],row['分组'],row['方案']]=row
    errors=[]
    with sync_playwright() as e:
        browser=e.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':1360,'height':970})
        page.set_default_timeout(8000)
        page.on('pageerror',lambda x:errors.append(str(x)))
        page.on('request',lambda r:errors.append(r.url[:100]) if not r.url.startswith('file:') else None)
        def capture(stem):
            if args.screens:
                page.screenshot(path=args.screens/(stem+'.png'),full_page=True)
        url=args.page.resolve().as_uri()
        page.goto(url)
        assert '52.47%' in page.locator('#stats').inner_text()
        capture('整组时点')
        page.locator('#bn').click()
        assert '54.81%' in page.locator('#stats').inner_text()
        page.locator('#subset').select_option('提前后转顺')
        assert '1–8 / 25' in page.locator('#index').inner_text()
        for _ in range(3):
            page.locator('#next').click()
        assert page.locator('#next').is_disabled() and page.locator('#examples details').count()==1
        page.locator('#back').click()
        assert '17–24 / 25' in page.locator('#index').inner_text()
        page.locator('#period').select_option('两段迁移合并')
        page.locator('#group').select_option('三类')
        page.locator('[data-mode="快验优先"]').click()
        page.locator('summary').first.click()
        assert page.locator('details[open]').count()==1
        capture('分组定时')
        check(page,expected)
        page.goto(url+'#withdrawal')
        page.reload()
        opened=page.locator('details[open]')
        assert opened.count()==1
        details=opened.inner_text()
        for text in ['14021','14023','2446.35','2446.57','+18.85','−11.32','2026-10-16 01:10','2026-10-16 03:55']:
            assert text in details,(text,details[:350])
        capture('同号补位')
        for width in [1440,1140,980,911,900,800,761,760,700,540,520,430,390,360,320]:
            page.set_viewport_size({'width':width,'height':850})
            result=page.evaluate("""() => [document.body,...document.querySelectorAll('main,.action,.tile,.overview,.panel,.mode,.flow,.step,details,.caserow,.inner,.other,.pager')]
                .filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth])""")
            assert not result,(width,result)
            if width==390:
                capture('时点窄屏')
        print('CLOCKS_CONTROLS_OK 15 widths, withdrawal, pagination')
        assert not errors,errors[:5]
        browser.close()

if __name__=='__main__':
    main()
