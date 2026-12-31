import { $, coin, esc, icon, local, num, pct, px, time, tone } from './common.js'

const deltaTitle=(a,b,coinName)=>Math.abs(a-b)<.00005?'两币近六根涨跌接近':
  coinName+(a>b?' 相对强 ':' 相对弱 ')+num(Math.abs(a-b)*100)+' 个百分点'
export function pairSummary(d){
  const pair=d.pair
  if(!pair||pair.problem)return pair?.problem||'暂无对照行情'
  const a=coin(d.market),b=coin(pair.other)
  return `近六根 ${a} ${pct(pair.currentMove,3)}，${b} ${pct(pair.peerMove,3)}。${deltaTitle(pair.currentMove,pair.peerMove,a)}。近 48 根涨跌相关系数 ${num(pair.correlation,3)}。`
}
function pairPlot(pair,a,b){
  const values=[...pair.current,...pair.peer]
  const max=Math.max(...values),min=Math.min(...values),range=max-min||1
  const y=v=>max===min?46:8+76*(max-v)/range
  const trace=(points,cls)=>`<path class="${cls}" vector-effect="non-scaling-stroke" d="${points.map((v,i)=>
    (i?'L':'M')+(i/pair.intervals*340).toFixed(1)+' '+y(v).toFixed(2)).join(' ')}"/>`
  return `<div class="relative-plot"><svg viewBox="0 0 340 92" preserveAspectRatio="none" role="img" aria-label="${a} 与 ${b} 从共同起点起的收盘涨跌幅">
    <line x1="0" x2="340" y1="${y(0)}" y2="${y(0)}" stroke-dasharray="4 3" vector-effect="non-scaling-stroke"/>
    ${trace(pair.current,'local-price')}${trace(pair.peer,'peer-price')}</svg><small>${pct(max)}</small><small>${pct(min)}</small></div>`
}
export function pairCard(d){
  const p=d.pair
  if(!p)return ''
  const a=coin(d.market),b=coin(p.other)
  const corr=p.correlation==null?'—':num(p.correlation,2)
  const detail=`两币收盘在 ${local(p.at)} 对齐。图中从相同起点归零，相关系数用最近 48 次逐根涨跌计算，缺少连续样本或价格无变化时留空。只作对照，不参与推演。`
  return `<article class="card pair-card" title="${detail}">
    <div class="row"><h3>双币联动</h3><small>48 根涨跌相关　<b>${corr}</b></small></div>
    ${p.problem?`<p class="copy">${esc(p.problem)}。主币种分析独立保留。</p>`:
    `<div class="relative-grid"><div>
      <div class="relative-stats"><span><i></i>${a} · 近六根 <b class="${tone(p.currentMove)}">${pct(p.currentMove,3)}</b></span>
      <span><i></i>${b} · 近六根 <b class="${tone(p.peerMove)}">${pct(p.peerMove,3)}</b></span></div>
      <p>${deltaTitle(p.currentMove,p.peerMove,a)}</p>
      <button class="link" id="switchPeer">同刻看 ${b} ${icon('right')}</button></div>
      <div>${pairPlot(p,a,b)}<div class="row"><small>${time(p.at-p.intervals*d.tf*60000)} 归零</small><small>${time(p.at)}</small></div></div>
    </div>`}</article>`
}
export function bindPeer(d,change){
  if($('switchPeer'))$('switchPeer').onclick=()=>{
    window.scrollTo(0,0)
    change({origin:null,market:d.pair.other,at:d.current.closed})
  }
}
export function turns(d){
  if(!d.turns.length)return '<p class="copy">近 240 根内暂无已预热的趋势切换。</p>'
  return `<div class="turns">${d.turns.map(t=>`<button data-event="${t.at}" title="回放至 ${local(t.at)} · 收盘 ${px(t.price)}">
    <time>${time(t.at)}</time><span>${esc(t.before)} ${icon('right')} <b class="${tone(t.side)}">${esc(t.after)}</b></span><em>${px(t.price)}</em></button>`).join('')}</div>`
}
