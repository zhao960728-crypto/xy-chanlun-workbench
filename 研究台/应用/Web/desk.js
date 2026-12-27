import { $, api, icons, icon, coin, esc, local, time, inputTime, pair, tf, periodButtons, num, px, pct, tone, dialog, toast } from './common.js'
import { draw, setupChart, showBoard } from './chart.js'
import { clearStudy, showStudy } from './study.js'
import { showTrend } from './trend.js'

const tabs=['board','study','trend']
const ctx={market:'BTC-USDT-SWAP',tf:5,at:null,tab:'board',fixed:false,limit:125}
const layers={osc:'macd',ema:true,boll:false,chan:true,points:true}
let info,request,playing=false,watching=false,timer,poller,reference,cache,loading
const current=()=>info?.markets.find(x=>x.id===ctx.market)
const latest=()=>current()?.last
const swaps=()=>info.markets.filter(x=>x.id.endsWith('-SWAP'))
const pairMode=()=>ctx.tab==='study'&&$('model')?.value==='portfolio'
const syncTarget=()=>pairMode()?'BTC-ETH-SWAP':ctx.market
const earliest=()=>current()?.first+60000
const outdated=()=>!latest()||Date.now()-latest()>180000
const desktop=window.chrome?.webview

function paintTheme(){
  const light=document.documentElement.classList.contains('light')
  $('theme').innerHTML=icon(light?'moon':'sun')
  draw()
}
function quote(q){
  $('symbol').innerHTML=pair(ctx.market)+icon('chevron')
  $('unit').textContent=coin(ctx.market)
  $('last').textContent=px(q?.price)
  $('change').innerHTML='<small>24h</small>'+pct(q?.change)
  $('change').className=tone(q?.change)
  $('last').className=tone(q?.change)
  $('high').textContent=px(q?.high)
  $('low').textContent=px(q?.low)
  $('volume').textContent=num(q?.volume,1)
  $('asof').textContent=local(q?.last)
  $('timelabel').textContent=(ctx.fixed?'回放':'分钟收盘')+' · 北京时间'
  feedStatus()
  $('source').textContent=`OKX · ${ctx.market}　${ctx.fixed?'回放时点':outdated()?'历史快照':'最后收盘'} ${local(q?.last)}`
}
function feedStatus(){
  if(!info)return
  $('feed').textContent=info.sync?.running?'同步中':ctx.fixed?'历史回放':!latest()?'暂无数据':outdated()?'本地快照':'收盘行情'
  $('data').classList.toggle('live',!ctx.fixed&&!outdated())
}

function stop(){
  playing=false
  clearTimeout(timer)
  $('play').innerHTML=icon('play')
}
function playNext(){
  if(!playing)return
  if(ctx.at>=latest()){stop();return}
  clearTimeout(timer)
  timer=setTimeout(()=>step(1),750)
}
function step(direction){
  const size=+($('step').value)||ctx.tf
  let t=ctx.at+direction*size*60000
  if($('step').value==='0'&&ctx.at%(size*60000)!==0)
    t=Math.floor(ctx.at/(size*60000)+(direction>0?1:0))*size*60000
  jump(t,false)
}
function jump(t,pause=true){
  if(!latest())return
  if(pause)stop()
  const newTime=Math.min(latest(),Math.max(earliest(),t))
  if(t!==newTime&&pause)toast('已到可用行情边界')
  ctx.fixed=true
  ctx.at=newTime
  load()
}
function returnLatest(){
  stop();ctx.fixed=false;ctx.at=latest();reference=null
  load()
}
function zoom(d){
  if(ctx.tab!=='board')return
  ctx.limit=d===0?125:Math.max(40,Math.min(800,Math.round(ctx.limit*(d>0?.8:1.25))))
  load()
}
function historyBar(){
  $('history').hidden=!ctx.fixed
  if(ctx.fixed){
    $('scrub').min=earliest()
    $('scrub').max=latest()
    $('scrub').value=ctx.at
    $('scrubtime').textContent=local(ctx.at)
  }
  $('play').disabled=ctx.tab!=='board'
  $('clockpick').querySelector('span').textContent=ctx.fixed?'选时':'回放'
  $('backStudy').hidden=!reference
}
function problem(message){
  $('problem').innerHTML=`<h2>${esc(message)}</h2><div class="group">
    ${latest()&&ctx.tf!==1?'<button class="btn" data-tf="1">切到 1 分钟</button>':''}
    <button class="btn" id="checkData">行情与同步</button>
    ${latest()?'<button class="btn primary" id="returnNow">回到最新</button>':''}
    </div>`
  $('problem').hidden=false
  $('checkData').onclick=syncDialog
  if($('returnNow'))$('returnNow').onclick=returnLatest
}
async function load(){
  if(!info)return
  request?.abort()
  request=new AbortController()
  const signal=request.signal
  const id=ctx.market
  if(!ctx.fixed)ctx.at=latest()
  tabs.forEach(t=>$(t).hidden=ctx.tab!==t)
  document.querySelectorAll('[data-tab]').forEach(b=>{
    b.classList.toggle('active',b.dataset.tab===ctx.tab)
    b.setAttribute('aria-pressed',b.dataset.tab===ctx.tab)
  })
  historyBar()
  $('problem').hidden=true
  $('periods').innerHTML=periodButtons(ctx.tf)
  clearTimeout(loading)
  $('loadline').hidden=false
  $('loadtext').textContent=ctx.tab==='study'?'核算开单与净值':ctx.tab==='trend'?'核对各周期收盘':'计算收盘指标与缠论结构'
  if(!latest()){
    quote(null)
    $('loading').hidden=true;$('loadline').hidden=true;stop()
    problem(current()?.problem||'尚无本地分钟线')
    return
  }
  const width=ctx.tf*60000
  if(ctx.at<(Math.ceil(current().first/width)+1)*width){
    stop()
    quote(ctx.fixed?null:current())
    $('loading').hidden=true;$('loadline').hidden=true
    problem('该时刻尚无完整的'+tf(ctx.tf)+'收盘，请改用更短的周期')
    return
  }
  const changed=cache?.quote?.id!==id||cache?.at!==ctx.at||cache?.tf!==ctx.tf
  if(changed)quote(ctx.fixed?null:current())
  if(changed&&!playing)$('loading').hidden=false
  if(!playing&&ctx.tab!=='study')loading=setTimeout(()=>$('loading').hidden=false,270)
  try {
    const data=changed||cache.limit!==ctx.limit ? await api(`chart?market=${id}&at=${ctx.at}&tf=${ctx.tf}&limit=${ctx.limit}`,null,signal):cache
    if(signal.aborted)return
    cache={...data,limit:ctx.limit}
    quote(data.quote)
    if(data.gaps.length)$('source').textContent+=' · 有 '+data.gaps.length+' 处缺口'
    document.title=`${coin(id)} · ${tf(ctx.tf)} · XY 交易研究台`
    if(ctx.tab==='board')showBoard(data)
    if(ctx.tab==='study'){
      $('loading').hidden=true
      clearTimeout(loading)
      const pairAt=ctx.fixed?ctx.at:Math.min(...swaps().map(m=>m.last||0))
      await showStudy({...ctx,pairAt:pairAt||ctx.at,portfolioVersion:info.portfolioVersion,guardVersion:info.guardVersion,growthVersion:info.growthVersion,strictVersion:info.strictVersion},load,signal)
    }
    if(ctx.tab==='trend')await showTrend({...ctx},signal)
    if(!signal.aborted){document.body.dataset.ready='true';playNext()}
  }catch(e){
    if(signal.aborted)return
    stop()
    problem(e.message)
  }finally{
    if(!signal.aborted){clearTimeout(loading);$('loadline').hidden=true;$('loading').hidden=true}
  }
}
async function refreshInfo(reload=true){
  info=await api('info')
  cache=null
  clearStudy()
  if(reload){
    if(!ctx.fixed)ctx.at=latest()
    if(ctx.fixed&&latest()&&ctx.at>latest())ctx.at=latest()
    await load()
  }
}
function pickClock(){
  if(!latest()){syncDialog();return}
  stop()
  dialog('回放到分钟收盘',`<form id="dateform">
    <p>选择北京时间，三页只使用截至该分钟收盘的信号、价格和指标。</p>
    <input aria-label="北京时间" type="datetime-local" id="dateinput" min="${inputTime(earliest())}" max="${inputTime(latest())}" value="${inputTime(ctx.at)}" required>
    <p>可用范围　${local(earliest())} — ${local(latest())}</p>
    <div class="pills">${[1,7,30,90].map(n=>`<button type="button" data-ago="${n}">${n} 天前</button>`).join('')}</div>
    <div class="dialogactions"><button type="button" id="dateNow" class="btn">最新收盘</button><button class="btn primary">定位到此刻</button></div>
    </form>`)
  $('dateNow').onclick=()=>{$('popup').close();returnLatest()}
  document.querySelectorAll('[data-ago]').forEach(b=>b.onclick=()=>$('dateinput').value=inputTime(Math.max(earliest(),latest()-86400000*b.dataset.ago)))
  $('dateform').onsubmit=e=>{
    e.preventDefault()
    const stamp=Date.parse($('dateinput').value+'+08:00')
    if(!Number.isFinite(stamp))return
    $('popup').close()
    jump(Math.floor(stamp/60000)*60000)
  }
}
function markets(){
  if(!info)return
  stop()
  dialog('切换市场',info.markets.map(m=>`<button class="pair ${m.id===ctx.market?'active':''}" data-market="${m.id}">${pair(m.id)}
    ${ctx.fixed?`<small style="margin-left:auto">${!m.last?'无行情':m.first<ctx.at&&ctx.at<=m.last?'同一时刻':'超出范围'}</small>`:
       `<span class="num">${px(m.price)}</span><small>${m.last?time(m.last):'无行情'}</small>`}</button>`).join('')+
    (ctx.fixed?'<p>回放时隐藏最新报价。切换市场会保留回放时刻，超出范围时定位到该市场边界。</p>':'<p>各市场显示自身最后一分钟的收盘价格和时间。</p>'))
  document.querySelectorAll('[data-market]').forEach(b=>b.onclick=()=>{
    $('popup').close();ctx.market=b.dataset.market;reference=null
    if(ctx.fixed&&latest()){
      const at=Math.min(latest(),Math.max(ctx.at,earliest()))
      if(at!==ctx.at)toast('已对齐至当前市场可用边界')
      ctx.at=at
    }
    if(!latest())ctx.fixed=false
    load()
  })
}
function syncDialog(){
  if(!info)return
  stop()
  const group=pairMode(),s=info.sync
  const targets=group?swaps():[current()]
  dialog(group?'双币永续行情':'行情与同步',targets.map(m=>`<div class="row"><div class="pair">${pair(m.id)}</div><span class="badge">OKX · 1m</span></div>
    <p>本地收盘　${local(m.last)}（北京）<br>底本起点　${local(m.first)}
    <br>${esc(m.problem||'')}${m.id===ctx.market&&cache?.gaps?.length?'已有 '+cache.gaps.length+' 处分钟缺口。':''}</p>`).join('')+`
    <p>仅从 OKX 公开行情接口补齐已收盘的分钟线，独立存入本机缓存。首次无数据时取近 30 天。原始文件只读。</p>
    ${group?'<p>两币同步至同一分钟。回测以双方都有数据的最后一个完整五分钟为准。</p>':
      `<label><input type="checkbox" id="watch" ${watching?'checked':''}> 留在盘面时，每分钟同步当前市场</label>`}
    <p id="syncText" class="amber">${esc(s.market)}　${esc(s.message)} ${s.running?' · 已补 '+s.added+' 根':''}</p>
    <div class="dialogactions"><button class="btn" id="reread">重读本地</button>
    <button class="btn primary" id="update">${icon('reload')}${s.running?'停止同步':group?'同步双币永续':'同步当前市场'}</button></div>`)
  if(!group)$('watch').onchange=e=>{watching=e.target.checked;if(watching&&!s.running&&!ctx.fixed&&ctx.tab==='board')syncStart()}
  $('reread').onclick=async()=>{
    $('popup').close()
    try{await api('reload?market='+syncTarget(),{});await refreshInfo()}catch(e){toast(e.message)}
  }
  $('update').onclick=async()=>{
    if(info.sync.running){watching=false;await api('stop',{});await pollSync()}
    else await syncStart()
  }
}
async function syncStart(){
  if(info.sync.running)return
  try{
    info.sync=await api('sync?market='+syncTarget(),{})
    $('feed').textContent='同步中'
    if($('syncText')&&$('popup').open)syncDialog()
    clearTimeout(poller)
    poller=setTimeout(pollSync,700)
  }catch(e){toast(e.message)}
}
async function pollSync(){
  clearTimeout(poller)
  try{
    const s=info.sync=await api('status')
    if(s.running){
      if($('syncText'))$('syncText').textContent=`${s.message} · 已补 ${s.added} 根`
      poller=setTimeout(pollSync,900)
    }else{
      if(!$('popup').open)toast(s.message)
      await refreshInfo(pairMode()||s.market===ctx.market||(s.market==='BTC-ETH-SWAP'&&ctx.market.endsWith('-SWAP')))
      feedStatus()
      if($('popup').open&&$('syncText'))syncDialog()
    }
  }catch(e){watching=false;toast(e.message)}
}
function openTab(t){
  if(!tabs.includes(t))return
  stop()
  ctx.tab=t
  window.scrollTo(0,0)
  load()
}
function wire(){
  icons()
  if(desktop){$('web').hidden=false;$('web').onclick=()=>desktop.postMessage('browser')}
  $('theme').onclick=()=>{document.documentElement.classList.toggle('light');paintTheme()}
  $('close').onclick=()=>$('popup').close()
  $('popup').onclick=e=>{
    const r=$('popup').getBoundingClientRect()
    if(e.target===$('popup')&&(e.clientX<r.left||e.clientY<r.top||e.clientX>r.right||e.clientY>r.bottom))$('popup').close()
  }
  $('symbol').onclick=markets
  $('data').onclick=syncDialog
  $('clockpick').onclick=pickClock
  $('latest').onclick=returnLatest
  $('step').onchange=stop
  $('scrub').oninput=()=>{stop();$('scrubtime').textContent=local(+$('scrub').value)}
  $('scrub').onchange=()=>jump(+$('scrub').value)
  $('prev').onclick=()=>{stop();step(-1)}
  $('next').onclick=()=>{stop();step(1)}
  $('play').onclick=()=>{
    if(playing){stop();return}
    if(ctx.at>=latest())jump(ctx.at-ctx.tf*60000*24)
    playing=true;$('play').innerHTML=icon('pause');playNext()
  }
  $('backStudy').onclick=async()=>{
    stop()
    if(!reference)return
    const saved=reference
    Object.assign(ctx,saved.ctx);reference=null
    await load();window.scrollTo(0,saved.y)
  }
  document.addEventListener('click',e=>{
    const b=e.target.closest('[data-tab],[data-goto],[data-tf],[data-event]')
    if(!b||!info)return
    if(b.dataset.tab||b.dataset.goto)openTab(b.dataset.tab||b.dataset.goto)
    if(b.dataset.tf){stop();ctx.tf=+b.dataset.tf;load()}
    if(b.dataset.event){
      $('popup').close()
      if(ctx.tab==='study')reference={ctx:{...ctx},y:window.scrollY}
      if(b.dataset.instrument){ctx.market=b.dataset.instrument;ctx.tf=5}
      ctx.tab='board'
      window.scrollTo(0,0)
      jump(+b.dataset.event)
    }
  })
  document.onkeydown=e=>{
    if(!info||$('popup').open||['SELECT','INPUT','TEXTAREA'].includes(e.target.tagName)||e.ctrlKey||e.altKey)return
    if(e.key==='Escape'&&ctx.fixed)returnLatest()
    if(e.key==='Escape')$('board').classList.remove('wide')
    if(ctx.tab==='board'&&latest()&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();stop();step(e.key==='ArrowLeft'?-1:1)}
    if(e.key===' '&&ctx.fixed&&ctx.tab==='board'&&e.target.tagName!=='BUTTON'){e.preventDefault();$('play').click()}
  }
  setupChart(layers,jump,zoom)
  setInterval(feedStatus,30000)
  setInterval(()=>{
    if(watching&&!ctx.fixed&&ctx.tab==='board'&&!info?.sync?.running)syncStart()
  },60000)
}

wire()
try{
  await refreshInfo(false)
  ctx.market=info.markets.find(x=>x.last)?.id||ctx.market
  await load()
  if(info.sync.running)pollSync()
}catch(e){$('loading').hidden=true;problem(e.message)}
