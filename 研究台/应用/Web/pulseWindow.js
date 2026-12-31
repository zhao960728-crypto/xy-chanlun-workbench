import { $, api, coin, dialog, download, esc, icon, local, num, rate, signed, spanName, tf, time } from './common.js'
import { margin } from './calibration.js'

const label={all:'全部窗口',same:'当前大盘同组',up:'大盘普涨',down:'大盘普跌',mixed:'其余大盘状态',
  align:'本级与大盘同向',oppose:'本级与大盘反向',unclear:'至少一方未定向',
  active:'六币波动高于均值',quiet:'六币波动不高于均值',broken:'本级刚越界',inside:'本级在区间内'}
const outcome=v=>['先上越','未越界','先下越'][1-v]
const counts=n=>num(n,0)
const delta=(a,b)=>signed(a-b,4)
function splitTable(r,g,c){
  const matrix=g.selected.matrix
  const predicted=i=>matrix[i]+matrix[3+i]+matrix[6+i]
  const actual=i=>matrix[i*3]+matrix[i*3+1]+matrix[i*3+2]
  const path=(i,n)=>`<tr><td>${outcome(1-i)}</td><td>${counts(actual(i))}</td><td>${counts(predicted(i))}</td>
    <td>${counts(n)}</td><td>${predicted(i)?rate(n/predicted(i)):'—'}</td><td>${actual(i)?rate(n/actual(i)):'—'}</td></tr>`
  const m=margin(c.selected)
  const info=`判断为未越界 ${counts(predicted(1))} / ${counts(g.count)} 次，实际未越界 ${rate(actual(1)/g.count)}`
  return `<details class="rolling-notes" id="rollSplit"><summary>${info} · 展开三类路径与权重差</summary>
    <div class="scroll"><table><thead><tr><th>校准结果</th><th>实际次数</th><th>判断次数</th><th>判对</th><th>判断中正确</th><th>实际中识别</th></tr></thead>
    <tbody>${[0,1,2].map(i=>path(i,matrix[4*i])).join('')}</tbody></table></div>
    <p>本轮${m.label}下表按历史每个窗口的前两位权重差分组，着色为当前差值所在的一档。用来识别“未越界”占比过高的情形，分档不参与预测。</p>
    <div class="scroll"><table><thead><tr><th>相差百分点</th><th>窗口</th><th>判断未越界</th><th>首越命中</th>${r.direction?'<th>到期方向</th>':''}</tr></thead>
    <tbody>${g.margins.map((v,i)=>{
      const next=g.margins[i+1]?.minimum
      const cell=n=>`<td>${v.count?rate(n/v.count):'—'}</td>`
      return `<tr class="${m.value>=v.minimum&&(next==null||m.value<next)?'my-margin':''}"><td>${next?v.minimum+' 至 < '+next:'60 及以上'}</td><td>${counts(v.count)}</td>
        ${cell(v.noBreak)}${cell(v.correct)}${r.direction?cell(v.right):''}</tr>`
    }).join('')}</tbody></table></div></details>`
}
function renderChecks(r,g,c){
  const n=g.count,q=g.selected
  if(!n)return '<p class="empty">这组没有完整可比窗口。可切换分组、扩大日期范围或补齐行情。</p>'
  const base=r.marketInputs?g.local:g.legacy
  const ref=r.marketInputs?'仅用本币':'原相似窗口'
  const tag=r.marketInputs?'加上大盘':'本币校准'
  const series=[['相似窗口',g.legacy],['本币与时段',g.local],['再加四小时',g.slow],
    [r.marketInputs?'再加十五分钟':'本币与时段',q]].filter(row=>row[1])
  const score=(v,p)=>`<td>${num(v,p)}</td>`
  const hit=v=>`<td title="${counts(v)} / ${counts(n)}">${rate(v/n,2)}</td>`
  function cell(name,value,cls=''){
    return `<div><small>${name}</small><b class="${cls}">${value}</b></div>`
  }
  const against=(v,better)=>v===0?'':(v>0)===better?'pos':'amber'
  const diff=g.gained-g.lost
  const exact=g.examples.length?`<h4>最近改变首越判断的窗口 · 点起点复盘</h4>
    <div class="scroll"><table><thead><tr><th>起点 · 北京时间</th><th>${ref}</th><th>${tag}</th><th>实际首越</th><th>结果</th></tr></thead>
      <tbody>${g.examples.map(e=>{const before=r.marketInputs?e.local:e.legacy
        const ok=e.actual===e.selected,bad=e.actual===before
        return `<tr><td><button class="link" data-replay-at="${e.at}" data-through="${e.known}">${local(e.at)} ${icon('right')}</button></td>
        <td>${outcome(before)}</td><td>${outcome(e.selected)}</td><td>${outcome(e.actual)}</td>
        <td class="${ok?'pos':bad?'amber':''}">${ok?'改对':bad?'改错':'两次均错'}</td></tr>`}).join('')}</tbody></table></div>`:''
  return `<div class="rolling-sub">${local(g.first)} 至 ${local(g.end)}（北京）　涉及 ${g.days} 个 UTC 日、${g.clocks} 个不同的四小时环境收盘。</div>
    <div class="rolling-key">${cell('本组 / 可比',counts(n)+' / '+counts(r.groups[0].count))}
    ${cell('首越净增命中',signed(diff,0)+' 次',against(diff,true))}
    ${cell('区间误差变化',delta(q.interval,base.interval),against(q.interval-base.interval,false))}
    ${cell('首越误差变化',delta(q.brier,base.brier),against(q.brier-base.brier,false))}</div>
    <p>与${ref}相比，${tag}后有 <b>${counts(g.changed)}</b> 次首越判断发生变化。改对 <b class="pos">${counts(g.gained)}</b> 次，改错 <b class="amber">${counts(g.lost)}</b> 次，另有 ${counts(g.changed-g.gained-g.lost)} 次均错。两项误差越小越好。</p>
    <div class="scroll"><table class="rolling-scores"><thead><tr><th>输入</th><th>首越命中</th><th>首越误差</th><th>区间误差</th>
      <th>区间落入</th><th>平均宽度</th>${r.direction?'<th>到期方向</th>':''}</tr></thead>
      <tbody>${series.map(([name,s])=>`<tr><td>${name}</td>${hit(s.correct)}${score(s.brier,4)}${score(s.interval,3)}${hit(s.inside)}${score(s.width,3)}${r.direction?hit(s.right):''}</tr>`).join('')}</tbody></table></div>
    <p>首越看整段第一次收在关口以外，误差为三分类 Brier。区间只看末根 P10–90，误差和宽度以 ATR 计。
    ${r.direction?`到期方向按中位相对起价判断，实收平价 ${g.flat} 段不算命中。`:'本期限不评价中位涨跌方向。'}样本会共享大盘时点，短期差异可能来自偶然波动。</p>
    ${splitTable(r,g,c)}
    ${exact}`
}
function display(r,which,c){
  const g=r.groups.find(group=>group.key===which)||r.groups[0]
  const methods='每段按交易所已确认收盘重建，锚定 UTC 等长时间格。所有比较用相同起点，最高权重并列优先未越界，再取先上越。'
  const why=`只计算首尾都在区间内的完整窗口。计划 ${counts(r.planned)} 段，可比 ${counts(r.groups[0].count)} 段。启用前 ${r.beforeActive}，缺行情 ${r.gaps}，本币未就绪 ${r.missingModel}，大盘未收齐 ${r.missingWorld}，原版样本不足 ${r.missingLegacy}。`
  return `<div class="row rolling-filter"><label>环境筛选 <select id="rollGroup">${r.groups.map(a=>`<option value="${a.key}" ${a.key===g.key?'selected':''}>${label[a.key]} · ${counts(a.count)}</option>`).join('')}</select></label>
    <button class="link" id="saveRoll">${icon('download')}保存全部分组 JSON</button></div>
    ${renderChecks(r,g,c)}
    <details class="rolling-notes" ${!g.count?'open':''}><summary>${counts(r.groups[0].count)} / ${counts(r.planned)} 段可比 · 查看分母与规则</summary>
      <p>${methods}${why}最近到期 ${local(r.until)}，分析时刻之后的结果不参与。实际数据可能晚于收盘抵达。</p>
      <p>大盘同组要求 BTC、ETH 的近 24 小时方向分组和另八币的涨跌广度分组均相同。当前为${esc(r.regime||'缺少完整现货')}。同向或反向按本级均线与 DI 趋势和大盘方向对照，至少一方未定向时单列。${r.marketInputs?'六币波动比较近一小时与近七天的平均绝对对数变化。十币与六币均完整才纳入。':'本周期仅比较本币校准，市场分组只作观察。'}各类筛选可能交叉，不能相加。仅核对行情，未模拟委托或收益。</p>
    </details>`
}

export function rolling(d,signal,change){
  const c=d.calibration
  if(!c?.selected)return
  const at=d.current.closed
  dialog(`滚动回测 · ${coin(d.market)} ${tf(d.tf)} × ${c.horizon} 根`,
    `<div id="rolling"><div class="row rolling-head"><div>${spanName(c.horizon*d.tf)}推演 · 截至 ${local(at)}</div>
      <div class="forecast-length">${[7,30,90].map(n=>`<button data-roll-days="${n}">${n} 天</button>`).join('')}</div></div>
      <section id="rollBody" aria-live="polite"></section></div>`)
  const popup=$('popup'),root=$('rolling'),body=$('rollBody')
  let active,which='all'
  const saved=new Map()
  function dispose(){
    active?.abort()
    signal.removeEventListener('abort',onAbort)
  }
  function onAbort(){
    dispose()
    if(root.isConnected && popup.open)popup.close()
  }
  popup.addEventListener('close',dispose,{once:true})
  signal.addEventListener('abort',onAbort,{once:true})
  function refresh(r){
    body.innerHTML=display(r,which,c)
    $('rollGroup').onchange=e=>{which=e.target.value;refresh(r);$('rollGroup').focus({preventScroll:true})}
    $('saveRoll').onclick=()=>download(`${r.market}-${r.tf}m-${r.horizon}-${r.at}-${r.days}days.json`,new Blob(
      [JSON.stringify({labels:label,clock:'UTC ms',matrix:['先上越','未越界','先下越'],matrixOrder:'行是实际，列是判断',...r},null,2)],{type:'application/json'}))
    body.querySelectorAll('[data-replay-at]').forEach(b=>b.onclick=()=>{
      popup.close()
      change({origin:+b.dataset.replayAt,at:+b.dataset.through})
    })
  }
  async function load(days){
    active?.abort()
    const request=active=new AbortController()
    root.querySelectorAll('[data-roll-days]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.rollDays===days)))
    body.innerHTML='<p class="empty">正在逐段重建关口和校准输入…</p>'
    try{
      const r=saved.get(days)||await api(`calibration-window?market=${d.market}&at=${at}&tf=${d.tf}&horizon=${c.horizon}&days=${days}`,null,request.signal)
      if(request.signal.aborted || !root.isConnected || !popup.open)return
      if(r.at!==at||r.market!==d.market||r.tf!==d.tf||r.horizon!==c.horizon||r.days!==days||r.version!==c.version)
        throw Error('分析时钟或版次已变，请重新计算。')
      saved.set(days,r)
      refresh(r)
    }catch(e){
      if(!request.signal.aborted)body.innerHTML=`<p class="empty" role="alert">${esc(e.message)}</p>`
    }
  }
  root.querySelectorAll('[data-roll-days]').forEach(b=>b.onclick=()=>load(+b.dataset.rollDays))
  load(30)
}
