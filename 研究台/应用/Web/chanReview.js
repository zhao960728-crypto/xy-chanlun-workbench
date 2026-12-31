import { $, local, time, tf, num, rate, px, pct, coin, tone, esc, icon, dialog } from './common.js'
import { noticeState } from './boardData.js'

const stages=[
  ['first','原始首报','每个编号首个收盘仍然有效的候选。之后出现的修订会保留在原始记录。'],
  ['enhanced','首报增强','仅在首报当根检查结构，收盘已沿提示方向离开极值至少 1.5 ATR。'],
  ['selected','精选预判','反向标准 K 线跨距至少 4，越过分型邻域并保持区间极值。类二须通过上级线段检查。'],
  ['quick','快验','精选条件下离开极值至少 2.5 ATR，或满足分离条件的反向分型初现且离开至少 1.25 ATR。']
]
const label=r=>r.quick?'快验':r.selected?'精选':r.enhanced?'增强':'首报'
const jump=at=>`<button class="link" data-event="${at}">${local(at)} ${icon('right')}</button>`
const median=values=>{
  if(!values.length)return '—'
  values.sort((a,b)=>a-b)
  return (values[Math.floor((values.length-1)/2)]+values[Math.floor(values.length/2)])/2+' 根'
}

export function reviewButton(view,b){
  const last=view.chanLog.notices[b.noticed-1]
  const state=last && noticeState(view,last,b.closed)
  const what=last?`<b class="${tone(last.side)}">${label(last)} ${esc(last.name)}</b> ${state.hit?'早 '+state.lead+' 根':state.label}`:'暂无提示'
  return `<button id="chanReview" title="${last?'最近提示 '+local(last.at)+' · ':''}查看精选、快验与撤销，按当时收盘回放">
    <span>${what}${last?`<small>提示收盘 ${time(last.at)}</small>`:''}</span><span>逐根核验 ${icon('right')}</span></button>`
}

// 即使相邻柱太密无法排下全部标签，光标下本柱仍可逐项查看。正式点与提示保留不同身份。
export function currentPoints(b){
  const entries=[
    ...b.current.filter(r=>r.phase==='确认').map(r=>{
      const p=b.priceSignals?.find(s=>s.formal && s.id===r.id && s.version===r.version)
      return [r,['确认',p?.aligned?'同向':'',p?.split?.both?'双段':''].filter(Boolean).join(' · ')]
    }),
    ...b.notices.filter(r=>r.selected||r.quick).map(r=>{
      const first=r.quick && b.priceSignals?.find(p=>p.quick && p.id===r.id && p.version===r.version && p.follow===r.follow)
      return [r,r.selected&&r.quick?'精选 · 快验':label(r),first?(first.extension?'延伸':'分型'):'']
    }),
    ...(b.priceSignals??[]).filter(r=>r.watch).map(r=>[r,'方向观察']),
    ...b.current.filter(r=>r.preview).map(r=>[r,r.phase==='修订'?'修订':'预判'])
  ]
  if(!entries.length)return ''
  return `<div class="current-points"><small>本柱</small>${entries.map(([r,txt,branch])=>
    `<span class="${tone(r.side)}" title="结构价 ${px(r.price)} · 收盘 ${px(r.close)}">${txt} ${esc(r.name)} v${r.version}${branch?' · '+branch:''}</span>`).join('')}</div>`
}

function describe(view,b,r){
  const state=noticeState(view,r,b.closed)
  const end=state.known
  const move=state.direction
  const raw=view.chanLog.notices.find(x=>x.first && x.id===r.id && x.follow===r.follow && x.at<r.seen)
  const text=r.crosses?'试算成笔将跨过上级段端点':r.quick && r.opposite?'反向分型初现，右翼未封口':
    r.quick?'反向延伸达 2.5 ATR':r.selected?'反向延伸越过分型邻域':r.enhanced?'首报当根幅度达标':'首个有效候选'
  return `<article class="event-detail" data-notice="${r.at}">
    <div class="row"><b class="${tone(r.side)}">${esc(r.name)} v${r.version} · ${state.label}${state.hit?' · 早 '+state.lead+' 根':''}</b>
    ${jump(r.at)}</div>
    <p>${stages.filter(([k])=>r[k]).map(([,n])=>n).join(' / ')}　收盘 ${px(r.close)}　距极值 ${num(r.move,3)} ATR<br>
    ${text} · 标准跨距 ${r.span} · 极值后 ${r.age} 根</p>
    <div class="row">当版预判 · 结构价 ${px(r.price)} ${jump(r.seen)}</div>
    ${raw?`<div class="row">原始首报 · ${raw.price===r.price && raw.extreme===r.extreme?'同极值换版':'已换极值'} ${px(raw.price)} ${jump(raw.at)}</div>`:''}
    ${end?`<div class="row">${esc(end.status)} ${jump(end.at)}</div>${state.hit?'':'<small>'+esc(end.reason)+'</small>'}`:''}
    ${move?`<div class="row"><span title="次根开盘 ${px(move.open)} → 第六根收盘 ${px(move.close)}">六根方向变化　<b class="${tone(move.move)}">${pct(move.move,3)}</b></span>${jump(move.at)}</div>`:''}
    ${state.interrupted?'<small>观察期有行情缺口，本条不计入统计。</small>':''}
    <details><summary>极值和编号</summary>极值柱开盘 ${local(r.extreme)} · 跟随层级 ${r.follow}<br>${esc(r.id)}</details>
    </article>`
}

export function showReview(view,b,filter='quick',scope='recent',status='all'){
  const items=view.chanLog.notices.slice(0,b.noticed).reverse()
  const group=items.filter(r=>r[filter] && (scope==='recent' || r.at>=view.rows[0].closed))
  const mature=group.filter(r=>noticeState(view,r,b.closed).mature)
  const excluded=group.filter(r=>noticeState(view,r,b.closed).interrupted).length
  const hits=mature.map(r=>noticeState(view,r,b.closed)).filter(s=>s.hit)
  const directions=mature.map(r=>noticeState(view,r,b.closed).direction).filter(Boolean)
  const favorable=directions.filter(r=>r.move>0).length
  const visible=group.filter(r=>{
    const s=noticeState(view,r,b.closed)
    return status==='all' || (status==='miss' && !s.interrupted && !s.hit && (s.known||s.expired)) ||
      (status==='open' && !s.interrupted && !s.known && !s.expired) || (status==='gap' && s.interrupted)
  })
  const choice=(k,n,on)=>`<button data-choice="${k}" class="${on?'active':''}" aria-pressed="${on}">${n}</button>`
  const score=mature.length?rate(hits.length/mature.length):'—'
  dialog(`逐根核验 · ${coin(view.quote.id)} ${tf(view.tf)}`,`<div class="chan-study">
    <div class="pills">${stages.map(([k,n])=>choice(k,n,k===filter)).join('')}</div>
    <p>${stages.find(([k])=>k===filter)[2]} 所有提前提示都可能失效。</p>
    <div class="chan-score"><span>原极值确认<b>${score}</b></span><span>命中 / 满 48 根<b>${hits.length} / ${mature.length}</b></span>
      <span>命中中位提前<b>${median(hits.map(s=>s.lead))}</b></span></div>
    <p>同期六根顺向 <b>${directions.length?rate(favorable/directions.length)+'（'+favorable+'/'+directions.length+'）':'—'}</b>，按次根开盘至第六根收盘，卖点取反，无费用。<br>
    截至 ${local(b.closed)} 北京时间，未满 48 根的 ${group.length-mature.length-excluded} 条${excluded?'及中断的 '+excluded+' 条':''}不计入统计。只认同一极值且中途未撤销的确认。确认率不代表价格顺向率。</p>
    <div class="row filters"><div class="pills">${choice('all','全部',status==='all')}${choice('open','待确认',status==='open')}${choice('miss','失效',status==='miss')}${excluded||status==='gap'?choice('gap','中断',status==='gap'):''}</div>
      <label><input type="checkbox" id="onlyChart" ${scope==='chart'?'checked':''}>仅图内</label></div>
    <p>${scope==='chart'?'图内':'图内及此前最近 64 条提示'} · 显示 ${visible.length} 条 · 点击时间回放</p>
    ${visible.map(r=>describe(view,b,r)).join('')||'<div class="empty">该组暂无提示</div>'}
    <small>${esc(view.chanLog.version)} · 每个编号各阶段只提示一次</small></div>`)
  $('popbody').querySelectorAll('[data-choice]').forEach(el=>el.onclick=()=>{
    const key=el.dataset.choice
    if(stages.some(([k])=>key===k))showReview(view,b,key,scope,status)
    else showReview(view,b,filter,scope,key)
  })
  $('onlyChart').onchange=e=>showReview(view,b,filter,e.target.checked?'chart':'recent',status)
}
