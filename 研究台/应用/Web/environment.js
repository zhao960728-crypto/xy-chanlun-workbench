import { $, coin, esc, icon, local, num, pct, px, rate, signed, spanName, time, tone } from './common.js'

const sources=[
  ['VIX','美股波动 VIX','Cboe'],
  ['US10Y','美债 10 年期','美国财政部'],
  ['BROAD','广义美元指数','美联储 H.10'],
  ['FNG','恐惧与贪婪','Alternative.me']
]
const asDate=t=>new Date(t).toISOString().slice(0,10)
const breadthText=b=>b.available?`${b.up} 涨 ${b.down} 跌${b.flat?' '+b.flat+' 平':''}${b.available<8?'（'+b.available+'/8）':''}`:'广度待同步'
const external=e=>Object.fromEntries(e.outside.map(r=>[r.key,r]))
const relative=(side,b)=>!side||!b?.direction?'':side===b.direction?'与现货同向':'与现货反向'
const valid=(x)=>x!=null
function backdropText(b){
  if(!b||b.regime==null)return '大盘收盘不全，暂不判定方向'
  return `${b.label}，BTC ${pct(b.btc)}，ETH ${pct(b.eth)}，其余八币 ${breadthText(b)}`
}
function breadthChange(b,previous){
  if(b.available!==8||previous==null)return ''
  return previous===b.up?`上涨仍为 ${b.up} 家`:`上涨 ${previous} → ${b.up} 家`
}
export function boardEnvironment(b,side,at,activity,id){
  if(!b)return ''
  const relation=relative(side,b)
  const oi=activity?.interestDay,vix=activity?.vixMove
  const change=breadthChange(b,activity?.previousUp)
  const details=[oi!=null?`${coin(id)} 持仓 ${pct(oi)}`:null,
    vix!=null?`VIX ${signed(vix)}`:change].filter(Boolean)
  const title=[backdropText(b),'现货、持仓均取 '+local(b.closed)+' 的 24 小时变化',
    vix!=null?'VIX 为 '+asDate(activity.vixDate)+' 与上一观测日的点差':change?'上涨家数对比前一档四小时收盘':'','点击查看市场环境']
  return `<button class="board-world" data-outlook="${at}" data-world="1" title="${esc(title.filter(Boolean).join('。'))}">
    <span><small>市场环境 · ${time(b.closed)}</small><b class="${tone(b.direction)}">${esc(b.label)}</b></span>
    <span><small>${b.available?'八币 ':''}${breadthText(b)}</small><b class="${relation&&side!==b.direction?'amber':''}">${relation||'查看依据'} ${icon('right')}</b></span>
    ${details.length?`<small class="world-extra">${details.map(text=>`<span>${esc(text)}</span>`).join('')}</small>`:''}</button>`
}
export function relativeTag(e,side){
  const note=relative(side,e?.breadth)
  return note?`<span class="flag ${side===e.breadth.direction?'pos':'amber'}">${note}</span>`:''
}
function outsideText(e){
  const x=external(e),parts=[]
  const action=r=>!r?'':r.value>r.prior?'升':r.value<r.prior?'降':'持平'
  if(x.VIX && x.US10Y && x.VIX.date===x.US10Y.date && x.VIX.priorDate===x.US10Y.priorDate &&
    action(x.VIX)===action(x.US10Y) && action(x.VIX)!=='持平')
    parts.push(`VIX 与美债收益率同${action(x.VIX)}`)
  else{
    if(x.VIX)parts.push('VIX '+action(x.VIX))
    if(x.US10Y)parts.push('美债收益率'+action(x.US10Y))
  }
  if(x.BROAD)parts.push('美元指数'+action(x.BROAD)+'（周报）')
  if(x.FNG)parts.push(`情绪 ${x.FNG.value}/100（Alternative.me）`)
  return parts.length?parts.join('，'):'该时点无已记录的有效外部快照'
}
function gateJudgment(d,info){
  const b=d.environment.breadth,g=d.pulse.gates,dir=info.side
  if(b.regime==null)return '现货数据不齐，暂不判断与现货的关系'
  if(!g)return '本级关口尚未形成，大盘只作背景'
  if(!b.direction)return `现货有分歧，观察 ${px(g.low)} 和 ${px(g.high)} 哪侧先收盘越界`
  if(!dir)return `本级方向未定，关注与现货同向的${b.direction>0?'上':'下'}关口 ${px(b.direction>0?g.high:g.low)}`
  if(dir===b.direction){
    if(g.break)return dir>0?`同向上破，留意能否守住前高 ${px(g.low)}`:`同向下破，留意能否收复前低 ${px(g.high)}`
    return `与现货同向，关注${dir>0?'上':'下'}关口 ${px(dir>0?g.high:g.low)} 及越界后能否守住`
  }
  if(g.break)return dir>0?`逆势上破，留意能否守住前高 ${px(g.low)}`:`逆势下破，留意能否收复前低 ${px(g.high)}`
  return `与现货反向，先看能否收在 ${px(dir>0?g.high:g.low)} ${dir>0?'之上':'之下'}`
}
// 不把日频外部指标与分钟信号投票相加。只说明已知的矛盾和价格复核条件。
function marketJudgment(d,info){
  const e=d.environment,b=e.breadth,x=external(e),k=coin(d.market)
  const pos=e.interest.find(a=>a.symbol===k)?.day
  const price=e.spot.find(a=>a.symbol===k)?.day
  const notes=[]
  if(price>0 && pos<0)notes.push('上涨未伴随增仓')
  if(price<0 && pos>0)notes.push('下跌伴随增仓')
  if(x.VIX && b.direction*(x.VIX.value-x.VIX.prior)>0)
    notes.push(b.direction>0?'美股隐含波动也在上升':'美股隐含波动回落')
  return [notes.join('，'),gateJudgment(d,info)].filter(Boolean).join('。')
}
function broaderContext(d){
  const e=d.environment,b=e.breadth,x=external(e),k=coin(d.market)
  const pair=e.spot.slice(0,2),parts=[]
  const previous=d.marketTrail?.at(-2)?.breadth
  if(previous?.available===8 && b.available===8){
    const diff=b.up-previous.up
    parts.push(diff?`与上个四小时收盘相比，八币中近一天上涨的由 ${previous.up} 家${diff>0?'增加':'减少'}到 ${b.up} 家`:
      `近一天上涨的仍为 ${b.up} 家，与上个四小时收盘相同`)
  }
  if(b.regime!=null&&pair.every(a=>valid(a.week))){
    const day=pair.every(a=>a.day>0)?1:pair.every(a=>a.day<0)?-1:0
    const week=pair.every(a=>a.week>0)?1:pair.every(a=>a.week<0)?-1:0
    if(day&&day===week)parts.push(`BTC 和 ETH 近一天和近七天均${day>0?'上涨':'下跌'}`)
    else if(day&&week)parts.push(day>0?'两币近一天反弹，七天涨跌仍为负':'两币近一天回调，七天涨跌仍为正')
    else if(day)parts.push('两币近一天同向，七天表现有分歧')
    else parts.push('BTC 和 ETH 近一天没有同步上涨或下跌')
    const asset=pair.find(a=>a.symbol===k),other=pair.find(a=>a.symbol!==k)
    if(asset&&other&&Math.abs(asset.day-other.day)>.00005)
      parts.push(`${k} 近一天比 ${other.symbol} ${asset.day>other.day?'强':'弱'} ${num(Math.abs(asset.day-other.day)*100)} 个百分点`)
  }
  const charge=e.funding.find(a=>a.symbol===k)
  if(valid(charge?.rate))parts.push(`${k} ${positionText(e,k)}，上次结算费率${charge.rate>0?'为正':charge.rate<0?'为负':'为零'}`)
  if(x.VIX&&b.direction){
    const delta=x.VIX.value-x.VIX.prior
    if(delta!==0)parts.push(`币市${b.direction>0?'偏强':'偏弱'}，最近一期美股隐含波动${delta>0?'上升':'下降'}${b.direction*delta>0?'，两边的风险信号有分歧':''}`)
  }
  return parts.length?parts.join('。')+'。':'现有数据不足以判断市场联动。'
}
function positionText(e,k){
  const p=e.interest.find(r=>r.symbol===k),s=e.spot.find(r=>r.symbol===k)
  if(!valid(p?.day)||!valid(s?.day))return '暂无同期价仓对照'
  const price=s.day===0?'价平':s.day>0?'价涨':'价跌'
  const change=p.day===0?'持仓不变':p.day>0?'增仓':'减仓'
  return price+change
}
function matched(e){
  const a=e.comparable
  if(!a)return '大盘样本不全，暂不按环境分组。'
  if(!a.known)return a.total?'相似窗口缺少完整的现货数据，暂不分组。':'暂无可分组的相似窗口。'
  const info=`${a.total} 个相似窗口中 ${a.known} 个大盘记录完整，${a.matched} 个环境相同，分布在 ${a.clocks} 个四小时收盘。`
  return info+(a.p10==null?(a.matched<20?'同环境不足 20 个，不报分布。':'无有效价格分布。'):
    `先上越 ${a.upper} 个，未越界 ${a.inside} 个，先下越 ${a.lower} 个。越界后失守 ${a.reversed} 个。末根 P10–90 为 ${px(a.p10)} – ${px(a.p90)}。`)
}
function groupText(a){
  return a?.known?`同环境 ${a.matched}/${a.known}${a.p10==null?'，样本有限。':'。'}`:''
}
function spark(trail,i){
  if(!trail?.length)return ''
  const path=trail.map(t=>t.prices[i]),prices=path.filter(valid)
  if(prices.length<2)return ''
  const lo=Math.min(...prices),hi=Math.max(...prices)
  const xy=path.map((p,k)=>valid(p)?`${k*10} ${hi===lo?13:(24-22*(p-lo)/(hi-lo)).toFixed(2)}`:null)
  const line=xy.map((point,k)=>point?(xy[k-1]?'L':'M')+point:'').join(' ')
  return `<svg class="world-spark" viewBox="0 0 120 26" preserveAspectRatio="none" aria-hidden="true"><path d="${line}" vector-effect="non-scaling-stroke"/></svg>`
}
function breadthTrail(d,earliest){
  const trail=d.marketTrail
  if(!trail?.some(t=>t.breadth.available===8))return ''
  return `<div class="world-history">
    <small>近 48 小时<br> 八币上涨家数</small>
    <div>${trail.map(({breadth:b},i)=>{
      const known=b.available===8,ready=known && b.closed>=earliest
      const hint=local(b.closed)+' · '+breadthText(b)+(ready?' · 回放到此四小时收盘':'')
      return `<button data-world-clock="${b.closed}" title="${hint}" aria-label="${hint}" ${ready?'':'disabled'}>
        <b>${known?b.up:'—'}</b><span>${known?`<i style="width:${12.5*b.up}%"></i><i style="width:${12.5*b.down}%"></i>`:''}</span>
        <small>${i===0||i===6||i===12?time(b.closed).slice(0,5):time(b.closed).slice(6,8)+'时'}</small></button>`
    }).join('')}</div>
    <small>每格 4 小时<br> 点击回放</small>
  </div>`
}
function outsideItems(e){
  const x=external(e)
  return sources.map(([key,name,source])=>{
    const r=x[key]
    if(!r)return {key,name,source,value:'—',change:'该时点无可用记录',date:'',hint:'未采集、尚未可见或记录已过期'}
    let v=num(r.value,key==='FNG'?0:key==='BROAD'?4:2)
    if(key==='FNG')v+=' / 100'
    if(key==='US10Y')v+='%'
    const change=key==='US10Y'?signed((r.value-r.prior)*100,1)+' bp':
      key==='BROAD'?pct(r.value/r.prior-1):signed(r.value-r.prior,key==='FNG'?0:2)+' 点'
    const hint=`${asDate(r.date)} 对比 ${asDate(r.priorDate)}${r.release?'，发布 '+asDate(r.release):''}，本机可见于 ${local(r.seen)}`
    return {key,name,source,value:v,change,date:asDate(r.date),release:r.release?asDate(r.release):null,hint}
  })
}

export function environmentBlock(d,info,open,earliest){
  const e=d.environment
  if(!e)return ''
  const b=e.breadth,group=e.comparable,k=coin(d.market)
  return `<article class="card environment" id="environment">
    <button class="world-head" id="worldHead" aria-controls="worldMore" aria-expanded="${open}">
      <span><small>24h 现货 · ${time(b.closed)}</small><b class="${tone(b.direction)}">市场环境 · ${esc(b.label)}</b></span>
      <span class="world-main"><span>BTC <b class="${tone(b.btc)}">${pct(b.btc)}</b>　ETH <b class="${tone(b.eth)}">${pct(b.eth)}</b>　其余八币 ${breadthText(b)}　${k} ${positionText(e,k)}</span>
        <small>${esc(marketJudgment(d,info))}。${groupText(group)}</small></span>
      <span class="outside-brief"><small>外部市场 · 各自最近两期</small><span>${esc(outsideText(e))}</span></span>
      <span class="world-more"><span>${open?'收起':'展开依据'}</span> ${icon('chevron')}</span>
    </button>
    <div id="worldMore" ${open?'':'hidden'}>
      <div class="row world-title"><h3>市场广度</h3><small>OKX 现货 · ${local(b.closed)} · 近 24 小时涨跌 · 折线为 48 小时收盘，各自缩放</small></div>
      <p class="world-reading">${esc(broaderContext(d))}</p>
      <div class="world-coins">${e.spot.map((a,i)=>`<div title="${a.symbol}/USDT 收盘 ${a.close??'—'}，7 天 ${pct(a.week)}">
        <b>${a.symbol}</b><strong class="${tone(a.day)}">${pct(a.day)}</strong>${spark(d.marketTrail,i)}<small>7 天 ${pct(a.week,1)}</small></div>`).join('')}</div>
      ${breadthTrail(d,earliest)}
      <div class="world-columns"><section>
        <div class="row world-title"><h3>永续合约</h3><small>持仓按币计 · 费率用已结算值</small></div>
        ${e.interest.map((a,i)=>`<div class="world-position">
          <span><b>${a.symbol}</b><small>${positionText(e,a.symbol)}</small></span>
          <span><b>${num(a.coins,1)} ${a.symbol}</b><small>24 小时 ${pct(a.day)}</small></span>
          <span><b>${pct(e.funding[i].rate,5)}</b><small>${e.funding[i].at?time(e.funding[i].at)+' 结算':'暂无实际费率'}</small></span></div>`).join('')}
        <small>价仓对照用同刻现货与永续持仓量。增减仓无法单独判断多空方向。</small>
      </section><section>
        <div class="row world-title"><h3>外部市场</h3><small>相邻观测日变化 · 鼠标悬停看记录时间</small></div>
        <div class="world-outside">${outsideItems(e).map(o=>`<div title="${esc(o.hint)}"><small>${o.name} · ${o.source}</small>
          <span><b>${o.value}</b> ${o.change}</span><small>${o.date}${o.release?' · '+o.release.slice(5)+' 发布':''}</small></div>`).join('')}</div>
      </section></div>
      <div class="row world-title"><h3>同环境复核</h3>${group?.p10!=null?`<button id="worldTrace" class="link">叠加 ${group.matched} 条路径 ${icon('right')}</button>`:''}</div>
      <p>${esc(matched(e))}只按两币方向和八币涨跌家数分组，未按费率、持仓或外部市场筛选。主分布保留全部相似窗口。</p>
      <div class="world-foot"><small>数据截止 ${local(e.at)} · ${e.version}。外部快照按本机可见时间筛选，缺失或过期时留空。${esc(e.issue)}</small>
        <button class="link" id="environmentData">行情与同步 ${icon('right')}</button></div>
    </div>
  </article>`
}
export function bindEnvironment(state,select,change){
  if(!$('worldHead'))return
  $('worldHead').onclick=()=>{
    const open=state.expanded=$('worldMore').hidden
    $('worldMore').hidden=!open
    $('worldHead').setAttribute('aria-expanded',String(open))
    $('worldHead').querySelector('.world-more span').textContent=open?'收起':'展开依据'
  }
  $('environmentData').onclick=()=>$('data').click()
  document.querySelectorAll('[data-world-clock]').forEach(btn=>btn.onclick=()=>{
    window.scrollTo(0,0)
    change({tf:240,origin:null,at:+btn.dataset.worldClock,showEnvironment:true})
  })
  if($('worldTrace'))$('worldTrace').onclick=()=>{
    select('regime')
    $('projectionCard').scrollIntoView({block:'center'})
  }
}

export function worldReport(d,info){
  const e=d.environment
  if(!e)return []
  return ['## 市场环境 · '+e.version,
    `四小时收盘 ${local(e.breadth.closed)}。${backdropText(e.breadth)}。${marketJudgment(d,info)}。`,broaderContext(d),
    ...e.spot.map(a=>`- ${a.symbol}/USDT 现货收盘 ${a.close??'—'}，24 小时 ${pct(a.day)}，7 天 ${pct(a.week)}。`),
    ...e.interest.map((a,i)=>`- ${a.symbol} 持仓 ${num(a.coins,2)} ${a.symbol}，24 小时 ${pct(a.day)}，${positionText(e,a.symbol)}。资金费率 ${pct(e.funding[i].rate,5)}，结算 ${local(e.funding[i].at)}。`),
    outsideText(e)+'。',...outsideItems(e).map(o=>`- ${o.name}（${o.source}）${o.value}，${o.change}。${o.hint}。`),
    '近 48 小时每四小时收盘时的八币上涨家数（各自回看 24 小时）',
    (d.marketTrail||[]).map(({breadth:b})=>time(b.closed)+' '+(b.available===8?b.up+'/8':'—')).join('　'),
    matched(e),e.issue||''].filter(Boolean)
}

export function durations(d,on=false){
  const r=d.current,p=d.projection
  const span=Math.max(.000001,...d.durations.flatMap(a=>a.end?[Math.abs(a.end.p10-r.close),Math.abs(a.end.p90-r.close)]:[]))
  function band(x,y,cls){
    const left=50+50*(x-r.close)/span,width=50*(y-x)/span
    return `<i class="${cls}" style="left:${left}%;width:${width}%"></i>`
  }
  return `<article class="card durations"><div class="row"><h3>四档期限对照</h3><small>同一起点 · 分别选样 · 竖线为起价</small></div>
    <div class="duration-grid">${d.durations.map(a=>{
      const b=a.end,q=d.calibration?.durations?.find(v=>v.horizon===a.horizon)
      return `<button data-duration="${a.horizon}" aria-pressed="${p.horizon===a.horizon}" ${d.follow?'disabled':''} title="到期 ${local(r.closed+a.horizon*d.tf*60000)}${b?' · 末根中间 50% 为 '+px(b.p25)+' – '+px(b.p75):''}">
        <span><b>${a.horizon} 根 · ${spanName(a.horizon*d.tf)}</b><small>${a.count} 个样本</small></span>
        ${b?`<span class="horizon-band">${band(b.p10,b.p90,'wide-range')}${band(b.p25,b.p75,'near-range')}</span>
          <span><b>${px(b.p10)}</b><small>P10–90</small><b>${px(b.p90)}</b></span>
          <span><small class="pos">先上 ${rate(a.up/a.count)}</small><small>区间 ${rate(a.inside/a.count)}</small><small class="neg">先下 ${rate(a.down/a.count)}</small></span>`:`<small>${esc(a.warning)}</small>`}
        ${q?`<span class="pulse-duration" data-pulse-panel ${on?'':'hidden'}><b>${px(q.end.p10)}</b><small>校准</small><b>${px(q.end.p90)}</b></span>
          <span class="pulse-counts" data-pulse-panel ${on?'':'hidden'}><small>先上 ${rate(q.upper/q.total)}</small><small>区间 ${rate(q.inside/q.total)}</small><small>先下 ${rate(q.lower/q.total)}</small></span>`:''}
        </button>`
    }).join('')}</div></article>`
}
