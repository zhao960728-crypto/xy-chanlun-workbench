import { esc, local, num, rate, signed, val } from './common.js'

const guarded=s=>(s.parameters.revision||s.version)==='XY-R2.2.1-guard'
const isStrict=s=>['strict','restart','boost','priority'].includes(s.parameters.aggressive)
function fillNote(s,r){
  if(!isStrict(s)||r.id!=='aggressive')return ''
  const t=s.strict.aggressive
  return `<div id="strictFills" class="footnote"><span>严格成交 · 单币每分钟开平合计限实交量 1%。
    容量不足未成 ${t.unfilled} 笔，部分进场 ${t.trimmed} 笔，延后退出 ${t.deferred} 笔，最长 ${t.maxDelay} 分钟。
    定量时拦截 ${num(t.sizeRejected,0)} 次。拆分退出按原单计数。</span></div>`
}
const amount=(v,d=2)=>val(v,signed(v,d))
const status=(test,yes,no)=>`<span class="${test?'pos':'amber'}">${test?yes:no}</span>`
const hold=m=>m>=1440?num(m/1440,1)+' 天':m>=60?num(m/60,1)+' 小时':num(m,0)+' 分钟'
const heads=items=>`<thead><tr>${items.map(h=>`<th>${h}</th>`).join('')}</tr></thead>`
const estimated=s=>s.settlements.some(t=>t.proxied>0||t.estimatedPayments>0)
export function coverage(s){
  return s.settlements.map(t=>`${t.symbol} 标记价 ${num(t.marked,0)} / ${num(t.minutes,0)} 分钟，实际结算 ${t.actualPayments} 次，估算 ${t.estimatedPayments} 次`).join('<br>')
}
export function comparison(s,chosen){
  const p=s.parameters
  const annual=s.end-s.start===365*86400000
  const rows=s.runs.slice(0,2).map(r=>{
    const b=r.risk,stable=r.id==='stable',active=chosen===r.id
    const strict=isStrict(s)&&!stable
    const depth=strict?Math.max(r.drawdown,b.adverseDrawdown):r.drawdown
    const sub=strict?status(depth<=p.drawdownTarget&&r.daily>=3&&!b.forcedExits,'频率和回撤合规','频率或风险未达标'):
      (stable||p.aggressive==='controlled')?status(r.drawdown<=p.drawdownTarget,'回撤在 10% 内','回撤超过 10%'):
      annual?status(b.endingEquity>=p.goal,'期末达到 100 倍','期末未达 100 倍'):'高风险模拟'
    return `<button class="pairResult ${active?'picked':''}" data-rule="${r.id}" aria-pressed="${active}">
      <span class="planName"><strong>${esc(r.name)}</strong><span>${sub}</span></span>
      <span class="primaryPnl"><small>净收益 · U</small>${amount(r.net)}</span>
      <span><small>期末权益 · U</small><b>${num(b.endingEquity)}</b></span>
      <span><small>本金倍数</small><b>${num(b.multiple)}×</b></span>
      <span><small>日均 / 共开单</small><b class="${r.daily<3?'amber':''}">${num(r.daily,3)} / ${num(r.entries,0)}</b></span>
      <span><small>${strict?'最大回撤含压力':'最大回撤'}</small><b class="${depth>.1?'amber':''}">${rate(depth,2)}</b></span>
      <span><small>最低权益 · U</small><b>${num(b.minimumEquity)}</b></span>
      <span><small>胜率</small><b>${rate(r.winRate)}</b></span>
    </button>`
  }).join('')
  return `<div class="pairChoice">${rows}</div>
    <div class="pairFoot">${annual?'一年目标为 100 U 到 10,000 U。':'百倍目标按连续 365 天的期末权益考核。'}历史模拟经过筛选，不能推算未来收益。${guarded(s)?'<b class="amber">稳健控仓可能长期停单。</b>':''}${p.aggressive==='annual'?'<b class="amber"> 年度百倍实验可能损失大部分本金。请同时查看换起点后的回撤。</b>':''}${estimated(s)?'<b class="amber">本段含估算的标记价或资金费，详见成交假设。</b>':''}</div>`
}
export function goal(s,r){
  const c=r.costs
  return `<div class="goal card" id="goal">
    ${status(c.meetsTarget,'日均达到 3 单','日均低于 3 单 · 还差 '+(c.targetEntries-r.entries)+' 单')}
    <span>有单 ${r.activeDays} / ${r.dates.length} 天</span>
    <span>满 3 单 ${r.dates.filter(d=>d.entries>=3).length} 天</span>
    <span>最长空窗 ${c.maxInactiveDays} 天</span>
    <span>平均每单 ${amount(r.average,4)} U</span>
  </div>`
}
export function riskPanel(s,r){
  const b=r.risk,p=r.path,high=r.id==='aggressive'
  const find=id=>s.runs.find(v=>v.id===id)
  const fast=find(high?'fastHigh':'shortOnly'),slow=find(high?'slowHigh':'swingOnly')
  const row=(title,solo,count,profit,minutes)=>`<tr><td>${title}</td><td>${count}</td><td>${count?hold(minutes):'—'}</td>
    <td>${amount(profit)}</td><td>${solo.entries}</td><td>${amount(solo.net)}</td><td>${rate(solo.drawdown,2)}</td></tr>`
  const stats=[
    ['最大比例回撤',rate(r.drawdown,2),num(p.peak.amount)+' → '+num(p.trough.amount)+' U'],
    ['最大金额回撤',num(p.maxCashLoss)+' U',num(p.cashPeak.amount)+' → '+num(p.cashTrough.amount)+' U'],
    ['分钟内压力回撤',rate(b.adverseDrawdown,2),'两币同时到最不利价'],
    ['最高实际敞口',num(b.maxExposure)+'×','开仓名义额 / 分钟初权益'],
    ['最高初始保证金',num(b.peakInitialMargin)+' U','持仓名义额 / '+s.parameters.leverage],
    ['模拟强平',b.forcedExits+' 次',b.minCoverage==null?'未持仓':'最低维持覆盖 '+num(b.minCoverage)+'×']]
  return `<article class="card" id="riskPanel"><div class="titlebar"><h3>${r.name} · 账户风险</h3><span>本金 ${num(s.parameters.capital,0)} U · 50 倍全仓</span></div>
    <div class="riskGrid">${stats.map(([key,value,text])=>`<div><small>${key}</small><strong>${value}</strong><small>${text}</small></div>`).join('')}</div>
    <div class="footnote">${p.amount?'最大比例回撤从 '+local(p.peak.at)+' 持续至 '+local(p.trough.at)+'，回吐 '+num(p.amount)+' U。'+(p.recoveredAt?'于 '+local(p.recoveredAt)+' 收复。':'截至期末尚未收复。'):'本段未出现分钟收盘回撤。'}
    ${b.hitAt?'首次达到 10,000 U 在 '+local(b.hitAt)+'。':''}单笔最大亏损 ${num(Math.max(0,-b.worstTrade))} U。</div>
    ${fillNote(s,r)}
    </article>
    <article class="card" id="horizons"><div class="titlebar"><h3>长短线对照 · U</h3><span>同组仓位与成本 · 各自从 100 U 起算</span></div>
    <div class="scroll"><table>${heads(['持仓周期','组合内单数','平均持仓','组合内净额','单独运行单数','单独运行净额','单独运行回撤'])}
    <tbody>${row('短线 · 5 分钟',fast,b.fastCount,b.fastNet,b.fastAverageMinutes)}${row(high&&s.parameters.aggressive?'长线 · 多周期':'长线 · 12 小时 / 日线',slow,b.swingCount,b.swingNet,b.swingAverageMinutes)}</tbody></table></div>
    <div class="footnote"><span>相较只做短线，组合净收益变化 ${amount(r.net-fast.net)} U。两个周期共用资金，同币持仓会占用后续机会。单独运行的收益不可相加。</span></div></article>`
}
