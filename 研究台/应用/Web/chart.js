import { $, local, tf, time, download, toast } from './common.js'
import { defaults, prepareBoard } from './boardData.js'
import { saveBars, settings, updatePanel } from './boardPanel.js'
import { buildPlot } from './plot.js'
import { pulseKey, pulseOn, modeTitle } from './calibration.js'

const options={...defaults}
let view,plot,hover,locked,drag,frame,lastPanel
const panelIndex=()=>locked??hover?.i??view.rows.length-1
export const lockedClose=()=>locked==null?null:view.rows[locked].closed
export const medianVisible=()=>options.median
export function showMedian(on){options.median=on;draw()}
export const calibrationVisible=c=>pulseOn(c,options)
export function showCalibration(c,on){options[pulseKey(c)]=on;draw()}

function paint(){
  frame=null
  if(!view || !plot || $('board').hidden)return
  const i=panelIndex(),mode=locked!=null?'locked':hover?'hover':''
  plot.paint(i,locked!=null?{locked:true}:hover)
  if(lastPanel!==i+mode){
    updatePanel(view,i,mode,options)
    lastPanel=i+mode
  }
  $('lockbar').hidden=locked==null
  $('saveBars').title=locked==null?'导出图中收盘指标 CSV':'导出至锁定收盘 CSV'
}
function schedule(){
  if(!frame)frame=requestAnimationFrame(paint)
}
export function draw(){
  if(!view || $('board').hidden || !$('kline').clientWidth || !$('kline').clientHeight)return
  plot=buildPlot($('kline'),view,options)
  lastPanel=null
  if(frame)cancelAnimationFrame(frame)
  paint()
}

export function releaseCursor(){
  const active=locked!=null
  locked=hover=null
  if(active)paint()
  return active
}

export function moveCursor(direction){
  if(locked==null)return false
  const next=locked+direction
  if(next<0 || next>=view.rows.length)toast('已到图表边界，可缩小图表查看更多收盘')
  else{locked=next;paint()}
  return true
}

function refreshControls(){
  for(const b of document.querySelectorAll('[data-layer],[data-osc]')){
    const on=b.dataset.layer?options[b.dataset.layer]:options.osc===b.dataset.osc
    b.classList.toggle('active',on)
    b.classList.toggle('compared',!!options.compare && options.compare===b.dataset.osc)
    b.setAttribute('aria-pressed',String(on))
  }
  $('canvaswrap').classList.toggle('dual',!!options.compare)
  $('pathToggle').setAttribute('aria-pressed',String(options.fan))
  draw()
}

export function applyDisplay(next){
  if(!next)return
  Object.assign(options,next)
  refreshControls()
}

function toggle(key){
  options[key]=!options[key]
  if(key==='ema' && !options.ema20 && !options.ema50 && !options.ema200)
    options.ema20=options.ema50=options.ema200=true
  if(key==='chan' && !options.pens && !options.segments && !options.zones)
    options.pens=options.segments=options.zones=true
  refreshControls()
}
function selectOsc(key){
  if(key===options.compare)options.compare=options.osc
  options.osc=key
  refreshControls()
}

function saveImage(){
  if(!view || !plot)return
  hover=null
  paint()
  const el=$('kline'),img=document.createElement('canvas'),d=window.devicePixelRatio||1
  const height=Math.round(56*d)
  img.width=el.width;img.height=el.height+height
  const pen=img.getContext('2d')
  pen.fillStyle=plot.colors.panel;pen.fillRect(0,0,img.width,img.height)
  pen.fillStyle=plot.colors.text;pen.font=`600 ${14*d}px Microsoft YaHei UI`
  pen.fillText(`${view.quote.id} · ${tf(view.tf)} · ${local(view.closed)} 收盘 (北京)`,12*d,21*d,img.width-24*d)
  const desc=[locked==null?'':`锁定 ${local(view.rows[locked].closed)}`,options.points?'实心 · 确认':'',
    options.preview?'○ 原始预判':'',options.selected?'△ 精选预判':'',options.quick?'◇ 快验':'',
    options.priceWatch&&view.priceLog?'□ 方向观察'+(options.points?' · 同 = 正式同向 · 双 = 双段同向优先':''):'',
    options.gates?'蓝 / 金虚线 · 上下关口':'',
    options.fan&&view.preview?.bands.length&&(locked==null||locked===view.rows.length-1)?'相似窗口分布 · '+view.preview.version:'',
    options.fan&&view.preview?.bands.length&&calibrationVisible(view.calibration)&&(locked==null||locked===view.rows.length-1)?'青线 · '+modeTitle(view.calibration.selected):'',
    options.preview||options.selected||options.quick||(options.priceWatch&&view.priceLog)?'空心可撤销':'',view.timely?'':'收盘缺失',view.indicatorVersion].filter(Boolean)
  pen.fillStyle=plot.colors.mid;pen.font=`${12*d}px Microsoft YaHei UI`
  pen.fillText(desc.join('　'),12*d,42*d,img.width-24*d)
  pen.drawImage(el,0,height)
  img.toBlob(b=>b?download(`${view.quote.id}-${view.tf}m-${view.closed}.png`,b):toast('图表保存失败'))
}

export function setupChart(jump,zoom,stop){
  const el=$('kline')
  new ResizeObserver(()=>draw()).observe($('canvaswrap'))
  el.onpointermove=e=>{
    if(!plot)return
    if(drag){
      if(e.pointerId!==drag.id)return
      const dx=e.clientX-drag.x
      drag.steps=Math.abs(dx)<5?0:Math.round(dx/plot.step)
      $('float').hidden=!drag.steps
      $('float').textContent=local(view.at-drag.steps*view.width)
      return
    }
    if(locked!=null)return
    hover=e.offsetX<plot.historyRight?{i:plot.index(e.offsetX),y:e.offsetY}:null
    schedule()
  }
  el.onpointerleave=()=>{hover=null;schedule()}
  el.onpointerdown=e=>{
    if(!plot || e.button!==0 || e.offsetX>=plot.historyRight || drag)return
    stop()
    drag={x:e.clientX,steps:0,id:e.pointerId}
    el.setPointerCapture(e.pointerId)
  }
  el.onpointerup=e=>{
    if(!drag || drag.id!==e.pointerId)return
    const steps=drag.steps
    drag=hover=null
    $('float').hidden=true
    if(steps){jump(view.at-steps*view.width);return}
    const i=plot.index(e.offsetX)
    locked=locked===i?null:i
    paint()
  }
  el.onpointercancel=el.onlostpointercapture=()=>{drag=null;$('float').hidden=true}
  el.ondblclick=e=>{
    if(!plot || e.offsetX>=plot.right)return
    if(e.offsetX>=plot.historyRight)$('lens').querySelector('[data-outlook]')?.click()
    else jump(view.rows[plot.index(e.offsetX)].closed)
  }
  el.onwheel=e=>{e.preventDefault();if(e.deltaY)zoom(e.deltaY>0?-1:1)}
  $('locate').onclick=()=>{if(locked!=null){const at=view.rows[locked].closed;releaseCursor();jump(at)}}
  $('unlock').onclick=releaseCursor
  $('pathToggle').onclick=()=>{
    toggle('fan')
    if(options.fan&&view?.preview?.warning)toast(view.preview.warning)
  }
  $('jumpSignals').onclick=()=>{
    stop()
    $('board').classList.remove('wide')
    const stack=$('sidebar').querySelector('.stack')
    if(stack.scrollTop>0&&$('signals').getBoundingClientRect().top<=stack.getBoundingClientRect().top+60)stack.scrollTop=0
    else $('signals').scrollIntoView({block:'start'})
  }
  document.querySelectorAll('[data-zoom]').forEach(b=>b.onclick=()=>zoom(+b.dataset.zoom))
  document.querySelectorAll('[data-osc]').forEach(b=>b.onclick=()=>selectOsc(b.dataset.osc))
  document.querySelectorAll('[data-layer]').forEach(b=>b.onclick=()=>toggle(b.dataset.layer))
  $('sidebar').addEventListener('click',e=>{
    const target=e.target.closest('button')
    if(!target)return
    if(target.dataset.indicator)selectOsc(target.dataset.indicator)
    if(target.hasAttribute('data-volume'))toggle('volumeMean')
    if(target.hasAttribute('data-channel'))toggle('channel')
    if(target.id==='gateLines')toggle('gates')
    if(['events','details','chanReview','priceReview','minutePulse','flowReview','closeTrial'].includes(target.id))stop()
  })
  $('wide').onclick=()=>$('board').classList.toggle('wide')
  $('shot').onclick=saveImage
  $('saveBars').onclick=()=>{if(view)saveBars(view,locked??view.rows.length-1)}
  $('settings').onclick=()=>{
    stop()
    settings(options,applyDisplay)
  }
  refreshControls()
}

export function showBoard(data){
  const keep=locked!=null && view.at===data.at && view.tf===data.tf && view.quote.id===data.quote.id
    ?view.rows[locked].closed:null
  view=prepareBoard(data)
  $('pathToggle').textContent=view.preview?.bands.length?'推演 '+view.preview.horizon+' 根':'推演待样本'
  $('pathToggle').title=view.preview?.warning||(!view.timely?'应有周期收盘缺失，已停用推演带':
    `相似窗口 ${view.preview?.count||0} 个 · 深浅区域为 P25–75 与 P10–90，横轴单独缩放。启用校准时青线标出校准 P10–90，双击推演带查看对照。`)
  document.querySelector('[data-layer="priceWatch"]').hidden=!view.priceLog
  hover=drag=locked=null
  $('float').hidden=true
  if(keep!=null){
    const i=view.rows.findIndex(b=>b.closed===keep)
    if(i>=0)locked=i
  }
  $('closed').textContent=(data.timely?'':'缺口 · ')+tf(data.tf)+'收盘 '+time(data.closed)
  $('closed').classList.toggle('amber',!data.timely || data.at!==data.closed)
  $('closed').title=`分钟行情 ${local(data.at)} · 周期收盘 ${local(data.closed)} · 连续 ${data.consecutive} 根`
  draw()
}
