import { $, esc, icon, local, num, pct, px, tf, time, tone } from './common.js'
import { boardEnvironment } from './environment.js'
import { boardCalibration } from './calibration.js'

export const tfShort=p=>tf(p).replace('分钟','分')
export const arrow=d=>icon(d>0?'up':d<0?'down':'flat')
export { spanName } from './common.js'
export const gateNames=g=>g?.break===1?['前高','突破柱高点']:g?.break===-1?['跌破柱低点','前低']:['前低','前高']
// 锚点标记实际出现该极值的最近一根。发生突破时，新极值只属于当前柱。
export function gateIndex(rows,i,g,side){
  if(g.break===side)return i
  const field=(g.break||side)>0?'high':'low'
  const level=side>0?g.high:g.low
  for(let k=i-1;k>=Math.max(0,i-20);k--)if(rows[k][field]===level)return k
  return null
}
export const routeNames=g=>g?.break===1?['上破延伸','高位整理','跌回前高下方']:
  g?.break===-1?['收复前低','停留在低位','下破延伸']:['向上突破','区间震荡','向下跌破']
export const routeName=(g,side)=>routeNames(g)[1-side]
export const deltaAtr=(level,close,atr)=>atr>0?num(Math.abs(level-close)/atr,2)+' ATR':'—'
export const macdText=(hist,change)=>change==null||hist==null?'动能预热中':hist===0?'MACD 柱归零':
  (hist>0?'正柱':'负柱')+(change===0?'持平':Math.sign(change)===Math.sign(hist)?'扩大':'收窄')
export const volumeText=v=>v==null?'':v>=1.5?'放量':v<.8?'缩量':''

// 先交代已经发生的价量变化，再指出最近同向或相反的上级。不同周期不叠加成胜率。
export function interpret(pulse,period,close,volume,atr){
  const {frames,gates:g,efficiency:e}=pulse
  const r=frames.find(x=>x.tf===period)
  const upper=frames.filter(x=>x.tf>period && x.side)
  const lower=frames.filter(x=>x.tf<period && x.side).at(-1)
  let title=r.state, side=r.side, watch='', detail=''
  if(g){
    const [low,high]=gateNames(g)
    if(g.break){
      side=g.break
      title=volumeText(volume)+(side>0?'突破前高':'跌破前低')
      const old=side>0?g.low:g.high
      detail=`收盘${side>0?'高于前高':'低于前低'} ${px(old)}，相距 ${deltaAtr(old,close,atr)}`
      watch=side>0?`收至 ${px(g.low)} 或以下，上破失效`:`收至 ${px(g.high)} 或以上，下破失效`
    }else{
      const top=g.high-close<=close-g.low
      const name=top?high:low,level=top?g.high:g.low
      const position=(close-g.low)/(g.high-g.low)
      if(g.test!=='区间内'){
        title=volumeText(volume)+g.test
        side=0
      }else if(e!=null && Math.abs(e)>=.35){
        title=(e>0?'短线走强':'短线走弱')+(position>=.8?'，靠近前高':position<=.2?'，靠近前低':'，仍在区间内')
        side=Math.sign(e)
      }else if(r.state!=='预热中'){
        title=r.state+(position>=.8?'，接近上沿':position<=.2?'，接近下沿':r.state==='区间震荡'?'':'，区间内整理')
      }
      detail=level===close?`收在${name} ${px(level)}，尚未越界`:`距${name} ${px(level)} 还有 ${deltaAtr(level,close,atr)}`
      watch=`收在 ${px(level)} ${top?'之上才算上破':'之下才算下破'}`
    }
  }else{
    detail=r.state==='预热中'?'等待完整的前 20 根区间':'前 20 根高低价重合'
    watch='等待两侧关口形成'
  }
  const reverse=side?upper.find(x=>x.side===-side):null
  const aligned=side?upper.find(x=>x.side===side):null
  const lead=reverse||aligned||upper[0]||lower
  const cross=reverse&&aligned?`${tf(aligned.tf)}同向，${tf(reverse.tf)}反向`:
    lead?`${tf(lead.tf)}${lead.state}`+(reverse?'，与本次方向相反':aligned?'，与本次方向一致':''):'其余周期尚无明确趋势'
  return {title,side,detail,watch,cross,lead,reverse,aligned,current:r}
}

function periodStrip(frames,period){
  const root=$('periods')
  const labels='<small class="period-key"><span>周期</span><span>近 6 根</span></small>'+frames.map(r=>`<button data-tf="${r.tf}" aria-pressed="${r.tf===period}" class="${r.tf===period?'active':''}"
    title="${tf(r.tf)} · ${local(r.closed)} 收盘 · ${r.state} · 近 6 根涨跌 ${pct(r.move)}">
    <span><b>${tfShort(r.tf)}</b><i class="${tone(r.side)}"><span>${r.state.replace('趋势','').replace('区间震荡','震荡').replace('方向分歧','分歧')}</span>${arrow(r.side)}</i></span>
    <span>
    <em class="${tone(r.move)}">${pct(r.move)}</em></span></button>`).join('')
  if(root.dataset.reading!==labels){
    root.innerHTML=labels
    root.dataset.reading=labels
  }
}

export function renderLens(view,b,mode,missing,options){
  const pulse=b.pulse,root=$('lens')
  if(!pulse){root.hidden=true;return}
  root.hidden=false
  periodStrip(pulse.frames,view.tf)
  const info=interpret(pulse,view.tf,b.close,b.ratio,b.atr)
  const g=pulse.gates
  const kind=mode==='locked'?'锁定':mode==='hover'?'光标':missing?'上次':''
  const stamp=kind+' '+time(b.closed)
  const level=(price,name,side)=>`<div><small>${name}</small><b class="${side>0?'blue':'amber'}">${px(price)}</b></div>`
  const labels=gateNames(g)
  root.innerHTML=`<div class="row lens-head"><h3>行情研判</h3><button class="link" data-outlook="${mode||missing?b.closed:''}">走势推演 ${icon('right')}</button></div>
    ${boardEnvironment(b.backdrop,info.side,mode||missing?b.closed:'',b.activity,view.quote?.id)}
    <div class="lens-heading"><span class="${tone(info.side)}">${arrow(info.side)}</span><b>${esc(info.title)}</b></div>
    <div class="lens-note">${missing?'应有收盘缺失，以下为上次完整收盘。':esc(info.cross)+'。'}${esc(info.detail)}。</div>
    ${g?`<div class="lens-levels">${level(g.low,labels[0],-1)}
      <div><small>${tfShort(view.tf)}收盘</small><b>${px(b.close)}</b></div>
      ${level(g.high,labels[1],1)}</div>`:''}
    ${boardCalibration(view,b,options)}
    <div class="row lens-time"><small class="${kind?'amber':''}">${stamp}</small><button id="gateLines" aria-pressed="true" title="显示或隐藏主图的两个推演关口">图上关口</button></div>`
}
