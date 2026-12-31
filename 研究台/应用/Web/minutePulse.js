import { $, local, time, coin, esc, px, signed, num, tone, icon, dialog, download } from './common.js'

const M=60000
const day=1440*M
let mode='clock'
export function selectPulse(trial){
  mode=trial==='edge'?'edge':'clock'
}
const key=(e,early=false)=>[e.id,e.follow,early?e.at:e.earlyAt].join('|')
const go=(t,five=false,label=time(t))=>`<button class="link" data-event="${t}" ${five?'data-five-clock="1"':'data-minute-clock="1"'} title="回放到${five?'五':'一'}分钟收盘 ${local(t)}">${label} ${icon('right')}</button>`
const asOf=(rows,through)=>new Map(rows.filter(x=>x.at<=through).map(x=>[x.key,x]))
const branch=q=>q.extension?'反向延伸':'分型初现'
const late=(x,r,same)=>signed((x[same?'same':'finish']/x.entry-1)*10000*r.side,2)
const stamp=r=>`${r.name}${r.follow?' · 跟随'+r.follow:''}`

// 主图仍只画本周期结构。此处按当前分钟读五分钟首报与分钟试算两条独立时间流。
export function pulseRows(view,through,trial='clock'){
  const tape=view.minuteTape
  if(view.tf!==1||!tape)return []
  const start=through-7*day
  const clock=tape[trial]??tape.clock
  const rows=new Map()
  for(const q of tape.early){
    if(q.at>start && q.at<=through)rows.set(key(q,true),{q,at:q.at})
  }
  const known=asOf(clock.outcomes,through)
  const paths=asOf(clock.paths,through)
  const delayed=asOf(clock.delayed,through)
  for(const r of clock.notices){
    if(r.at<=start || r.at>through)continue
    const k=key(r)
    // 极少数同号等待可能跨过七天左边界，此时只能用已发记录自身带来的首报信息。
    const row=rows.get(k)??{q:{id:r.id,follow:r.follow,name:r.name,side:r.side,at:r.earlyAt,
      version:r.earlyVersion,extension:r.earlyExtension,close:r.earlyClose,regime:r.earlyRegime,cross:true}}
    const outcome=known.get(r.key),path=paths.get(r.key),slower=delayed.get(r.key)
    const interrupted=(view.gaps??[]).some(g=>g.start<Math.min(through,r.at+240*M) && g.end>r.at)
    const state=outcome?.status??(interrupted?'行情断点':through>=r.at+240*M?'超过 240 分':'待确认')
    const wait=(r.at-r.earlyAt)/M
    const lead=outcome?.status==='原极值确认'?(outcome.at-r.at)/M:null
    rows.set(k,{...row,r,at:r.at,outcome,path,slower,state,wait,lead})
  }
  return Array.from(rows.values()).sort((a,b)=>b.at-a.at || b.q.at-a.q.at)
}

export function pulseButton(view,b){
  if(!view.minuteTape || view.tf!==1)return ''
  return `<button id="minutePulse" title="截至本分钟查看五分钟快验、分钟反转和收盘越界">${buttonText(view,b)}</button>`
}

function buttonText(view,b){
  const row=pulseRows(view,b.closed,mode)[0]
  const label=row?esc(stamp(row.q))+' · '+time(row.at):'近 7 天暂无五分钟快验或试算'
  const note=!row?'记录':!row.r?'尚未报':row.at===b.closed?'本分发报':row.r.action
  return `<span><b>五分钟快验 · 逐分试算</b><small>${mode==='edge'?'越界 · ':''}${label}</small></span><span>${esc(note)}${icon('right')}</span>`
}

function item(x,t){
  const {q,r,outcome,path,slower,state,lead,wait}=x
  const summary=`<div class="row"><b class="${tone(q.side)}">${esc(stamp(q))} · ${branch(q)}</b>
    <span>${q.cross?'跨窗 · ':''}${esc(q.regime??'未预热')}　原快验 ${go(q.at,true)}</span></div>`
  if(!r)return `<article class="price-case" data-pulse-early="${q.at}">${summary}
    <div class="row"><span>首报 v${q.version} · 收盘 ${px(q.close)}</span><span>截至此刻试算未发</span></div></article>`
  const result=path?`<b class="${tone(path.move)}">${path.move>0?'顺向':'未顺向'} ${signed(path.move*10000,2)} bp</b>`:
    t<r.at+30*M?'未满 30 分钟':'无连续价格'
  return `<article class="price-case" data-pulse-early="${q.at}" data-pulse-at="${r.at}">${summary}
    <div class="row"><span>${esc(r.action)} · ${wait?'晚 '+wait+' 分':'与原报同时'}${r.earlyVersion!==r.version?' · 已换版':''}</span>
    <b>${go(r.at,false,'试算 '+time(r.at))}</b></div>
    <div class="row"><span>${esc(state)}${lead!=null?' · 早 '+lead+' 分':''}${outcome?' '+go(outcome.at):''}</span><span>${result}</span></div>
    <details><summary>核对收盘、结构与取价</summary>
    <div>原快验 v${q.version} 收盘 ${px(q.close)} · 试算 v${r.version} 收盘 ${px(r.close)}${r.ready?'':' · 未预热，分组不计分'}</div>
    <div>主钟 ${go(r.mainAt,true)}　极值柱开盘 ${local(r.extreme)} · 结构价 ${px(r.price)}</div>
    ${r.standardHigh!=null?`<div>标准尾柱 ${px(r.standardLow)} 至 ${px(r.standardHigh)} · 分钟收盘 ${px(r.close)} ${r.side>0?'跌破下沿':'突破上沿'}</div>`:''}
    ${r.peak!=null?`<div>跟踪${r.side>0?'高':'低'}点 ${px(r.peak)} · 前分钟${r.side>0?'低':'高'}点 ${px(r.edge)} · 回撤 ${num((r.peak-r.close)*r.side/r.earlyAtr,3)} ATR</div>`:''}
    ${outcome?`<div>结构处置 ${esc(outcome.reason)}</div>`:''}
    ${path?`<div>次开 ${px(path.entry)} → 第 30 分收 ${px(path.finish)}　${go(path.at)}</div>`:''}
    ${slower?`<div>晚两分取价 ${px(slower.entry)} · 同截止 ${late(slower,r,true)} bp · 等长 ${late(slower,r,false)} bp　${go(slower.at)}</div>`:''}
    <div>${esc(r.id)}</div></details></article>`
}

function exportBook(rows,view,b,trial){
  const boundary=trial==='edge'
  const header=['合约','截止北京时间','编号','点型','跟随','原快验','原版','原收盘','原分支','原行情','分钟试算','发报原因',
    '主钟','试算版','试算收盘','极值柱开盘','结构价','等待分钟','处置状态','处置收盘','提前分钟','次开','第30分收','有向bp',
    '第三分开','迟两分同截止bp','迟两分等长bp','延迟观测收盘','试算版本']
  if(boundary)header.push('标准高','标准低')
  const data=rows.map(({q,r,state,outcome,wait,lead,path,slower})=>[view.quote.id,local(b.closed),q.id,q.name,q.follow,
    local(q.at),q.version,q.close,branch(q),q.regime,r?local(r.at):'',r?.action,r?local(r.mainAt):'',r?.version,r?.close,
    r?local(r.extreme):'',r?.price,wait,state??'截至此刻试算未发',outcome?local(outcome.at):'',lead,path?.entry,path?.finish,
    path?(path.move*10000).toFixed(6):'',slower?.entry,...['same','finish'].map(k=>slower?((slower[k]/slower.entry-1)*r.side*10000).toFixed(6):''),
    slower?local(slower.at):'',view.minuteTape[trial].version,...(boundary?[r?.standardHigh,r?.standardLow]:[])])
  const text=[header,...data].map(line=>line.map(v=>'"'+String(v??'').replaceAll('"','""')+'"').join(',')).join('\r\n')
  download(coin(view.quote.id)+(boundary?'-逐分试算-收盘越界-':'-逐分试算-')+b.closed+'.csv',new Blob(['\ufeff',text],{type:'text/csv;charset=utf-8'}))
}

export function showPulse(view,b){
  const trial=view.minuteTape.edge?mode:'clock'
  const boundary=trial==='edge'
  const rows=pulseRows(view,b.closed,trial)
  const option=(id,title)=>`<button data-pulse-mode="${id}" aria-pressed="${trial===id}" class="${trial===id?'active':''}">${title}</button>`
  dialog(coin(view.quote.id)+' · 五分钟快验逐分试算',`<section id="pulseBook" class="price-study">
    <div class="row"><b>截至 ${local(b.closed)}</b><button id="pulseCSV" class="link" ${rows.length?'':'disabled'}>导出已见记录 ${icon('download')}</button></div>
    ${view.minuteTape.edge?`<div class="pills price-mode">${option('clock','分钟反转')}${option('edge','收盘越界')}</div>`:''}
    <p>近 7 天 · 北京时间。五分钟首报出现就列出。${boundary?'收盘越界':'分钟反转 R1'}按实际一分钟收盘显示，可能换版或一直未发。点击时间可回放。</p>
    <details class="price-notes"><summary>如何核验提前与价格</summary>
    <p>分型初现立即报。${boundary?'仍为精选延伸且净空为正时，买点观察接下来四个已收分钟。各分钟最高都低于标准尾柱最高，且本分钟收盘低于尾柱最低才试报。卖点相反。后续包含仍可能改变分型。':'延伸后买点跟踪分钟最高，出现更低的最高价、收盘跌破上一分钟低点且回撤至少 0.5 ATR 才报，卖点相反。'}五分钟反向分型先到也报。柱内触及原极值，暂停到下一主钟复核。主图保留一分钟本身的缠论结构。</p>
    <p>在 240 分钟内同极值正式确认才计提前。价格按下一分钟开盘到第 30 分钟收盘，买涨卖跌为顺向。晚两分取价的两项在第 32 分钟同时显示。未扣费用，仅作历史对照。${esc(view.minuteTape[trial].version)}</p></details>
    ${rows.map(x=>item(x,b.closed)).join('')||'<p>此处还没有已见的首报或分钟记录。</p>'}
    </section>`)
  $('pulseCSV').onclick=()=>exportBook(rows,view,b,trial)
  $('pulseBook').querySelectorAll('[data-pulse-mode]').forEach(el=>el.onclick=()=>{
    if(el.dataset.pulseMode===trial)return
    selectPulse(el.dataset.pulseMode)
    if($('minutePulse'))$('minutePulse').innerHTML=buttonText(view,b)
    showPulse(view,b)
  })
}
