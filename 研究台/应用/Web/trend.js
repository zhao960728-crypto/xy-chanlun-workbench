import { $, api, esc, icon, local, num, pct, periodButtons, px, rate, tf, time, tone, val, signalList, showEvents } from './common.js'
import { arrow, interpret, gateNames, routeName, macdText, volumeText, deltaAtr, spanName } from './lens.js'
import { mountProjection } from './pathPlot.js'
import { auditBlock, bindReview, showMethod, saveReport, saveRaw } from './pathReview.js'
import { pairCard, bindPeer, turns } from './marketContext.js'
import { medianVisible, showMedian, calibrationVisible, showCalibration } from './chart.js'
import { pulseLegend, pulseReadout, pulseBlock, routeWeight, shortContext } from './calibration.js'
import { rolling } from './pulseWindow.js'
import { environmentBlock, durations, relativeTag, bindEnvironment } from './environment.js'

// 固定后逐根加载时保留选择，并防止重读旧文件后悄悄换掉起点与样本。
let displayed
function anchor(d){
  const {at,follow,pair,environment,marketTrail,calibration,...past}=d
  const key=[d.market,d.tf,d.current.closed,d.projection.horizon].join('/')
  const fingerprint=JSON.stringify(past)
  if(follow&&displayed?.key===key){
    if(displayed.fingerprint!==fingerprint)throw Error('起点之前的行情已变化，已暂停原推演。解除固定后可按新数据重新推演。')
    d.pair=displayed.pair
    d.environment=displayed.environment
    d.marketTrail=displayed.marketTrail
    d.calibration=displayed.calibration
    return displayed
  }
  return displayed={key,fingerprint,pair,environment,marketTrail,calibration,side:null,sample:null,compare:false,local:false}
}

function spark(row){
  const a=row.path
  if(a.length<2)return '—'
  const lo=Math.min(...a),hi=Math.max(...a)
  const path=a.map((p,i)=>`${i?'L':'M'}${i/(a.length-1)*98+1} ${28-25*(p-lo)/(hi-lo||1)}`).join(' ')
  return `<svg class="mini ${tone(a.at(-1)-a[0])}" viewBox="0 0 100 31" preserveAspectRatio="none"><path d="${path}" vector-effect="non-scaling-stroke"/></svg>`
}
function evidenceFor(d){
  const {current:r,pulse:p}=d
  const last=d.candles.at(-1),z=d.center
  const rank=last.high>last.low?(r.close-last.low)/(last.high-last.low):null
  const body=last.close>last.open?'收阳':last.close<last.open?'收阴':'开收相同'
  const candle=rank==null?'本根高低价相同':`本根${body}，收盘位于当根振幅自低向上的 ${rate(rank,1)}`
  const zone=z?.active?(r.close>z.high?`收盘高出中枢上沿 ${px(r.close-z.high)}`:
    r.close<z.low?`收盘低于中枢下沿 ${px(z.low-r.close)}`:'收在笔级中枢内'):'当前无活动中枢'
  const relation=d.ema50==null?'连续收盘不足 50 根，均线方向待定':
    `收盘${r.close>Math.max(r.average,d.ema50)?'高于两线':r.close<Math.min(r.average,d.ema50)?'低于两线':'在两线之间或触线'}，EMA20 ${r.average>d.ema50?'高于':r.average<d.ema50?'低于':'等于'} EMA50`
  const diff=Math.sign(d.plus-d.minus)
  const stack=d.ema50==null?null:Math.sign(r.average-d.ema50)
  const split=stack&&diff&&diff!==stack?'，DI 方向与均线排列相反':''
  const efficient=p.efficiency==null?'收盘不足 7 根':Math.abs(p.efficiency)<.35?'来回波动较多':p.efficiency>0?'上行较集中':'下行较集中'
  const adx=p.adxChange==null?'等待预热':p.adxChange===0?'与三根前相同':`比三根前${p.adxChange>0?'升':'降'} ${num(Math.abs(p.adxChange),1)}`
  const width=p.widthRank==null?'带宽排名需要 120 根':`带宽处在此前 100 根的第 ${num(p.widthRank*100,1)} 百分位`
  return [
    ['价格位置',`${candle}。${zone}`],
    ['均线与方向',relation+split],
    ['趋势强度',`ADX ${num(r.adx,1)}，${adx}。+DI / −DI 为 ${num(d.plus,1)} / ${num(d.minus,1)}`],
    ['量能变化',`当根量比 ${num(r.volume)}${r.volume!=null?' 倍':''}${volumeText(r.volume)?'，'+volumeText(r.volume):''}。近六根总量${p.volumeShift==null?'暂无对照':'为前六根的 '+num(p.volumeShift)+' 倍'}`],
    ['短线动能',`${macdText(r.momentum,p.macdChange)}，RSI ${num(r.rsi,1)}。六根方向效率 ${pct(p.efficiency,1)}，${efficient}`],
    ['波动范围',`ATR14 为 ${px(d.atr)}，占收盘 ${d.atr==null?'—':rate(d.atr/r.close,2)}。${width}`]
  ]
}
function outcomeNote(d){
  const p=d.projection,g=d.pulse.gates,n=p.samples.length
  if(p.warning)return `${p.warning}。保留关口条件，不估计占比。`
  const [top,second]=[...p.routes].sort((a,b)=>b.count-a.count)
  if(top.count===second.count)return `相似样本中有多种路径并列最多。点一组叠图，历史占比不代表未来概率。`
  const kept=top.count-top.reversed
  return top.side?
    `${n} 个相似窗口中，${top.count} 个最先${routeName(g,top.side)}，其中 ${kept} 个直至到期未失守。历史占比不代表未来概率。`:
    `${n} 个相似窗口中，${top.count} 个始终在区间内，另有 ${p.routes.reduce((s,x)=>s+x.reversed,0)} 个越界后又收回。历史占比不代表未来概率。`
}
function scenario(g,side){
  if(!g)return ['等待有效关口','']
  if(!side)return [`各根均收在 ${px(g.low)} 至 ${px(g.high)}`,'任一侧收盘越界，区间路径结束']
  const edge=px(side>0?g.high:g.low)
  return [`先收在 ${edge} ${side>0?'之上':'之下'}`,side>0?`再收至 ${edge} 或以下即失守`:`再收至 ${edge} 或以上即失守`]
}
function describeFollow(d){
  const {follow:f,projection:p,current:r,pulse:{gates:g}}=d
  if(!f)return ''
  const steps=f.prices.length,last=f.prices.at(-1)
  const signal=!g?'起点暂无有效关口':f.hit?`第 ${f.hit} 根${routeName(g,f.first)}`+(f.reset?`，第 ${f.reset} 根失守`:'，此后未失守'):
     steps===p.horizon?'全程未越界':steps?'暂未越界':'等待下一根收盘'
  const stamp=last?` · ${time(last.at)} 实收 ${px(last.close)}（${pct(last.close/r.close-1)}）`:''
  const band=p.bands.at(-1)
  const verified=steps===p.horizon&&band?(last.close<band.p10?'，低于 P10':last.close>band.p90?'，高于 P90':'，落入 P10–90'):''
  return (f.broken?'行情中断，停止跟踪。':'')+signal+stamp+verified
}
function hero(d,info,ctx){
  const r=d.current
  const stamps=['1 小时','4 小时','24 小时','7 天']
  const label=d.follow?'固定推演起点':ctx.fixed?'历史回放':ctx.old?'本地快照':'本级收盘'
  return `<article class="card outlook-hero">
    <div class="headline"><div class="eyebrow"><span class="${d.follow||ctx.fixed||ctx.old?'amber':''}">${label}</span>　${tf(r.tf)} · ${local(r.closed)}　${px(r.close)}
      ${!d.follow && r.closed!==d.at?'　仅用主周期收盘前已知数据':''}</div>
      <h1><span class="tonebox ${tone(info.side)}">${arrow(info.side)}</span>${esc(info.title)}${info.title.includes(r.state.name)?'':`<span class="flag ${tone(r.state.side)}">${r.state.name}</span>`}${relativeTag(d.environment,info.side)}</h1>
      <p>${esc(info.detail)}。${esc(info.cross)}。${esc(info.watch)}。</p>
      ${d.calibration?.fast?`<p class="short-context" data-pulse-panel ${calibrationVisible(d.calibration)?'':'hidden'}>${esc(shortContext(d))}</p>`:''}</div>
    <div class="returns">${d.distances.map((x,i)=>`<div><small>近 ${stamps[i]}</small>${val(x.move,pct(x.move))}</div>`).join('')}</div>
  </article>`
}
function routeCard(d){
  const {projection:p,pulse:{gates:g},follow:f,current:r}=d
  const total=p.samples.length,valid=total>=p.minimum && !p.warning
  const names=gateNames(g)
  const now=f?(f.hit?f.first:f.prices.length===p.horizon?0:null):null
  const side=(v,name,cls)=>`<div><small>${name}</small><b class="${cls}">${px(v)}</b><small>相距 ${deltaAtr(v,r.close,d.atr)}</small></div>`
  return `<article class="card routes-card">
    <div class="row"><h3>三种路径</h3><small>按首次收盘越界分组 · 点击叠图</small></div>
    <p id="regimeNote" class="regime-note" hidden></p>
    ${g?`<div class="gate-prices">${side(g.low,names[0],'amber')}${side(g.high,names[1],'blue')}</div>
      <div class="route-list">${p.routes.map(x=>{
        const [trigger,reset]=scenario(g,x.side)
        const freq=valid?x.count/total:0
        const beyond=d.references.find(a=>a.side===x.side)
        const recent=d.recent?.[x.side>0?'up':x.side<0?'down':'inside']
        return `<button class="route" data-route="${x.side}" aria-pressed="false" aria-label="查看${routeName(g,x.side)}的映射路径" ${valid?'':'disabled'}>
          <span class="route-head"><b class="${tone(x.side)}">${arrow(x.side)}${routeName(g,x.side)}</b>
          ${x.side===now?'<i>实际路径</i>':''}
          <em>${recent!=null?`近期 ${rate(recent/total,1)}　`:''}${total?'相似 '+x.count+'/'+total:'暂无样本'}</em><strong>${valid?rate(freq,1):'—'}</strong></span>
          <span class="route-meter"><i class="${tone(x.side)}" style="width:${freq*100}%"></i></span>
          ${routeWeight(d.calibration,x.side,calibrationVisible(d.calibration))}
          <small class="regime-count" hidden></small>
          <span>${trigger}${beyond?'，再看'+beyond.source+' '+px(beyond.price):''}</span>
          <small>${reset}${x.side&&x.count?`（${x.reversed}/${x.count} 次）`:''}</small>
        </button>`
      }).join('')}</div>`:'<p class="copy">当前没有两个有效关口，等待高低区间形成。</p>'}
    <p class="route-note" id="routeNote">${esc(outcomeNote(d))}</p>
  </article>`
}
function projectionCard(d,ctx){
  const {current:r,projection:p,follow:f}=d
  const subset=d.environment?.comparable
  const end=p.bands.at(-1),n=p.horizon
  const actual=f?.prices.at(-1)?.close
  const outside=f?.broken||f?.prices.length===n&&end&&(actual<end.p10||actual>end.p90)
  const canLookBack=d.consecutive>n
  const ready=f && !f.broken && f.prices.length<n && ctx.latest>=r.closed+(f.prices.length+1)*d.tf*60000
  return `<article class="card forecast" id="projectionCard">
    <div class="row forecast-line"><h3>走势推演 <small>· ${spanName(d.tf*n)}</small></h3>
    <div class="forecast-length" role="group" aria-label="推演长度">${[3,6,12,24].map(k=>
      `<button data-horizon="${k}" aria-pressed="${n===k}" ${f?'disabled title="解除固定后可更改长度"':`title="${spanName(d.tf*k)}"`}>${k} 根</button>`).join('')}</div></div>
    <div class="legend"><span class="wideBand">相似 P10–90</span><span class="narrowBand">P25–75</span>
       ${pulseLegend(d.calibration,calibrationVisible(d.calibration))}
       <button id="medianDisplay" aria-pressed="${medianVisible()}" title="切换历史中位线，历史中位不保证优于价格不变" ${end?'':'disabled'}>中位线</button>
       ${d.recent?`<button id="recentDisplay" aria-pressed="${displayed.compare}" title="叠加最近 ${d.recent.starts.length} 个不筛相似度的窗口，比较逐根 P10–90">近期对照</button>`:''}
       ${subset?.p10!=null?`<button id="regimeDisplay" aria-pressed="false" title="只叠加与本次现货环境同组的 ${subset.matched} 条历史路径，主分布不变">同环境 ${subset.matched}</button>`:''}
       ${f?'<span class="actualLine">实收</span>':''}
       <small>${p.samples.length} 个相似窗口</small></div>
    <div id="pathPlot" tabindex="0" aria-label="历史行情与推演分布，左右键逐根查看">
      <svg id="pathSvg" role="img" aria-label="起点左边为实际收盘，右边为相似路径的分位数${f?'及已有实收':''}"></svg>
      <div id="pathTip" hidden></div></div>
    <button class="trace-note" id="traceNote" hidden></button>
    ${end?`<div class="forecast-readout">
      <div><small>到期 · 北京时间</small><b>${time(r.closed+n*d.tf*60000)}</b></div>
      <div id="centralRange" ${medianVisible()?'hidden':''}><small>末根 P25 – P75</small><b>${px(end.p25)} – ${px(end.p75)}</b></div>
      <div id="centralPrice" ${medianVisible()?'':'hidden'}><small>末根历史中位</small><b>${px(end.median)} <em class="${tone(end.median-r.close)}">${pct(end.median/r.close-1)}</em></b></div>
      <div><small>相似 P10 – P90</small><b>${px(end.p10)} – ${px(end.p90)}</b></div></div>`:
      `<div class="forecast-warning">${esc(p.warning)}</div>`}
    ${pulseReadout(d,calibrationVisible(d.calibration))}
    ${f?`<div class="follow-status${outside?' amber':''}"><b>已跟踪 ${f.prices.length} / ${n} 根</b>　${esc(describeFollow(d))}</div>`:''}
    <div class="row freeze-bar"><small>${f&&!ready&&!f.broken&&f.prices.length<n?'暂缺下一根，可在顶部手动同步。':f?'关口与样本固定在 '+time(r.closed):'只展示历史分布，不模拟成交。'}</small>
      <div class="group">${f?`<button class="btn" id="rewindPath">回到起点</button>
        <button class="btn" id="advancePath" ${ready?'':'disabled'}>下一根</button>
        <button class="btn" id="unpin">解除固定</button>`:
        `<button class="btn" id="previousPath" ${canLookBack?'':'disabled'} title="从 ${n} 根前重新推演，叠加已经收完的真实路径">回看上轮</button>
        <button class="btn primary" id="pinPath">${icon('clock')}固定推演</button>`}</div></div>
  </article>`
}
function matrix(d){
  return `<article class="card timeframes"><div class="titlebar"><h3>多周期行情</h3><small>截至 ${time(d.current.closed)} · 点击切换</small></div>
    <div class="scroll"><table class="matrix"><thead><tr><th>周期</th><th>最近收盘</th><th>状态</th><th>近六根</th><th>ADX</th><th>RSI</th><th>量比</th><th>收盘价</th><th>收盘时间</th></tr></thead>
    <tbody>${d.rows.map((x,i)=>`<tr data-tf="${x.tf}" data-asof="${d.current.closed}" class="${x.tf===d.tf?'selected':''}" title="${local(x.closed)} · ${esc(x.state.detail)} · 以 ${local(d.current.closed)} 为截止切换"><td><button>${tf(x.tf)}</button></td><td>${spark(x)}</td>
      <td><span class="flag ${tone(x.state.side)}">${x.state.name}</span></td><td>${val(d.pulse.frames[i].move,pct(d.pulse.frames[i].move))}</td>
      <td>${num(x.adx,1)}</td><td>${num(x.rsi,1)}</td><td>${num(x.volume)}</td><td>${px(x.close)}</td><td>${time(x.closed)}</td></tr>`).join('')}</tbody></table></div>
    <div class="footnote">${tf(d.tf)} · ${esc(d.current.state.detail)}。近六根涨跌按各周期分别计算。</div></article>`
}
function levels(d){
  const r=d.current,z=d.center
  const rows=[['前 20 根低 / 高',d.previousLow,d.previousHigh],['含本根 20 根区间',r.support,r.resistance],
    ['EMA20 / 50',r.average,d.ema50],[z&&!z.active?'前一中枢':'笔级中枢',z?.low,z?.high]]
  return `<article class="card level-card">
    <div class="row"><h3>结构与价位</h3><small>${esc(z?.phase||'中枢待确认')}</small></div>
    ${rows.map(([name,low,high])=>`<div class="row prices"><span>${name}</span><b>${px(low)} / ${px(high)}</b></div>`).join('')}
    <div class="row signal-head"><b>趋势切换</b><small>近 240 根内 · 点击回放</small></div>
    ${turns(d)}
    <div class="row signal-head"><b>笔级信号</b><button class="link" id="trendEvents">最近变更 ${icon('right')}</button></div>
    ${d.formal.length?signalList(d.formal):'<p class="copy">尚无正式确认</p>'}
    ${d.pending.length?`<div class="pending">${d.pending.map(e=>`<button data-event="${e.at}">待确认 · ${esc(e.name)} v${e.version}　${time(e.at)}</button>`).join('')}</div>`:'<small>当前无待确认预判</small>'}
  </article>`
}

export async function showTrend(ctx,signal,change){
  const d=await api(`analysis?market=${ctx.market}&tf=${ctx.tf}&at=${ctx.at}&horizon=${ctx.horizon}`+
    (ctx.origin!=null?'&origin='+ctx.origin:''),null,signal)
  if(signal.aborted)return
  const r=d.current,p=d.projection,g=d.pulse.gates
  if(d.market!==ctx.market||d.at!==ctx.at||d.tf!==ctx.tf||p.horizon!==ctx.horizon||
    (d.calibration && (d.calibration.at!==r.closed || d.calibration.horizon!==p.horizon))||
    (ctx.origin!=null&&r.closed!==ctx.origin))throw Error('分析时点已变化，请重新选择收盘')
  const state=anchor(d)
  state.expanded=ctx.showEnvironment||state.expanded||false
  const info=interpret(d.pulse,d.tf,r.close,r.volume,d.atr)
  const evidence=evidenceFor(d)
  $('trend').innerHTML=`<div class="pagebar card">
    <div class="periods">${periodButtons(ctx.tf)}</div>
    <div class="group"><button class="link" id="pathMethod">${icon('info')}计算说明</button>
    ${d.calibration?.selected?`<button class="btn" id="rollTest" title="只用分析起点前已经到期的 7、30 或 90 天历史行情">${icon('chart')}滚动回测</button>`:''}
    <button class="btn" id="saveTrend">${icon('download')}保存分析</button><button class="btn" data-goto="board">返回盘面 ${icon('right')}</button></div>
  </div>
  ${hero(d,info,ctx)}
  ${environmentBlock(d,info,state.expanded,(Math.ceil(ctx.first/14400000)+1)*14400000)}
  <div class="outlook-grid">${projectionCard(d,ctx)}${routeCard(d)}</div>
  ${pulseBlock(d,calibrationVisible(d.calibration))}
  ${durations(d,calibrationVisible(d.calibration))}
  <div class="outlook-grid lower-grid"><div class="column">
    ${matrix(d)}${pairCard(d)}<article class="card evidence-card"><div class="row"><h3>行情依据</h3><small>仅用已收盘行情</small></div>
    <div class="evidence-grid">${evidence.map(([name,desc])=>`<div><b>${name}</b><p>${esc(desc)}。</p></div>`).join('')}</div>
    <button class="link" id="saveRaw">${icon('download')}导出推演与复核数据 JSON</button></article>
    </div><div class="column">${auditBlock(d)}${levels(d)}</div></div>`
  $('localDisplay')?.setAttribute('aria-pressed',String(state.local))
  const draw=mountProjection(d,signal)
  if($('pulseDisplay'))$('pulseDisplay').onclick=e=>{
    const on=!calibrationVisible(d.calibration)
    showCalibration(d.calibration,on)
    e.currentTarget.setAttribute('aria-pressed',String(on))
    document.querySelectorAll('#trend [data-pulse-panel]').forEach(node=>node.hidden=!on)
    draw(state.side,state.sample)
  }
  if($('localDisplay'))$('localDisplay').onclick=e=>{
    state.local=!state.local
    e.currentTarget.setAttribute('aria-pressed',String(state.local))
    draw(state.side,state.sample)
  }
  const note=$('routeNote').textContent
  function select(side,index=null){
    state.side=side
    state.sample=index
    draw(side,index)
    const sample=index==null?null:p.samples[index]
    document.querySelectorAll('[data-route]').forEach(b=>b.setAttribute('aria-pressed',String(side===+b.dataset.route)))
    const item=p.routes.find(x=>x.side===side)
    const beyond=d.references.find(x=>x.side===side)
    $('routeNote').textContent=item?item.count?
      (item.median==null?'该组样本或整体分布不足，暂不显示中位。':`第 ${p.horizon} 根中位 ${px(item.median)}${item.firstAt!=null?'，首次越界中位 '+num(item.firstAt,1)+' 根':''}。`)+
      (beyond?`${beyond.reached}/${beyond.total} 条在失守前到达${beyond.source}。`:''):'没有映射路径先满足该条件。':note
    const regime=side==='regime'?d.environment.comparable:null
    $('regimeDisplay')?.setAttribute('aria-pressed',String(!!regime))
    document.querySelectorAll('.regime-count').forEach(el=>{
      el.hidden=!regime
      if(!regime)return
      const direction=+el.closest('[data-route]').dataset.route
      const count=direction===1?regime.upper:direction===-1?regime.lower:regime.inside
      el.textContent=`同环境 ${count}/${regime.matched} · ${rate(count/regime.matched)}`
    })
    $('regimeNote').hidden=!regime
    if(regime)$('regimeNote').textContent=`占比和蓝色区间按全部 ${p.samples.length} 个窗口计算，细线只叠加同环境 ${regime.matched} 个。`
    $('traceNote').hidden=!(sample||item?.count||regime)
    $('traceNote').textContent=(regime?`同环境 · ${regime.matched} 条映射路径`:sample?`叠加样本 · ${local(sample.start)}，原涨跌 ${pct(sample.move)}`:item?`叠加${routeName(g,side)} · ${item.count} 条映射路径`:'')+'　× 清除'
    if(regime)$('routeNote').textContent=`同环境样本来自 ${regime.clocks} 个四小时收盘。末根 P10–90 为 ${px(regime.p10)} – ${px(regime.p90)}。分组缩小了样本，不保证误差更小。`
  }
  bindEnvironment(state,select,change)
  if($('regimeDisplay'))$('regimeDisplay').onclick=()=>select(state.side==='regime'?null:'regime')
  $('traceNote').onclick=()=>select(null)
  if(state.side!=null||state.sample!=null)select(state.side,state.sample)
  if($('recentDisplay'))$('recentDisplay').onclick=e=>{
    const btn=e.currentTarget
    state.compare=!state.compare
    btn.setAttribute('aria-pressed',String(state.compare))
    draw(state.side,state.sample)
  }
  $('medianDisplay').onclick=()=>{
    showMedian(!medianVisible())
    $('medianDisplay').setAttribute('aria-pressed',String(medianVisible()))
    $('centralRange').hidden=medianVisible()
    $('centralPrice').hidden=!medianVisible()
    draw(state.side,state.sample)
  }
  document.querySelectorAll('[data-route]').forEach(b=>b.onclick=()=>select(state.side===+b.dataset.route?null:+b.dataset.route))
  document.querySelectorAll('[data-horizon]').forEach(b=>b.onclick=()=>{
    if(!d.follow&&ctx.horizon!==+b.dataset.horizon)change({horizon:+b.dataset.horizon})
  })
  document.querySelectorAll('[data-duration]').forEach(b=>b.onclick=()=>{
    if(d.follow)return
    if(ctx.horizon!==+b.dataset.duration)change({horizon:+b.dataset.duration})
    $('projectionCard').scrollIntoView({block:'center'})
  })
  if(d.follow){
    $('unpin').onclick=()=>change({origin:null})
    $('rewindPath').onclick=()=>change({at:r.closed})
    $('advancePath').onclick=()=>change({at:r.closed+(d.follow.prices.length+1)*d.tf*60000})
  }else{
    $('pinPath').onclick=()=>change({origin:r.closed,at:r.closed})
    $('previousPath').onclick=()=>change({origin:r.closed-p.horizon*d.tf*60000,at:r.closed})
  }
  $('pathMethod').onclick=()=>showMethod(d)
  if($('rollTest'))$('rollTest').onclick=()=>rolling(d,signal,change)
  $('trendEvents').onclick=()=>showEvents(d.events,'all','最近 12 条变更')
  bindPeer(d,change)
  $('saveRaw').onclick=()=>saveRaw(d)
  $('saveTrend').onclick=()=>saveReport(d,info,x=>scenario(g,x.side),evidence,describeFollow(d),outcomeNote(d))
  bindReview(d,change,select)
}
