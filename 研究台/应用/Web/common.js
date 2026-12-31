import { phaseLabel } from './boardData.js'
export const $ = key => document.getElementById(key)
const paths = {
  bars:'M5 3v5m0 8v5M2.5 8h5v8h-5zM12 1v3m0 10v4M9.5 4h5v10h-5zM19 7v4m0 7v4m-2.5-11h5v7h-5z',
  chart:'M3 3v18h18M7 16v-3m5 3V9m5 7V6M6 9l5-5 4 1 5-3',
  flow:'M3 18l6-7 4 4 8-10m-6 0h6v6',
  chevron:'M6 9l6 6 6-6',right:'M9 5l7 7-7 7',left:'M15 5l-7 7 7 7',
  sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5M18.5 18.5 20 20M20 4l-1.5 1.5M5.5 18.5 4 20',
  moon:'M20.8 14.5A9.4 9.4 0 0 1 9.5 3.2a9.4 9.4 0 1 0 11.3 11.3Z',
  camera:'M3 6.5h4l1.8-3h6.4l1.8 3h4q1 0 1 1v11q0 1.5-1.5 1.5h-17Q2 20 2 18.5v-11q0-1 1-1M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  expand:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  reload:'M3 11a9 9 0 0 1 16-5l2 3m0-6v6h-6M21 13a9 9 0 0 1-16 5l-2-3m0 6v-6h6',
  home:'M3 11l9-8 9 8m-16-1v10h5v-6h4v6h5V10',
  x:'M6 6l12 12M6 18 18 6',play:'M6 3v18l14-9z',pause:'M9 4v16m6-16v16',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  sliders:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  monitor:'M3 4h18v13H3zM12 17v4m-4 0h8',up:'M5 19 19 5M8 5h11v11',down:'M5 5l14 14M8 19h11V8',
  flat:'M4 12h16m-6-6 6 6-6 6',check:'M4 12l5 5L20 6',
  info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.5'
}
export const icon = k=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[k]}"/></svg>`
export function icons(){
  document.querySelectorAll('[data-icon]').forEach(el=>el.outerHTML=icon(el.dataset.icon))
  document.querySelectorAll('.icon[title]').forEach(el=>el.setAttribute('aria-label',el.title))
}
const key = 'xy-ticket'
const token = location.hash.slice(1) || sessionStorage.getItem(key)
if (location.hash) {
  sessionStorage.setItem(key, token)
  history.replaceState(null,'','/')
}
export async function api(endpoint,body,signal,raw=false) {
  const init={headers:{'X-XY-Session':token},signal}
  if(body) Object.assign(init,{method:'POST',headers:{...init.headers,'Content-Type':'application/json'},body:JSON.stringify(body)})
  const r=await fetch('/api/'+endpoint,init)
  if(r.status===403) throw Error('本地会话已失效，请从研究台重新打开')
  if(raw&&r.ok)return r.text()
  const d=await r.json()
  if(!r.ok) throw Error(d.error || '数据读取失败')
  return d
}
export const periods=[1,5,15,30,60,240,1440]
export const tf=x=>({60:'1小时',240:'4小时',1440:'日线'}[x]||x+'分钟')
export const spanName=n=>n%1440===0?n/1440+'天':n%60===0?n/60+'小时':n+'分钟'
export const periodButtons=(value)=>periods.map(p=>`<button data-tf="${p}" class="${p===value?'active':''}">${tf(p).replace('分钟','分')}</button>`).join('')
export const num=(v,d=2)=>v==null || !Number.isFinite(v)?'—':v.toLocaleString('en-US',{maximumFractionDigits:d,minimumFractionDigits:d})
export const px=v=>num(v,v>=10000?1:2)
export const signed=(v,d=2)=>v==null?'—':(v>0?'+':'')+num(v,d)
export const pct=(v,d=2)=>v==null?'—':signed(100*v,d)+'%'
export const rate=(v,d=1)=>v==null?'—':num(100*v,d)+'%'
export const tone=v=>v>0?'pos':v<0?'neg':'neutral'
export const val=(v,s)=>`<b class="${tone(v)}">${s}</b>`
export const local=t=>t==null?'—':new Date(t+28800000).toISOString().slice(0,16).replace('T',' ')
export const time=t=>t==null?'—':local(t).slice(5)
export const inputTime=t=>local(t).replace(' ','T')
export const coin=id=>id.split('-')[0]
export const mode=id=>id.endsWith('SWAP')?'永续':'现货'
export const pair=id=>`<span class="coin ${coin(id)}">${coin(id)==='BTC'?'₿':'Ξ'}</span><strong>${coin(id)}/USDT</strong><span class="badge">${mode(id)}</span>`
export const esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]))
let noticeTimer
export function toast(s){
  $('notice').textContent=s
  $('notice').hidden=false
  clearTimeout(noticeTimer)
  noticeTimer=setTimeout(()=>$('notice').hidden=true,4400)
}
export function dialog(title,body){
  $('popname').textContent=title
  $('popbody').innerHTML=body
  $('popup').showModal()
  $('popbody').scrollTop=0
}
export function download(name,blob) {
  const url=URL.createObjectURL(blob)
  const a=document.createElement('a')
  a.href=url
  a.download=name
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(()=>URL.revokeObjectURL(url),30000)
}
export function signalList(items){
  return items.length ? items.map(r=>`<button class="event" data-event="${r.at}" title="${esc(r.evidence)}">
    <span class="flag ${r.phase==='确认前筛除'||r.phase==='撤销'?'muted':tone(r.side)}">${esc(r.name)}</span>
    <span>${esc(phaseLabel(r))} <small>v${r.version}</small></span>
    <time>${time(r.at)}</time>${icon('right')}</button>`).join(''):'<div class="empty">此时尚无可见信号</div>'
}
export function showEvents(events,filter='all',scope='图内及此前最近 80 条'){
  const options=[['all','全部'],['confirmed','正式确认'],['preview','预判与修订'],['removed','撤销与筛除']]
  const selected=events.filter(e=>filter==='all'||(filter==='confirmed'?e.phase==='确认':filter==='preview'?['候选','修订'].includes(e.phase):['撤销','确认前筛除'].includes(e.phase)))
  dialog('信号记录',`<div class="pills">${options.map(([k,name])=>`<button data-filter="${k}" class="${k===filter?'active':''}">${name}</button>`).join('')}</div>
  <p>按可见或变更时间倒序，${esc(scope)}中共 ${selected.length} 条。点击时间回放。结构价仅用于定位极值，收盘价不代表成交价。</p>
  ${selected.map(r=>`<article class="event-detail"><div class="row"><b class="${tone(r.side)}">${esc(r.name)} · ${r.phase} v${r.version}</b>
  <button class="link" data-event="${r.at}">${local(r.at)} ${icon('right')}</button></div>
  <p>当时收盘 <b>${px(r.close)}</b>${phaseLabel(r)!==r.phase?' · 同一收盘已替换，未标作有效预判':''}<br>极值柱开盘 ${local(r.extreme)}　结构价 ${px(r.price)}</p>${esc(r.evidence)}</article>`).join('')||'<p>这一组暂无记录</p>'}`)
  $('popbody').querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>showEvents(events,b.dataset.filter,scope))
}
