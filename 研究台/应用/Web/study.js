import { $, api, dialog, download, esc, icon, local, num, pct, periodButtons, px, rate, signed, tf, time, tone, val } from './common.js'
import { riskPanel, comparison, goal, coverage } from './cross.js'

const defaults={days:90,capital:100,fee:4.5,slip:2,funding:1,risk:.5,atr:1.5,reward:2,hold:12,sample:'all',direction:'both'}
const fields=[
  ['capital','起始资金 · USDT',10,100000000,.01],['risk','单笔风险上限 · %',.01,10,.01],
  ['fee','单边手续费 · bp',0,100,.1],['slip','单边滑点 · bp',0,100,.1],
  ['atr','止损 · ATR 倍数',.1,10,.1],['reward','止盈 · 风险倍数',.1,10,.1],
  ['hold','最长持仓 · K 线根数',1,240,1],['funding','永续资金费 · bp / 8h',-100,100,.1]
]
let params={...defaults,days:365},chosen='stable',lastKey,experiment,page=0,filter='all',selectedDay=-1
const samples={all:'历史全段',early:'前 70% · 调参',late:'后 30% · 复核'}
let combo=true,guarded=false,growth='strict',cost='same',rawData,comboDays=365,singleDays=90
export const isPairMode=()=>combo
const growthNames={strict:'激进 · 严格成交',priority:'激进 · 欧易长线优先',boost:'激进 · 长线增配试验',restart:'激进 · 跨起点试验',controlled:'激进 · 控回撤',annual:'激进 · 年度百倍实验'}
const edition=p=>p.aggressive?p.aggressiveVersion+'-'+p.aggressive+'-'+p.revision:p.revision
export function clearStudy(){lastKey=null}
const colors={confirmed:'accent',preview:'blue',ema:'gold',breakout:'violet',stable:'accent',aggressive:'gold',shortOnly:'blue',fastHigh:'blue'}
const costs={same:'常规成本',stress:'高成本',delay:'延迟 1 分钟','stress-delay':'高成本 + 延迟 1 分钟'}
const directions={both:'双向',long:'仅多',short:'仅空'}
const opts=(obj,active)=>Object.entries(obj).map(([k,v])=>`<option value="${k}" ${String(active)===k?'selected':''}>${v}</option>`).join('')
function settings(swap,reload,show=params){
  dialog('模拟参数',`<form id="edit"><div class="inputs">
    ${fields.filter(([k])=>swap||k!=='funding').map(([k,n,min,max,step])=>`<label>${n}<input name="${k}" type="number" required min="${min}" max="${max}" step="${step}" value="${show[k]}"></label>`).join('')}
    <label>交易方向<select name="direction">${opts(swap?directions:{long:'仅多'},swap?show.direction:'long')}</select></label>
    </div>
    <p>1 bp = 0.01%。同一时刻只持一仓，名义金额最多为当前净值的 1 倍。风险按止损与往返成本估算，跳空会使亏损超出估算。</p>
    <div class="dialogactions"><button type="button" class="btn" id="reset">恢复默认</button>
    <button type="button" class="btn" id="stress">高成本测试</button><button class="btn primary">应用并复算</button></div></form>`)
  $('reset').onclick=()=>settings(swap,reload,defaults)
  $('stress').onclick=()=>{
    $('edit').elements.fee.value=5
    $('edit').elements.slip.value=4
  }
  $('edit').onsubmit=e=>{
    e.preventDefault()
    for(const [k,v] of new FormData(e.target))params[k]=k==='direction'?v:Number(v)
    $('popup').close()
    reload()
  }
}
function controls(ctx,reload){
  const swap=ctx.market.endsWith('SWAP')
  $('study').innerHTML=`<div class="pagebar card">
    <div class="group"><select id="model" aria-label="策略组">${opts({portfolio:'双周期 · 永续',single:'单市场对照'},combo?'portfolio':'single')}</select>
    ${combo?`<select id="budget" aria-label="稳健组仓位">${opts({standard:'稳健 · 标准仓位',guard:'稳健 · 跨年控仓'},guarded?'guard':'standard')}</select>
      <select id="growth" aria-label="激进组策略">${opts(growthNames,growth)}</select>
      <span class="muted pairTerms">BTC + ETH · 100 U · 50× 全仓</span>`:`<div class="periods">${periodButtons(ctx.tf)}</div>`}</div>
    <div class="group">
      <select id="days" aria-label="回测天数">${opts(Object.fromEntries([7,14,30,60,90,180,365,390].map(n=>[n,'近 '+n+' 天'])),params.days)}</select>
      <select id="sample" aria-label="样本分段">${opts(samples,params.sample)}</select>
      ${combo?`<select id="cost" aria-label="成本场景">${opts(costs,cost)}</select>`:`<button class="btn" id="studySettings">${icon('sliders')}参数</button>`}
      <button class="btn primary" id="rerun">${icon('reload')}复算</button>
    </div>
    </div><div id="results" aria-live="polite"><div class="empty">正在按分钟回放开仓与退出…</div></div>`
  $('days').onchange=e=>{params.days=+e.target.value;reload()}
  $('sample').onchange=e=>{params.sample=e.target.value;reload()}
  $('model').onchange=e=>{if(combo)comboDays=params.days;else singleDays=params.days
    combo=e.target.value==='portfolio';params.days=combo?comboDays:singleDays
    chosen=combo?'stable':'confirmed';reload()}
  if(combo){
    $('budget').onchange=e=>{guarded=e.target.value==='guard';chosen='stable';reload()}
    $('growth').onchange=e=>{growth=e.target.value;chosen='aggressive';reload()}
    $('cost').onchange=e=>{cost=e.target.value;reload()}
  }else $('studySettings').onclick=()=>settings(swap,reload)
  $('rerun').onclick=()=>{lastKey=null;reload()}
}

export async function showStudy(ctx,reload,signal){
  controls(ctx,reload)
  const req=combo?{at:ctx.pairAt,days:params.days,sample:params.sample,cost,revision:guarded?ctx.guardVersion:ctx.portfolioVersion}:{...params,market:ctx.market,tf:ctx.tf,at:ctx.at}
  if(combo)Object.assign(req,{aggressive:growth,aggressiveVersion:growth==='priority'?(ctx.priorityVersion||'XY-R2.6.0'):growth==='boost'?(ctx.boostVersion||'XY-R2.5.0'):['strict','restart'].includes(growth)?ctx.strictVersion:ctx.growthVersion})
  const key=JSON.stringify(req)
  if(key!==lastKey){
    let raw
    try{raw=await api(combo?'portfolio':'study',req,signal,true)}
    catch(e){
      if(signal.aborted)return
      $('results').innerHTML=`<div class="empty card">${esc(e.message)}<br>当前设置为 ${tf(req.tf||5)} · ${req.days} 天，需另有 ${combo?'双币 60 分钟':'50 根完整周期'}预热。
        ${combo?'<br><button class="link" id="pairSync">核对双币行情</button>':''}</div>`
      if(combo)$('pairSync').onclick=()=>$('data').click()
      return
    }
    if(signal.aborted)return
    rawData=raw;experiment=JSON.parse(raw);lastKey=key;selectedDay=-1;page=0;filter='all'
  }
  render(ctx)
}
function render(ctx){
  const {runs,parameters:p,start,end}=experiment
  const behind=combo&&p.at<Math.floor((ctx.fixed?ctx.at:Date.now())/300000)*300000
  $('results').innerHTML=`<article class="card">
    <div class="titlebar"><div><h2>${combo?'长短线 · ':''}开单频率与净收益</h2><span>${local(start)} — ${local(end)} · 北京时间 · ${tf(p.tf)} · ${directions[p.direction]}${combo?(p.aggressive?' + 多周期':' + 12 小时 / 日线')+' · 共同收盘 · '+costs[p.cost]:''}</span></div>
    <div class="group">${behind?`<button class="link amber" id="pairSync">共同收盘仅至 ${local(p.at)} · 核对行情</button>`:''}
    <button id="exportStudy" class="btn">${icon('download')}导出复算数据</button></div></div>
    ${combo?comparison(experiment,chosen):`<div class="scroll"><table class="summary"><thead><tr>${['策略','开单 / 天','净收益 U','收益率','总开单','无单天数','胜率','单均净额 U','最大回撤',''].map(v=>`<th>${v}</th>`).join('')}</tr></thead><tbody>
    ${runs.map(r=>`<tr data-rule="${r.id}" class="${chosen===r.id?'selected':''}">
      <td><button class="rule"><i style="background:var(--${colors[r.id]})"></i>${esc(r.name)}</button></td>
      <td><b>${num(r.daily,combo?3:2)}</b></td><td>${val(r.net,signed(r.net,combo?5:2))}</td><td>${val(r.net,pct(r.net/p.capital,combo?3:2))}</td>
      <td>${r.entries}</td><td>${r.dates.length-r.activeDays}</td><td>${rate(r.winRate)}</td>
      <td>${signed(r.average,combo?6:3)}</td><td>${rate(r.drawdown,2)}</td>
      <td>${icon('right')}</td></tr>`).join('')}</tbody></table></div>`}
    <div class="footnote"><span>本金 ${num(p.capital,2)} U　手续费 ${p.fee} bp / 边　${combo?'限价穿价 '+p.through+' bp · 主动成交滑点 '+p.slip+' bp':'滑点 '+p.slip+' bp / 边'}　${combo?'按结算记录扣收资金费':p.market.endsWith('SWAP')?'资金费 '+p.funding+' bp / 8h':'现货仅做多'}</span>
    <button class="link" id="rules">${icon('info')}成交假设与样本</button></div></article>
    <div id="studyDetail"></div>`
  $('exportStudy').onclick=()=>download(p.market+'-'+p.tf+'m-'+end+'-'+p.sample+(combo?'-'+p.days+'d-'+p.cost+'-'+edition(p):'')+'.json',new Blob([rawData],{type:'application/json'}))
  if(behind)$('pairSync').onclick=()=>$('data').click()
  $('rules').onclick=()=>dialog('成交假设与样本',`<p>${experiment.version} · ${experiment.engine}</p>
    <p>${esc(experiment.sampleNote)} 分段点为 ${local(experiment.split)}，按完整天向下取整。两段独立以相同本金开始。</p>
    <p>${esc(experiment.execution)}</p><p>${experiment.strict?'稳健预热自 '+local(experiment.warmupFrom)+'，激进指标自 '+local(experiment.strict.historyFrom)+'。':'预热起点 '+local(experiment.warmupFrom)+'。'}${combo?
      `限价单至少穿价 ${p.through} bp，主动开平仓各按 ${p.slip} bp 滑点处理。${p.delay?'首分钟跳过，延迟开盘越过限价则放弃。':''}</p>
        <h3>标记价与资金费覆盖</h3><p>${coverage(experiment)}<br>若有缺口，缺失的标记价按成交价格估算，缺失的结算按每 8 小时 1 bp 估算。</p>
        <h3>两组风险预算</h3><p>长短线共用 100 U。持仓数量向下取整，50 倍只用于计算保证金。期内不追加本金。<br>
        ${p.plans.map((t,i)=>`${i?'激进':'稳健'}组在日损达到 ${num(t.dailyLimit/100,1)}% 或连亏 ${t.streak} 笔时停止新增。${i&&experiment.strict?'进入仓位计算前先留足现有持仓的止损风险。距峰值 '+num(p.aggressiveSpec.budgetBp/100,2)+'% 的可用额度不足一手时停开。':t.budget?
          '控仓从开单时就按距 10% 回撤线的余量限制仓位，余量不足一份会停单。':
          t.brakeStart===0?'未启用按回撤缩仓。':'回撤达 '+num(t.brakeStart/100,2)+'% 时开始缩仓。'}`).join('<br>')}
        跳空可能超出预算，强平后停止模拟。</p>
        <h3>信号与成交规则</h3><p>${esc(experiment.strategy)}`:
      `止损 ${p.atr} ATR，止盈 ${p.reward}R，最长 ${p.hold} 根，单笔风险预算 ${p.risk}%。`}</p>
    <p>决策用已收盘数据。${combo?'成交时间按入场分钟标记。':'开仓时间是下一分钟开盘。'}平仓时间按触发分钟的收盘标记。胜率按净额大于零的交易计算。</p>
    <p>分钟输入 SHA-256<br><code>${esc(combo?JSON.stringify(experiment.dataSha256):experiment.dataSha256)}</code></p>`)
  document.querySelectorAll('[data-rule]').forEach(el=>el.onclick=()=>{
    chosen=el.dataset.rule;page=0;filter='all';selectedDay=-1;render(ctx)
  })
  details()
}
function referenceFor(r){
  return experiment.runs.find(t=>t.id===(r.id==='stable'?'shortOnly':'fastHigh'))
}
const referenceName=()=> '只做短线'
function nearestPoint(pts,at,hint=-1){
  if(!pts?.length)return null
  if(hint>=0&&hint<pts.length&&pts[hint]?.at===at)return pts[hint]
  let i=pts.findIndex(x=>x.at>=at)
  if(i<0)return pts[pts.length-1]
  if(i>0&&at-pts[i-1].at<pts[i].at-at)i--
  return pts[i]
}
function attribution(r){
  const header=['币种与开仓依据','总开单','开单 / 天','胜率','滑点前毛额','主动滑点','手续费','资金费净支出','净收益']
  const a=r.costs
  const row=t=>`<tr><td>${esc(t.name)}</td><td>${t.entries}</td><td>${num(t.entries/r.dates.length,3)}</td>
    <td>${rate(t.entries?t.wins/t.entries:null)}</td><td>${signed(t.beforeSlip,5)}</td>
    <td>${num(t.slippage,5)}</td><td>${num(t.fees,5)}</td><td>${signed(t.funding,5)}</td><td>${val(t.net,signed(t.net,5))}</td></tr>`
  return `<article class="card" id="routes">
    <div class="titlebar"><h3>分路净收益 · U</h3><span>滑点前毛额 − 主动滑点 − 手续费 − 资金费净支出 = 净收益</span></div>
    <div class="scroll"><table><thead><tr>${header.map(h=>`<th>${h}</th>`).join('')}</tr></thead>
      <tbody>${a.routes.map(row).join('')}</tbody><tfoot>${row({...r,name:'合计',beforeSlip:a.beforeSlip,slippage:a.slippage})}</tfoot></table></div>
    <div class="footnote"><div>合计成本 ${num(a.totalCost,5)} U · 资金费为负表示净收取。限价穿价是成交条件，不另扣滑点。
      ${a.turnover?`<br>保持成交不变，开平每边再扣 2 bp，净收益 ${val(a.netWithExtra2Bp,signed(a.netWithExtra2Bp,5)+' U')}。
        每边${a.breakEvenExtraBp>=0?'再增加':'需减少'} ${num(Math.abs(a.breakEvenExtraBp),2)} bp 成本时收支平衡。`:''}</div></div></article>`
}
function details(){
  const r=experiment.runs.find(x=>x.id===chosen),p=experiment.parameters
  const reference=combo?referenceFor(r):null
  const most=Math.max(1,...r.dates.map(d=>d.entries))
  const parts=[['信号 / 占仓 / 拦截',r.signals+' / '+r.busy+' / '+r.rejected],['多单 / 空单',r.longs+' / '+(r.entries-r.longs)],
    ['成交毛盈亏',signed(r.gross,combo?4:2)+' U'],['手续费',num(r.fees,combo?4:2)+' U'],['资金费净支出',signed(r.funding,combo?4:2)+' U'],['期末净值',num(p.capital+r.net,combo?4:2)+' U']]
  if(combo){
    parts.splice(2,1,['滑点前毛额',signed(r.costs.beforeSlip,5)+' U'],['主动成交滑点',num(r.costs.slippage,5)+' U'])
    parts.splice(1,0,['发单 / 未成交',r.quotes+' / '+(r.quotes-r.entries)],['BTC / ETH 开仓',r.trades.filter(t=>t.market.startsWith('BTC')).length+' / '+r.trades.filter(t=>t.market.startsWith('ETH')).length])
  }
  $('studyDetail').innerHTML=`${combo?goal(experiment,r):''}<div class="detailgrid">
    <article class="card equity"><div class="row"><h3>${esc(r.name)} · 账户净值</h3><span class="muted">${reference?`<span style="color:var(--${colors[reference.id]})">┄ ${referenceName(r)}</span>　`:''}单位 USDT</span></div>
    <div class="curve">${curve(r,reference)}<div id="curveTip" hidden></div></div>
    <div class="row"><h3>每日开单</h3><small>最多 ${Math.max(0,...r.dates.map(d=>d.entries))} 笔 / 天 · 点击柱形筛选成交</small></div>
    <div class="hist">${r.dates.map((d,i)=>`<button aria-label="${local(d.begin)} 起 ${d.entries} 单" data-day="${i}" title="${local(d.begin)} 起 24 小时　${d.entries} 笔　${signed(d.net,combo?5:2)} U"><i style="height:${Math.max(3,d.entries/most*100)}%;background:var(--${d.entries?'blue':'line'})"></i></button>`).join('')}</div>
    <div class="row"><small>${local(experiment.start)}</small><small>${local(experiment.end)}</small></div>
    ${combo&&r.costs.windows30>1?`<div class="periodStats" title="逐日滚动，按开仓日归集最终净额。区间有重叠，未重置本金。">
      <span>滚动 30 天 · 共 ${r.costs.windows30} 段</span><span>日均达标 ${r.costs.frequency30} 段</span>
      <span>盈利 ${r.costs.profitable30} 段</span><span>两者兼有 ${r.costs.both30} 段</span></div>`:''}</article>
    <article class="card breakdown"><h3>开仓与成本</h3><p class="copy">${esc(r.description)}</p>
    ${parts.map(([k,v])=>`<div class="row"><span>${k}</span><b>${v}</b></div>`).join('')}</article>
    </div>${combo?riskPanel(experiment,r)+attribution(r):''}<article class="card" id="fills"></article>
    <p class="footnote">${esc(experiment.sampleNote)}　${experiment.version}</p>`
  const graph=document.querySelector('.curve')
  graph.onpointermove=e=>{
    if(!r.curve?.length)return
    const box=graph.getBoundingClientRect()
    if(!box.width)return
    const target=experiment.start+(experiment.end-experiment.start)*(e.clientX-box.left)/box.width
    let index=r.curve.findIndex(x=>x.at>=target)
    if(index<0)index=r.curve.length-1
    if(index>0&&target-r.curve[index-1].at<r.curve[index].at-target)index--
    const v=r.curve[index]
    const refPoint=reference?nearestPoint(reference.curve,v.at,index):null
    const tip=$('curveTip')
    tip.hidden=false
    tip.textContent=local(v.at)+'　'+num(v.amount,combo?4:2)+' U'+(refPoint?'　'+referenceName(r)+' '+num(refPoint.amount,4)+' U':'')
    tip.style.left=Math.max(0,Math.min(Math.max(0,box.width-tip.offsetWidth),e.clientX-box.left-80))+'px'
  }
  graph.onpointerleave=()=>$('curveTip').hidden=true
  document.querySelectorAll('[data-day]').forEach(btn=>btn.onclick=()=>{
    selectedDay=selectedDay===+btn.dataset.day?-1:+btn.dataset.day
    page=0;filter='all';fills(r)
  })
  fills(r)
}
function curve(r,reference){
  const pathFor=run=>run.path
  const pathPoints=run=>{
    const p=pathFor(run)
    return p?.amount>0?[...run.curve,p.peak,p.trough].sort((a,b)=>a.at-b.at):run.curve
  }
  const risk=pathFor(r),x=at=>(at-experiment.start)/(experiment.end-experiment.start)*800
  const values=[...pathPoints(r),...(reference?pathPoints(reference):[])].map(v=>v.amount)
  const high=Math.max(...values),low=Math.min(...values),span=high-low||1
  const log=low>0&&high/low>=8
  const y=v=>high===low?60:10+100*(log?Math.log(high/v)/Math.log(high/low):(high-v)/span)
  const trace=run=>pathPoints(run).map((v,i)=>`${i===0?'M':'L'}${x(v.at)} ${y(v.amount)}`).join(' ')
  const path=trace(r)
  const c='var(--'+colors[r.id]+')'
  return `<svg viewBox="0 0 800 122" preserveAspectRatio="none" class="spark"><defs><linearGradient id="fill" x1="0" x2="0" y1="0" y2="1">
  <stop stop-color="${c}" stop-opacity=".26"/><stop offset="1" stop-color="${c}" stop-opacity=".01"/></linearGradient></defs>
  <path d="M0 10H800M0 60H800M0 110H800" stroke="var(--line)" fill="none" stroke-dasharray="3 6"/>
  <path d="${path} L800 122 H0Z" fill="url(#fill)" stroke="none"/>
  ${risk?.amount>0?`<rect id="lossSpan" x="${x(risk.peak.at)}" y="0" height="122" width="${Math.max(.8,x(risk.trough.at)-x(risk.peak.at))}" fill="var(--gold)" opacity=".115"/>`:''}
  ${reference?`<path id="baseCurve" d="${trace(reference)}" fill="none" stroke="var(--${colors[reference.id]})" stroke-opacity=".9" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>`:''}
  <path d="${path}" fill="none" stroke="${c}" vector-effect="non-scaling-stroke"/></svg>
  <small>${log?"对数轴 · ":""}${num(high)}</small><small>${num(low)}</small>`
}
function portions(r,i){
  if(r.id!=='aggressive'||!experiment.strict)return null
  return experiment.strict.aggressive.divided.find(x=>x.parent===i)
}
function partView(row){
  if(!row)return ''
  return `<p>首次退出触发 ${local(row.at)}，延迟 ${row.delay} 分钟后结清。</p>
    <div class="scroll"><table><thead><tr><th>退出时间</th><th>数量</th><th>价格</th><th>当分钟量</th></tr></thead>
    <tbody>${row.pieces.map(p=>`<tr><td>${local(p.at)}</td><td>${num(p.quantity,5)}</td><td>${num(p.actual,3)}</td><td>${num(p.volume,5)}</td></tr>`).join('')}</tbody></table></div>`
}
function fills(r){
  const size=12,day=r.dates[selectedDay]
  document.querySelectorAll('[data-day]').forEach(b=>b.classList.toggle('selected',+b.dataset.day===selectedDay))
  const all=r.trades.map((t,i)=>({...t,i})).filter(t=>(!day||(t.entryAt>=day.begin&&t.entryAt<day.begin+86400000))&&
    (filter==='all'||t.execution?.horizon===filter||(filter==='long'?t.side>0:filter==='short'?t.side<0:filter==='win'?t.net>0:filter==='loss'&&t.net<0)))
    .sort((a,b)=>b.entryAt-a.entryAt||b.i-a.i)
  const pages=Math.max(1,Math.ceil(all.length/size))
  $('fills').innerHTML=`<div class="titlebar"><h3>逐笔成交 · ${all.length} 笔</h3><div class="group">${day?`<button id="clearDay" class="btn">${time(day.begin)} 起 ${icon('x')}</button>`:''}
    <select id="filter" aria-label="筛选逐笔成交">${opts({all:'全部',...(combo?{fast:'短线',swing:'长线'}:{}),long:'多单',short:'空单',win:'盈利',loss:'亏损'},filter)}</select>
    <button id="csv" class="btn">${icon('download')}明细 CSV</button></div></div>
    <div class="scroll"><table><thead><tr>${['开仓 · 北京时间','方向','开仓依据','成交价','退出价','退出原因',combo?'含滑点成本 U':'手续费与资金费 U','净盈亏 U',''].map(t=>`<th>${t}</th>`).join('')}</tr></thead>
    <tbody>${all.slice(page*size,(page+1)*size).map(t=>`<tr>
      <td>${local(t.entryAt)}</td><td>${val(t.side,t.side>0?'多':'空')}</td><td>${esc(t.label)}</td><td>${px(t.entry)}</td><td>${px(t.exit)}</td>
      <td>${esc(t.exitReason)}</td><td>${num(t.fees+t.funding+(t.exitSlippage??0)+(t.execution?.entrySlippage??0),combo?5:3)}</td><td>${val(t.net,signed(t.net,combo?5:3))}</td>
      <td><button data-fill="${t.i}" class="link">核对 ${icon('right')}</button></td></tr>`).join('')||'<tr><td colspan="9" class="empty">这段区间没有匹配的开单</td></tr>'}</tbody></table></div>
    <div class="pager"><button class="icon" id="prevPage" aria-label="上一页" ${page?'':'disabled'}>${icon('left')}</button>${page+1} / ${pages}
    <button id="nextPage" class="icon" aria-label="下一页" ${page+1<pages?'':'disabled'}>${icon('right')}</button></div>`
  if(day)$('clearDay').onclick=()=>{selectedDay=-1;page=0;fills(r)}
  $('filter').onchange=e=>{filter=e.target.value;page=0;fills(r)}
  $('prevPage').onclick=()=>{page--;fills(r)}
  $('nextPage').onclick=()=>{page++;fills(r)}
  $('csv').onclick=()=>exportTrades(r,all)
  document.querySelectorAll('[data-fill]').forEach(b=>b.onclick=()=>{
    const t=r.trades[+b.dataset.fill]
    dialog(r.name+' · '+t.label,`<p>决策 ${local(t.decision)}　已知收盘 ${px(t.signalClose)}<br>
      ${t.extremeAt?`极值柱 ${local(t.extremeAt)}　结构价 ${px(t.extreme)}<br>信号 ${esc(t.signalId)} · v${t.version}<br>`:''}
      ${combo?'成交分钟 '+local(t.entryAt)+'　':''}开盘 ${px(t.entryOpen)}　模拟成交 ${num(t.entry,4)}　${t.side>0?'多':'空'} ${num(t.quantity,6)}<br>
      初始止损 ${px(t.stop)}　${combo?'退出时止损 '+px(t.execution.stopAtExit)+'　':''}止盈 ${px(t.target)}<br>退出 ${local(t.exitAt)} · ${esc(t.exitReason)} · ${num(t.exit,4)}</p>
      <p>${combo?`${t.execution.horizon==='swing'?'长线':'短线'} · ${num(t.execution.lots,0)} 份　初始保证金 ${num(t.execution.initialMargin,4)} U<br>
      发单时权益 ${num(t.execution.quoteEquity,4)} U　预计止损风险 ${num(t.execution.reservedLoss,4)} U<br>
      发单前 5 分钟每分钟均量 ${num(t.execution.priorMinuteVolume,5)}　${r.id==='aggressive'&&experiment.strict?'成交占均量':'委托占均量'} ${rate(t.execution.priorMinuteVolume>0?t.quantity/t.execution.priorMinuteVolume:null,4)}<br>
      滑点前毛额 ${signed(t.gross+t.exitSlippage+t.execution.entrySlippage,6)}　入场滑点 ${num(t.execution.entrySlippage,6)}　退出滑点 ${num(t.exitSlippage,6)}<br>`:''}
      成交毛额 ${signed(t.gross,6)}　手续费 ${num(t.fees,6)}　资金费 ${signed(t.funding,6)}<br>净额 ${val(t.net,signed(t.net,6)+' U')}</p>
      ${partView(portions(r,+b.dataset.fill))}
      <div class="dialogactions"><button class="btn" data-instrument="${t.market||''}" data-event="${t.exitAt}">查看退出时</button>
      <button class="btn primary" data-instrument="${t.market||''}" data-event="${t.decision}">回到决策时刻 ${icon('right')}</button></div>`)
  })
}
function exportTrades(r,rows){
  const p=experiment.parameters
  const table=[['市场','版本','策略','周期分钟','区间起点北京','区间终点北京','开仓北京','方向','依据','决策收盘','原始开盘','成交','数量','止损','止盈','退出北京','退出','原因','毛额','手续费','资金费','净额','信号编号','版本号','极值时间','结构价','参数','行情SHA256']]
  table[0].push('决策时间北京')
  if(combo)table[0].push('滑点前毛额','入场滑点','退出滑点','含滑点成本','持仓周期','初始保证金','发单权益','预计止损风险','最小数量份数','杠杆设置','发单前5分钟每分钟均量','委托占均量比例','退出时止损')
  for(const t of rows)table.push([t.market||p.market,experiment.version,r.name,p.tf,local(experiment.start),local(experiment.end),local(t.entryAt),t.side===1?'多':'空',t.label,t.signalClose,t.entryOpen,t.entry,t.quantity,t.stop,t.target,local(t.exitAt),t.exit,t.exitReason,t.gross,t.fees,t.funding,t.net,t.signalId,t.version,local(t.extremeAt),t.extreme,JSON.stringify(p),combo?JSON.stringify(experiment.dataSha256):experiment.dataSha256,local(t.decision)])
  if(combo)rows.forEach((t,i)=>table[i+1].push(t.gross+t.exitSlippage+t.execution.entrySlippage,t.execution.entrySlippage,t.exitSlippage,t.fees+t.funding+t.exitSlippage+t.execution.entrySlippage,t.execution.horizon==="swing"?"长线":"短线",t.execution.initialMargin,t.execution.quoteEquity,t.execution.reservedLoss,t.execution.lots,p.leverage,t.execution.priorMinuteVolume,t.execution.priorMinuteVolume>0?t.quantity/t.execution.priorMinuteVolume:null,t.execution.stopAtExit))
  if(r.id==='aggressive'&&experiment.strict){
    table[0][table[0].indexOf('委托占均量比例')]='成交占均量比例'
    table[0].push('激进预热起点北京','模型SHA256','成交量上限比例','延后退出分钟','延后逐次退出')
    rows.forEach((t,i)=>{
      const part=portions(r,t.i)
      table[i+1].push(local(experiment.strict.historyFrom),p.modelSha256,experiment.strict.participation,part?.delay||0,part?JSON.stringify(part.pieces):'')
    })
  }
  const str=table.map(row=>row.map(v=>'"'+String(v??'').replaceAll('"','""')+'"').join(',')).join('\r\n')
  download(`${p.market}-${r.id}-${experiment.end}${combo?'-'+p.days+'d-'+p.sample+'-'+p.cost+'-'+edition(p):''}.csv`,new Blob(['\ufeff',str],{type:'text/csv;charset=utf-8'}))
}
