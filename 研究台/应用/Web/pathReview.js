import { $, dialog, download, esc, icon, local, num, pct, px, rate, tf, time, tone, val } from './common.js'
import { routeName, spanName } from './lens.js'
import { pairSummary } from './marketContext.js'
import { worldReport } from './environment.js'
import { pulseMethod, pulseReport } from './calibration.js'

const average=(rows,key)=>rows.length?rows.reduce((s,x)=>s+x[key],0)/rows.length:null
const within=x=>x.actual>=x.low && x.actual<=x.high
function totals(p){
  const list=p.audit.scored
  const covered=list.filter(within).length
  const error=average(list,'error'),flat=average(list,'flatError'),n=list.length
  const verdict=!n?'缺少完整复核窗口':error>flat?'近期误差大于价格不变基准':
    error===flat?'近期误差与价格不变基准相同':'近期误差小于价格不变基准'
  return {covered,error,flat,n,verdict}
}
function comparison(p){
  const pairs=p.audit.scored.filter(s=>s.recent)
  const score=(which,key)=>average(pairs.map(s=>s[which]),key)
  const value=(name,key)=>({name,similar:score('similar',key),recent:score('recent',key)})
  return {n:pairs.length,rows:[value('区间误差','intervalScore'),value('首越误差','routeScore')]}
}
function scoreTable(p){
  const {n,rows}=comparison(p)
  if(!n)return ''
  return `<div class="dist-check"><div><span>同样本数 · ${n} 段</span><span>相似窗口</span><span>近期窗口</span></div>
    ${rows.map(x=>`<div><span>${x.name}</span><b class="${x.similar>x.recent?'amber':''}">${num(x.similar,4)}</b>
      <b>${num(x.recent,4)}</b></div>`).join('')}
    <small>两项都越低越好，橙色表示弱于直接取近期窗口。</small></div>`
}
function method(d){
  const p=d.projection
  return [
    `在本币种、本周期连续行情里，向前看最多 ${p.lookback.toLocaleString('en-US')} 根。每个起点先有 50 根完整收盘、有效量比和正 ATR14，随后 ${p.horizon} 根必须在本次起点之前全部收完。可用 ${p.searched} 个起点，其中 ${p.eligible} 个与当前同为上破、区间内或下破。`,
    `按价格相对均线、均线差、方向指标、ADX、RSI、MACD 柱、量比、六根方向效率和距两侧关口的距离找近邻。先按距离从近到远，同距优先近期，去掉后续区间互相重叠的记录，最多保留 ${p.limit} 个。选择过程不看后来的涨跌。`,
    `把各样本后续每根收盘相对起点的价差除以当时 ATR14，乘本次 ATR14 再加本次起价。每根分别取分位数，P10–90 和 P25–75 表示中间 80% 和 50% 的样本分布。少于 ${p.minimum} 个样本不画分布。映射曲线不是未来实价。`,
    '未突破先看前 20 根高低。已上破就看前高与突破柱高点，已下破就看跌破柱低点与前低。只看后续首次严格收在关口以外，等价和影线越界不算。此后收回或触及原关口记作失守，首越分类保持不变。路径按映射后的收盘归组。再从活动中枢、原通道和更大周期最近 20 根的高低中找关口外最近的一档。到达数只计首越当根至失守前收盘触及或越过该档的样本。',
    '历史复核倒取最近最多 40 个互不重叠的满期窗口。每个旧起点重做选样，用到期收盘检验。比较中位映射价和起点价的平均绝对误差，都除以该起点 ATR14。P10–90 落入率只看末根。复核与相似样本的分母不同。',
    '对照组从近到远取相同数量的合格窗口，不筛选相似度或突破方向。区间误差取 P10–90 宽度加上超出区间的距离的 10 倍，单位为 ATR。首越误差用三分类 Brier 分数，分别计算三组占比与实际归组（1 或 0）的差，平方后求和。两项均按可比段取均值，越小越好。',
    '市场环境取起点前最近的完整四小时收盘。BTC、ETH 现货按近 24 小时同涨、同跌、其余分组。另八币全有记录才判断广度，至少六涨、至少六跌和其余各成一组。两项都相同才属于同环境，先选样再分组，至少二十个才给出同环境区间。持仓量、实际费率和外部市场用于解读，不改变分组或策略。外部快照不能早于本机首次记录。情绪数据来源为 Alternative.me。',
    pulseMethod,
    '所有周期按推演起点对齐，缺口后重新预热。日线在北京时间 08:00 切分。双币同刻比较六根涨跌，另取最近 48 次逐根收益率的皮尔逊相关系数。对照币、正式点和待确认预判均不参与近邻选样。历史占比不代表未来概率，未模拟成交、滑点、手续费和资金费。'
  ]
}
export function showMethod(d){
  dialog('走势推演 · '+d.projection.version,`<div class="formulas">${method(d).map((s,i)=>
    `<h3>${['可用行情','怎么找相似窗口','怎么看分布','三种路径','逐段复核','区间和首越对照','市场环境','波动与首越校准','时间与限制'][i]}</h3><p>${s}</p>`).join('')}</div>
    <div class="dialogactions"><button class="btn" id="rawTrend">${icon('download')}保存完整数据 JSON</button></div>`)
  $('rawTrend').onclick=()=>saveRaw(d)
}
function compareText(p){
  const t=totals(p)
  return t.n?`可比 ${t.n} / ${p.audit.tested} 段，中位路径平均绝对误差 ${num(t.error,3)} ATR，价格不变 ${num(t.flat,3)} ATR，P10–90 落入 ${t.covered}/${t.n}。${t.verdict}。`:
    `已检查 ${p.audit.tested} 段，暂无可比窗口。`
}

export function auditBlock(d){
  const p=d.projection,t=totals(p)
  const s=d.stats,count=p.samples.length
  const old=`<div class="legacy-sample"><div class="row"><b>同状态对照 · ${esc(d.current.state.name)}</b><small>固定 6 根</small></div>
    <p>近 2,000 根内同状态的 ${s.count} 个不重叠窗口${s.count?`，上涨 ${s.up}，持平 ${s.count-s.up-s.down}，下跌 ${s.down}，中位涨跌 ${pct(s.median,3)}`:''}。仅按趋势状态筛选，独立于相似路径。</p></div>`
  return `<article class="card audit-card">
    <div class="row"><h3>历史复核</h3><button class="link" id="checkList" ${t.n?'':'disabled'}>逐段核对 ${icon('right')}</button></div>
    <div class="audit-metrics">
      <div><small>可比窗口</small><b>${t.n}<small> / ${p.audit.tested}</small></b></div>
      <div><small>中位线误差</small><b>${num(t.error,3)}</b></div>
      <div><small>价格不变</small><b>${num(t.flat,3)}</b></div>
      <div><small>落入 P10–90</small><b>${t.n?rate(t.covered/t.n,1):'—'}</b></div>
    </div>
    <p class="${t.n&&t.error>t.flat?'amber':''}">${t.verdict}。每段重选样本，比较第 ${p.horizon} 根的平均绝对误差，单位为起点 ATR。${t.n<p.audit.tested?`有 ${p.audit.tested-t.n} 段缺少可用分布。`:''}</p>
    <div class="audit-vis" aria-label="从早到晚各段到期收盘是否落在当时 P10 至 P90 内">${[...p.audit.scored].reverse().map(item=>
      `<button data-test="${item.start}" class="${within(item)?'inside':'outside'}" title="${local(item.start)} · ${within(item)?'范围内':'范围外'} · 点击复盘" aria-label="复盘 ${local(item.start)}"></button>`).join('')}</div>
    ${t.n?`<div class="row"><small>较早</small><small>区间内 ${t.covered} 段　<span class="amber">区间外 ${t.n-t.covered} 段</span></small><small>最近</small></div>`:''}
    ${scoreTable(p)}
    <div class="similar-footer"><b>本次相似窗口</b><div class="row"><span>${p.eligible} 个同位置起点中选取 ${count} 个</span>
      <button class="link" id="sampleList" ${count?'':'disabled'}>查看样本 ${icon('right')}</button></div>
      ${d.recent?`<small>近期组末根 P10–90　${px(d.recent.p10)} – ${px(d.recent.p90)}</small>`:''}</div>${old}</article>`
}
export function bindReview(d,change,select){
  const p=d.projection,checks=p.audit.scored
  const replay=start=>{
    const test=checks.find(x=>x.start===start)
    if(test){$('popup').close();change({origin:test.start,at:test.known})}
  }
  document.querySelectorAll('#trend [data-test]').forEach(el=>el.onclick=()=>replay(+el.dataset.test))
  $('checkList').onclick=()=>{
    dialog('逐段复核 · '+p.horizon+' 根',`<div class="review-table"><p>${compareText(p)}点击起点查看当次分布和实际收盘。</p>
      <div class="scroll"><table><thead><tr><th>推演起点 · 北京</th><th>样本</th><th>P10 – P90</th><th>中位</th><th>实收</th><th>误差 / ATR</th><th>不变 / ATR</th></tr></thead>
      <tbody>${checks.map(x=>`<tr><td><button class="link" data-test="${x.start}">${local(x.start)}</button></td><td>${x.samples}</td>
      <td>${px(x.low)} – ${px(x.high)}</td><td>${px(x.median)}</td><td class="${within(x)?'':'amber'}">${px(x.actual)}</td>
      <td>${num(x.error,3)}</td><td>${num(x.flatError,3)}</td></tr>`).join('')}</tbody></table></div></div>`)
    $('popbody').querySelectorAll('[data-test]').forEach(el=>el.onclick=()=>replay(+el.dataset.test))
  }
  $('sampleList').onclick=()=>{
    const group=d.environment?.comparable,subset=new Set(group?.indices)
    dialog('相似窗口 · '+p.samples.length+' 个',`<div class="review-table"><p>按特征距离由近到远。点时间回到原盘面，点“叠图”把历史路径按起点 ATR 移到当前图上。原涨跌为该样本自身首尾收盘变化，首越和收回按映射后的路径判定。</p>
      ${subset.size?`<label class="sample-filter"><input type="checkbox" id="sameOnly" ${$('regimeDisplay')?.getAttribute('aria-pressed')==='true'?'checked':''}>只看同现货环境的 ${subset.size} 个窗口　<small>环境已知 ${group.known} / ${p.samples.length} 个</small></label>`:''}
      <div class="scroll"><table><thead><tr><th>起点 · 北京</th><th>结果可见</th><th>距离</th><th>原涨跌</th><th>路径</th><th>首越 / 收回</th><th></th></tr></thead>
      <tbody>${p.samples.map((s,i)=>`<tr data-same="${subset.has(i)}"><td><button class="link" data-event="${s.start}">${local(s.start)}${subset.has(i)?' · 同':''}</button></td>
        <td>${time(s.known)}</td><td>${num(s.distance,3)}</td><td>${val(s.move,pct(s.move,3))}</td>
        <td class="${tone(s.first)}">${routeName(d.pulse.gates,s.first)}</td><td>${s.hit??'—'} / ${s.reset??'—'}</td>
        <td><button class="link" data-sample="${i}" ${p.warning||s.steps.some(v=>d.current.close+v*d.atr<=0)?'disabled title="映射价格无效或样本不足"':''}>叠图</button></td></tr>`).join('')}</tbody></table></div></div>`)
    const filter=$('sameOnly')
    if(filter){
      filter.onchange=()=>$('popbody').querySelectorAll('tr[data-same=false]').forEach(r=>r.hidden=filter.checked)
      filter.onchange()
    }
    $('popbody').querySelectorAll('[data-sample]').forEach(el=>el.onclick=()=>{
      $('popup').close()
      select(null,+el.dataset.sample)
      $('projectionCard').scrollIntoView({block:'nearest'})
    })
  }
}
const stem=d=>`${d.market}-${d.tf}m-${d.current.closed}-h${d.projection.horizon}${d.follow?'-replay-'+d.at:''}`
export function saveRaw(d){
  download(stem(d)+'.json',new Blob([JSON.stringify({venue:'OKX',clock:'UTC ms',method:method(d),...d},null,2)],{type:'application/json'}))
}
export function saveReport(d,info,routeText,evidence,followText,summary){
  const {projection:p,current:r,pulse:{gates:g},stats:s}=d
  const md=[`# ${d.market} · ${tf(d.tf)} 行情分析与走势推演`,
    `OKX · 北京时间 ${local(r.closed)}，收盘 ${px(r.close)}。观察截止 ${local(d.at)}，${p.version}，连续 ${d.consecutive} 根。`,
    '## '+info.title,info.detail+'。'+info.cross+'。'+info.watch+'。',
    ...worldReport(d,info),...pulseReport(d),'## 量价和结构依据',
    ...evidence.map(([key,text])=>`- ${key}　${text}`),
    `前 20 根低 / 高 ${px(d.previousLow)} / ${px(d.previousHigh)}，含本根区间 ${px(r.support)} – ${px(r.resistance)}，ATR14 ${num(d.atr,4)}。`,
    '## 多周期收盘',...d.rows.map((x,i)=>`- ${tf(x.tf)} · ${local(x.closed)} 收盘 ${px(x.close)}，${x.state.name}，近六根 ${pct(d.pulse.frames[i].move)}，ADX ${num(x.adx)}，RSI ${num(x.rsi)}，量比 ${num(x.volume)}`),
    '## 四档期限对照',...d.durations.map(a=>`- ${a.horizon} 根 · ${a.count} 个相似窗口　`+(a.warning||`末根 P10–90 为 ${px(a.end.p10)} – ${px(a.end.p90)}，先上越 ${a.up} 个，区间内 ${a.inside} 个，先下越 ${a.down} 个。`)),
    `## 后续 ${p.horizon} 根 · ${spanName(d.tf*p.horizon)}`,
    g?`上关口 ${px(g.high)}，下关口 ${px(g.low)}。按 ${p.samples.length} 个相似窗口的首次收盘越界归类。`:'暂未形成关口。',
    summary,
    ...(g?p.routes.map(x=>`- ${routeName(g,x.side)}　${routeText(x).join('。')}。${x.count} 个，${x.side?'其中失守 '+x.reversed+' 个，':''}末根中位 ${px(x.median)}。`):[]),
    ...d.references.map(a=>`- ${a.side>0?'上':'下'}一档　${a.source} ${px(a.price)}，失守前到达 ${a.reached}/${a.total} 个。`),
    ...(d.recent?[`同期起点前最近的 ${d.recent.starts.length} 个完整窗口，不筛相似度，先上越 ${d.recent.up} 个，全程区间内 ${d.recent.inside} 个，先下越 ${d.recent.down} 个。末根 P10–90 为 ${px(d.recent.p10)} 至 ${px(d.recent.p90)}。`]:[]),
    ...p.bands.map((b,i)=>`- 第 ${b.step} 根　${local(r.closed+b.step*d.tf*60000)}　P10 / P25 / 中位 / P75 / P90　${[b.p10,b.p25,b.median,b.p75,b.p90].map(px).join(' / ')}`+
      (d.recent?`　近期 P10–90　${px(d.recent.bands[i].p10)} – ${px(d.recent.bands[i].p90)}`:'')),
    ...(d.follow?['## 固定起点复盘',followText,...d.follow.prices.map(b=>`- ${local(b.at)} 实收 ${px(b.close)}`)]:[]),
    '## 双币联动与趋势切换',pairSummary(d),...d.turns.map(t=>`- ${local(t.at)}　${t.before} → ${t.after}　收盘 ${px(t.price)}`),
    '## 正式点与预判',...d.formal.map(x=>`- 正式确认 ${x.name} v${x.version}　${local(x.at)} 收盘 ${px(x.close)}`),
    ...d.pending.map(x=>`- 仍待确认 ${x.name} v${x.version}　${local(x.at)} 收盘 ${px(x.close)}`),
    '## 历史复核',compareText(p),...comparison(p).rows.map(x=>`- ${x.name}　相似窗口 ${num(x.similar,4)}，近期窗口 ${num(x.recent,4)}，可比 ${comparison(p).n} 段。`),
    `同状态 2,000 根内的固定六根对照 ${s.count} 个，上涨 ${s.up}，下跌 ${s.down}，中位 ${pct(s.median,4)}。`,'## 计算与限制',...method(d)]
  download(stem(d)+'.md',new Blob([md.join('\n\n')],{type:'text/markdown;charset=utf-8'}))
}
