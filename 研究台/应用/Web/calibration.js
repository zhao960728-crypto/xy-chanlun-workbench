import { $, esc, local, num, pct, px, rate, signed, spanName, time } from './common.js'

const modeName={market:'四小时十币 + 十五分钟六币',slow:'四小时十币',local:'本币与时段'}
const legs=[['upper','先上越'],['inside','未越界'],['lower','先下越']]
const symbols=['BTC','ETH','SOL','XRP','DOGE','ADA']
export const pulseKey=c=>c?.showByDefault?'pulse':'pulseHour'
export const pulseOn=(c,options)=>!!c?.selected && !!options[pulseKey(c)]
export const modeTitle=q=>q?.mode==='market'?'大盘校准':q?.mode==='slow'?'四小时校准':'本币校准'
export const priceRange=b=>px(b.p10)+' – '+px(b.p90)
const last=q=>q.bands.at(-1)
const width=q=>last(q).p90-last(q).p10
const share=(q,key)=>q[key]/q.total
const highest=q=>legs.filter(([k])=>q[k]===Math.max(q.upper,q.inside,q.lower)).map(([,v])=>v).join(' / ')
export function margin(q){
  const rank=legs.map(([key,name])=>({n:q[key],name})).sort((a,b)=>b.n-a.n)
  const delta=100*(rank[0].n-rank[1].n)/q.total
  return {value:delta,top:highest(q),next:rank[1].name,
    label:delta?`前两位“${rank[0].name}”与“${rank[1].name}”相差 ${num(delta,1)} 个百分点。`:highest(q)+'并列。'}
}
const pathSummary=q=>legs.map(([key,name])=>name+' '+rate(share(q,key),1)).join('　')
const changes=c=>width(c.selected)/width(c.local)-1
const variants=c=>[c.local,c.slow,c.selected].filter(Boolean)
function impact(c){
  if(!c.local)return c.notice||'按本币量价和时段校准。'
  const d=changes(c)
  const delta=legs.map(([key,name])=>[name,100*(share(c.selected,key)-share(c.local,key))])
    .sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]))[0]
  const range=Math.abs(d)<.0005?'末根区间宽度基本不变':`末根区间${d>0?'放宽':'收窄'} ${rate(Math.abs(d))}`
  const move=Math.abs(delta[1])<.05?'三类路径权重基本不变':`“${delta[0]}”权重${delta[1]>0?'增加':'减少'} ${num(Math.abs(delta[1]),1)} 个百分点`
  return `与只看本币相比，${range}，${move}。`
}

export function boardCalibration(view,b,options){
  const c=view.calibration
  if(!c || c.at!==b.closed || view.closed!==b.closed || !view.timely)return ''
  if(!c.selected)return view.tf<=60?`<small class="pulse-off">${esc(c.notice)}</small>`:''
  if(!pulseOn(c,options))return ''
  const q=c.selected,quick=c.fast
  const label=quick?`六币近 1 小时 ${quick.up} 涨 ${quick.down} 跌`:modeName[q.mode]
  const note=c.local?'较本币 '+pct(changes(c),1):view.tf<=15?'大盘缺档':spanName(view.tf*c.horizon)
  return `<div class="board-pulse" title="${esc([modeName[q.mode],c.notice,impact(c),pathSummary(q)].filter(Boolean).join(' · '))}">
    <div><b>${modeTitle(q)}</b><strong>${priceRange(last(q))}</strong></div>
    <div><span>${label}</span><span>${note}</span></div>
    <small>${spanName(view.tf*c.horizon)}后 P10–90 · ${highest(q)}${margin(q).value?'领先 '+num(margin(q).value,1)+' 个百分点':'并列'}</small></div>`
}

// 一小时六币与四小时快照中的 24h 变化可能相反。保留两个独立时钟，不将涨跌家数解释为胜率。
export function shortContext(d){
  const a=d.calibration?.fast,b=d.environment?.breadth
  if(!a || !b)return ''
  const direction=Math.sign(a.up-a.down)
  const spread=a.up===6?'全部上涨':a.down===6?'全部下跌':a.up+a.down===0?'全部持平':`${a.up} 涨 ${a.down} 跌`
  const slow=b.direction>0?'偏强':'偏弱'
  const relative=!direction?'涨跌家数相同':!b.direction?'双币与八币日内方向未形成一致判断':
    direction===b.direction?`与 24 小时${slow}的背景一致`:`与 24 小时${slow}的背景相反`
  return `截至 ${time(a.closed)}，六币近一小时${spread}，${relative}。`
}

export function pulseLegend(c,on){
  if(!c?.selected)return ''
  return `<button id="pulseDisplay" aria-pressed="${on}" title="${c.showByDefault?'叠加校准后每根收盘的 P10–90，隐藏后仅保留原推演':'小时级只作实验对照，手动开启'}">${modeTitle(c.selected)}${c.showByDefault?'':' · 实验'}</button>`+
    (c.local?'<button id="localDisplay" aria-pressed="false" title="叠加相同方法去掉所有市场输入后的 P10–90">去掉大盘</button>':'')
}

function followResult(d){
  const f=d.follow,c=d.calibration
  if(!f || f.broken || f.prices.length!==c.horizon)return ''
  const actual=f.prices.at(-1).close
  const b=last(c.selected)
  const state=actual<b.p10?'低于下界':actual>b.p90?'高于上界':'落在区间内'
  const side=f.first===1?'先上越':f.first===-1?'先下越':'未越界'
  return `校准复盘 · 实收${state}，实际${side}，按最大权重${c.selected.first===f.first?'命中':'未命中'}。`
}
export function pulseReadout(d,on){
  const c=d.calibration
  if(!c)return ''
  if(!c.selected)return `<small class="pulse-off">${esc(c.notice)}</small>`
  const q=c.selected,finish=followResult(d)
  return `<div class="pulse-readout" data-pulse-panel ${on?'':'hidden'}>
    <div><b>${modeTitle(q)} · 末根 P10–90</b><strong>${priceRange(last(q))}</strong></div>
    <p>${esc(impact(c))}${c.local&&c.notice?esc(c.notice):''}${margin(q).label}</p>${finish?`<p>${finish}</p>`:''}</div>`
}
export function routeWeight(c,side,on){
  if(!c?.selected)return ''
  const key=legs[1-side][0],value=share(c.selected,key)
  const ref=c.local?share(c.local,key):null
  return `<span class="pulse-route" data-pulse-panel ${on?'':'hidden'}><b>校准权重 ${rate(value)}</b>${ref==null?'':`<small>仅本币 ${rate(ref)}　${signed((value-ref)*100,1)} 个百分点</small>`}</span>`
}

function paired(c){
  const use=(c.checks||[]).filter(v=>v.mode===c.selected.mode)
  const mean=(key,k)=>use.reduce((a,v)=>a+Number(v[key][k]),0)/use.length
  const keys=c.local?['legacy','local','selected']:['legacy','selected']
  const names={legacy:'相似窗口',local:'仅本币',selected:modeTitle(c.selected)}
  return {use,rows:!use.length?[]:keys.map(k=>[names[k],num(mean(k,'interval'),3),num(mean(k,'brier'),4),
    rate(mean(k,'correct')),rate(mean(k,'covered'))])}
}
function evidence(c){
  const a=c.fast,visible=[]
  if(c.fourHour)visible.push(`十币四小时截至 ${local(c.fourHour)}`)
  if(a)visible.push(`六币十五分钟截至 ${local(a.closed)}。近一小时 ${a.up} 涨、${6-a.up-a.down} 平、${a.down} 跌，平均绝对涨跌幅为近七天的 ${num(a.movement)} 倍。BTC、ETH 合计成交额为近七天同长度均值的 ${num(a.majorVolume)} 倍，另四币为 ${num(a.otherVolume)} 倍。`)
  return visible
}
function table(cols,rows){
  return `<div class="scroll"><table><thead><tr>${cols.map(x=>`<th>${x}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r=>`<tr>${r.map(v=>`<td>${v}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
export function pulseBlock(d,on){
  const c=d.calibration
  if(!c?.selected)return ''
  const a=c.fast,{rows,use}=paired(c)
  const p=variants(c).map(q=>[q.mode==='local'?'仅本币与时段':q.mode==='slow'?'再加四小时十币':'再加十五分钟六币',
    priceRange(last(q)),...legs.map(([key])=>rate(share(q,key)))])
  const detail=a?`<div class="pulse-coins">${a.changes.map((v,i)=>`<span>${symbols[i]} <b class="${v>0?'pos':v<0?'neg':''}">${pct(v)}</b></span>`).join('')}</div>`:''
  return `<article id="pulseReview" class="card" data-pulse-panel ${on?'':'hidden'}>
    <div class="row"><h3>${c.local?'大盘如何影响推演':'本币校准与核对'}</h3><small>${modeName[c.selected.mode]} · ${c.version}</small></div>
    <div class="pulse-tables">
      <div><h4>本轮推演 · ${spanName(d.tf*c.horizon)}后</h4>
        ${table(['输入','末根 P10–90','先上越','未越界','先下越'],p)}
        <p>权重按整段首次收盘越界划分。末根可以收回，权重不能当作到期涨跌胜率。</p></div>
      <div><h4>相同起点复核 · ${use.length} / ${d.projection.audit.tested} 段</h4>
        ${rows.length?table(['方法','区间误差','首越误差','首越命中','区间落入'],rows):'<p>暂时没有使用相同输入且已经到期的窗口。</p>'}
        <p>${use.length?time(use.at(-1).start)+' 至 '+time(use[0].known)+'。':''}仅取同一档输入，区间与首越误差越低越好。短期复核不能证明长期优势。</p></div>
    </div>
    ${a?`<div class="pulse-tape"><small>近一小时 · 现货</small>${detail}</div>`:''}
    <div class="pulse-proof">${evidence(c).map(esc).join('。')} ${esc(c.notice||'')}</div>
    <small>训练最后到期 ${local(c.trainedThrough)} · ${num(c.references,0)} 条双币参考轨迹及其镜像 · 持仓、费率、外部指数只用于解读。</small>
  </article>`
}
export function pulseReport(d){
  const c=d.calibration
  if(!c)return []
  const title='## 区间与首越校准 · '+c.version
  if(!c.selected)return [title,c.notice]
  const {rows,use}=paired(c)
  return [title,`计算时点 ${local(c.at)}，最早可用 ${local(c.active)}，训练最后到期 ${local(c.trainedThrough)}，${c.references} 条双币参考轨迹及其镜像。${c.showByDefault?'':'仅实验对照。'}`,
    shortContext(d),...evidence(c),c.fast?symbols.map((k,i)=>k+' '+pct(c.fast.changes[i])).join('　'):'',
    ...variants(c).map(q=>`- ${modeName[q.mode]}　末根 P10–90 为 ${priceRange(last(q))}，${pathSummary(q)}。`),
    impact(c),margin(c.selected).label,c.local?c.notice:'',followResult(d),
    ...(c.durations||[]).map(q=>`- ${q.horizon} 根　校准区间 ${priceRange(q.end)}，${pathSummary(q)}。`),
    ...c.selected.bands.map(b=>`- 第 ${b.step} 根　校准 P10–90　${priceRange(b)}`),
    `按同一档输入复核 ${use.length} / ${d.projection.audit.tested} 段，误差越小越好。`,
    ...rows.map(([label,i,b,h,v])=>`- ${label}　区间误差 ${i} ATR，首越误差 ${b}，首越命中 ${h}，末根落入 ${v}。`),
    '权重不表示涨跌胜率。区间与首越改进不能直接推断方向或交易表现。'].filter(Boolean)
}
export const pulseMethod='校准层独立于相似窗口。使用启用日前训练的模型，按各步的时段、本币波动和量价变化调整轨迹尺度。1、5、15 分钟再用十币四小时现货，齐全时结合六币十五分钟波幅、分歧与成交额。缺少七天完整记录则减少输入，30 和 60 分钟只校准本币尺度。短周期的中心微调最多为外区间半宽的 30%，两小时后减弱，三小时归零。参考轨迹和镜像各取相同权重，镜像不增加独立样本。三类并列优先未越界，再取先上越。快照按交易所收盘时钟重建，实际接收可能延迟。区间和权重只用于研究。'
