"""对单文件回放页做断网验收。校验全部行情字节、各组分母、时钟和屏幕布局。"""
import argparse
import json
import hashlib
from pathlib import Path
from playwright.sync_api import sync_playwright
import numpy as np

CHECK_DATA="""async () => {
 const out={}
 let records=0,peers=0,cells=0
 const check=(x,t)=>{if(!x)throw new Error(t)}
 for(const v of Object.keys(venues)){
   venue=v
   for(const coin of ['BTC','ETH']){
     const bytes=await bars(v+'-'+coin)
     const key=await crypto.subtle.digest('SHA-256',bytes)
     out[v+'-'+coin]=Array.from(new Uint8Array(key),c=>c.toString(16).padStart(2,'0')).join('')
   }
   const u=data[v],clock=u.history
   for(const x of clock){
     records++
     const a=bar(x.coin,x.at)
     check(a.c===x.close,'发报价')
     if(x.at+6*W<=data.end)check(x.inPrice===bar(x.coin,x.at+W).o && x.final===bar(x.coin,x.at+6*W).c,'计价')
     if(x.at>=u.start)for(const [phase,r] of Object.entries(x.peers)){
       peers++
       check(r[0]%W===Number(phase)*M && Math.abs(r[0]-x.at)<=4*M,'偏移收盘')
     }
     check(x.stage==='s'?!x.history:x.history.at===x.at && x.history.weekStart<=x.at,'历史时钟')
     if(x.resolved!=null)check(x.resolved>x.at && x.resolved<=x.at+48*W,'处置时钟')
   }
   for(const w of Object.keys(data.windows)){
     const set=clock.filter(x=>mature(x,w))
     for(const [k,r] of Object.entries(u.stat)){
       const [q,g,z,s]=k.split('/')
       if(q!==w)continue
       const points=set.filter(x=>want(x,g)&&inStage(x,s)&&(z==='全部'||x.state===z))
       const success=points.filter(x=>(x.final-x.inPrice)*x.side>0).length
       const confirmed=points.filter(x=>x.outcome).length
       const steps=points.filter(x=>x.outcome).map(x=>(x.resolved-x.at)/W).sort((a,b)=>a-b)
       const middle=steps.length?(steps[(steps.length-1)>>1]+steps[steps.length>>1])/2:null
       check(points.length===r[1] && success===r[0] && (s==='s'||confirmed===r[3]) && middle===r[4],'统计 '+v+k)
       const avg=points.reduce((a,x)=>a+signedPrice(x.inPrice,x.final,x.side),0)/points.length
       check(!points.length||Math.abs(avg-r[2])<1e-5,'基点')
       if(s!=='s'){
         const covers=new Map()
         const formals=[]
         for(const [start,end] of data.windows[q]){
           const subset=clock.filter(x=>x.at>=start&&x.at<end&&want(x,g))
           const tag=(x,t)=>[x.sig,x.follow,x.extreme,x.price,t].join('/')
           for(const e of subset){
             if(e.stage==='s'&&(z==='全部'||e.state===z))formals.push(e)
             if(inStage(e,s)&&e.outcome&&e.resolved<end)covers.set(tag(e,e.resolved),e)
           }
         }
         const filtered=formals.map(x=>covers.get([x.sig,x.follow,x.extreme,x.price,x.at].join('/'))).filter(Boolean)
         check(formals.length===r[6]&&filtered.length===r[7]&&
           filtered.filter(x=>z!=='全部'&&x.state!==z).length===r[10],'正式覆盖 '+k)
         if(formals.length)check(Math.abs(filtered.reduce((n,x)=>n+(x.resolved-x.at)/M,0)/formals.length-r[8])<1e-5,'平均早')
       }
       cells++
     }
   }
 }
 venue='OKX';render()
 return {records,peers,cells,out}
}"""

CHECK_CLOCK="""()=>{
 let n=0,frames=0,peerFrames=0,early=0,revoked=0,confirmed=0,prior=0,old=0
 const check=(b,t)=>{if(!b)throw new Error(t)}
 const visible=()=>['summary','tape','linked','history','phaseRows','evidence','peerStrip','peerResults','eventNote','barText'].map(id=>$(id).innerHTML).join('')
 for(const v of Object.keys(venues)){
   venue=v
   const all=data[v].history.filter(x=>mature(x,'长期')||mature(x,'近期'))
   const key=x=>x.sig+'|'+x.version+'|'+x.at
   const selected=new Map()
   for(const s of ['t','e','s']){
      const seq=all.filter(x=>x.stage===s)
      for(const p of points)for(const r of ['上行','下行','震荡']){
         const e=seq.findLast(x=>x.state===r&&x.point===p)
         if(e)selected.set(key(e),e)
      }
      for(const test of [x=>x.prior,x=>x.resolved&&x.outcome===0,x=>x.outcome&&x.resolved===x.at+W,
         x=>x.at-x.extreme>49*W,x=>x.at<uStart(),x=>Object.keys(x.peers).length===4,x=>x.at===seq[0].at]){
        function uStart(){return data[v].start}
        const e=seq.findLast(test)
        if(e)selected.set(key(e),e)
      }
   }
   cases=[...selected.values()]
   fillPicker()
   for(index=0;index<cases.length;index++){
     n++
     const x=cases[index]
     if(x.prior)early++
     if(x.outcome)confirmed++
     if(x.resolved&&!x.outcome)revoked++
     if(x.history?.earlier)prior++
     if(x.at-x.extreme>49*W)old++
     const times=new Set([-10,-1,0,1,2,3,4,5,6,24,29,30,31,32,33,34,239,240])
     if(x.resolved){
       const t=(x.resolved-x.at)/M
       times.add(t-1)
       times.add(t)
     }
     for(const t of times){
       clock=t
       const now=x.at+M*t
       replay()
       frames++
       check([...$('tape').querySelectorAll('[data-close]')].every(el=>+el.dataset.close<=now),'出现未来柱')
       check(+$('tape').querySelector('[data-close]:last-of-type').dataset.close===x.at+Math.floor(t/5)*W,'末柱时间')
       check([...$('linked').querySelectorAll('[data-when]')].every(el=>+el.dataset.when<=now),'同一极值串时')
       check(!$('history').textContent||t>=0,'历史过早')
       const shown=$('summary').innerText
       check(shown.includes(' bp')===(t>=30),'六根价格提前')
       if(t<0)check(!shown.includes(x.point)&&$('evidence').textContent.includes('尚未显示'),'提前发报')
       if(t>=0&&x.stage!=='s')check(shown.includes('原极值确认')===Boolean(x.outcome&&x.resolved<=now),'提前确认')
       for(const [j,p] of Object.entries(x.peers)){
        const text=$('phaseRows').querySelector('[data-phase="'+j+'"]').textContent
        check(text.includes(local(p[0],11))===(t>=0&&p[0]<=now),'另一相位提前')
        if(t>=0&&p[0]<=now&&Number(j))check(text.includes(signed((p[0]-x.at)/M,0)+' 分'),'另一相位时间差')
        if(p[0]+W>now)check(!text.includes(money(p[1])),'另一相位提前显示次开')
        if(t>=0&&p[0]+6*W<=now)check(text.includes(signed(signedPrice(p[1],p[2],x.side))),'异相价格')
        peerFrames++
       }
       if(![-1,0,4,29].includes(t))continue
       const before=visible(),restore=[]
       for(const c of ['BTC','ETH']){
        const prices_=prices[v+'-'+c],start=((x.at-data[v].raw.start)/W+Math.floor(t/5))*4
        restore.push([prices_,start,prices_.slice(start,start+48)])
        prices_.fill(111111,start,start+48)
       }
       const final=x.final,price=x.inPrice,resolved=x.resolved,status=x.status,winner=x.outcome
       if(t<30)x.final=1234567
       if(t<5)x.inPrice=1234578
       if((x.resolved??Infinity)>now){x.resolved=x.at+41*W;x.status='未到期干预';x.outcome=1-x.outcome}
       replay()
       check(before===visible(),'修改未来信息改变了当前画面 '+x.sig+' '+t)
       x.final=final;x.inPrice=price;x.resolved=resolved;x.status=status;x.outcome=winner
       for(const [a,start,s] of restore)a.set(s,start)
     }
   }
 }
 return {n,frames,peerFrames,early,revoked,confirmed,prior,old}
}"""

def run(prior,target,dest):
    errors=[]
    remote=[]
    report={}
    dest.mkdir(parents=True,exist_ok=False)
    with sync_playwright() as p:
        br=p.chromium.launch(headless=True)
        page=br.new_page(viewport=dict(width=1440,height=980),offline=True)
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('console',lambda e:errors.append(str(e.text)[:300]) if e.type=='error' else None)
        page.on('request',lambda r:remote.append(r.url) if not r.url.startswith('file:///') else None)
        page.goto(target.resolve().as_uri())
        page.wait_for_selector('body[data-ready=true]')
        shot=lambda tag:page.screenshot(path=dest/(tag+'.png'),full_page=True)
        report['file']=hashlib.sha256(target.read_bytes()).hexdigest()
        report['content']=page.evaluate(CHECK_DATA)
        for k,source in report['content']['out'].items():
            venue,coin=k.split('-')
            candles=np.loadtxt(prior/('long-'+venue)/(coin+'_bars.csv'),delimiter=',',skiprows=1,usecols=(1,2,3,4))
            arr=np.rint(candles*100).astype('<i4')
            assert hashlib.sha256(arr.tobytes()).hexdigest()==source
        print('CONTENT',report['content'],flush=True)
        shot('总览')
        assert '65.42%' in page.locator('#kpis').inner_text()
        page.click('[data-v=Binance]')
        assert '67.97%' in page.locator('#kpis').inner_text()
        page.click('#types [data-kind="三卖"]')
        assert '39 / 50' in page.locator('#kpis').inner_text()
        page.click('#stateCards [data-zone="下行"]')
        assert '14 / 17' in page.locator('#kpis').inner_text()
        page.click('#stateCards [data-zone="下行"]')
        page.select_option('#period','长期')
        assert '383 / 766' in page.locator('#kpis').inner_text()
        page.click('[data-v=OKX]')
        assert '357 / 744' in page.locator('#kpis').inner_text()
        assert not page.locator('#phaseGraph').is_visible()
        page.select_option('#period','近期')
        shot('三卖')
        page.click('#open')
        page.wait_for_selector('#player:not([hidden])')
        page.click('[data-step="-5"]')
        assert '尚未发报' in page.locator('#summary').inner_text()
        shot('前一根')
        page.click('[data-goto="0"]')
        assert '等待第 6 根' in page.locator('#summary').inner_text()
        page.click('#zone')
        assert '北京时间' in page.locator('#zoneLabel').inner_text()
        page.click('#zone')
        page.click('#nextCase')
        assert page.locator('#casePick').input_value()=='1'
        page.click('#prevCase')
        assert page.locator('#casePick').input_value()=='0'
        page.click('#run')
        page.locator('#cursorLabel').filter(has_text='相对发报 +').wait_for(timeout=7500)
        page.click('#run')
        assert page.evaluate('play===null')
        page.click('[data-goto="0"]')
        page.keyboard.press('ArrowRight')
        assert page.evaluate('clock')==5
        page.click('[data-goto="30"]')
        shot('两次计价')
        page.click('[data-goto="240"]')
        assert '已满 48 根' in page.locator('#evidence').inner_text()
        page.click('#back')
        page.click('#clear')
        page.click('[data-s="t"]')
        page.click('#open')
        page.evaluate("""()=>{choose(cases.findIndex(x=>Object.keys(x.peers).length===4&&x.outcome));go(35)}""")
        assert page.evaluate('Object.keys(cases[index].peers).length')==4
        shot('五个起点')
        report['times']=page.evaluate(CHECK_CLOCK)
        print('TIMES',report['times'],flush=True)
        page.click('#back')
        page.click('[data-s="q"]')
        page.select_option('#group','三卖')
        page.select_option('#period','迁移合并')
        page.select_option('#regime','上行')
        page.click('#grade [data-kind="s"]')
        page.click('#open')
        page.wait_for_selector('#player:not([hidden])')
        page.click('[data-goto="30"]')
        report['screens']=[]
        for player in [True,False]:
            if not player:
                page.click('#back')
            for w in [320,360,390,440,525,526,630,770,780,880,960,1001,1080,1200,1440]:
                page.set_viewport_size({'width':w,'height':850})
                page.wait_for_timeout(60)
                assert page.evaluate('document.body.scrollWidth<=window.innerWidth+1'),(player,w)
                if w==390:
                    shot('小屏回放' if player else '小屏指标')
                report['screens'].append([player,w])
        assert not errors,errors
        assert not remote,remote
        br.close()
    report.update(errors=errors,remote=remote)
    (dest/'页面核验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
    print('OFFLINE_REPLAY_PASS',len(report['screens']),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for s in ['prior','target','dest']:
        p.add_argument(s,type=Path)
    args=p.parse_args()
    if not __debug__:
        raise RuntimeError('请启用断言')
    run(args.prior,args.target,args.dest)
