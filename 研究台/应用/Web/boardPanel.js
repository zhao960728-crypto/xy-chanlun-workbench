import { $, px, num, local, time, tf, coin, download, tone, esc, signalList, showEvents, dialog, icon, api, toast } from './common.js'
import { defaults, oscillators, channelState, phaseLabel } from './boardData.js'
import { currentPoints, reviewButton, showReview } from './chanReview.js'
import { priceButton, showPrices, focusPrice } from './priceReview.js'
import { flowButton } from './flowReview.js'
import { pulseButton, showPulse } from './minutePulse.js'
import { closeButton, showCloseTrial } from './closeTrial.js'
import { renderLens } from './lens.js'

const percent=v=>v==null?'—':num(v,3)+'%'
const row=(name,value,color='')=>`<div class="row"><span>${name}</span><span class="read ${color}">${value}</span></div>`
const grade=b=>b.trend==='上行趋势'?'pos':b.trend==='下行趋势'?'neg':'neutral'
let technical=false
const diagnostic=b=>b.count<50?`连续 ${b.count} 根，趋势判定需要 50 根`:
  `收盘 ${b.close>b.ema20?'>':b.close<b.ema20?'<':'='} EMA20 ${b.ema20>b.ema50?'>':b.ema20<b.ema50?'<':'='} EMA50，${b.plus===b.minus?'±DI 持平':b.plus>b.minus?'+DI 占优':'−DI 占优'}，ADX ${b.adx<20?'<':'≥'} 20`

function trace(rows,i,key,color){
  const b=rows[i],points=rows.slice(i+1-Math.min(b.count,32),i+1).map(r=>r[key])
  const values=points.filter(x=>x!=null)
  if(values.length<2)return ''
  const lo=Math.min(...values),hi=Math.max(...values)
  let path='',first=true
  points.forEach((v,j)=>{
    if(v==null){first=true;return}
    path+=(first?'M':'L')+(j*56/(points.length-1)).toFixed(1)+' '+(hi===lo?11:20-18*(v-lo)/(hi-lo)).toFixed(1)
    first=false
  })
  return `<svg class="trace" viewBox="0 0 56 22" aria-hidden="true" style="color:var(--${color})"><path d="${path}"/></svg>`
}

function barMeter(b,low,high){
  const place=high===low?(b.close===high?50:b.close>high?100:0):Math.max(0,Math.min(100,15+70*(b.close-low)/(high-low)))
  return `<div class="zonebar" style="--place:${place}%"></div>
    <div class="row"><small>下沿 <b class="read">${px(low)}</b></small><small>上沿 <b class="read">${px(high)}</b></small></div>`
}

export function updatePanel(view,i,mode,options){
  const b=view.rows[i],z=b.center,missing=!view.timely && i===view.rows.length-1 && !mode
  const metric=(key,name,label,min,color,osc)=>{
    const value=b[key],status=value==null?(b.count<min?`${b.count}/${min} 根`:'无均量'):label
    return `<button class="metric ${osc && [options.osc,options.compare].includes(osc)?'selected':''}"
      ${osc?`data-indicator="${osc}"`:'data-volume'} title="${osc?'查看 '+oscillators[osc]+' 副图':'切换前 20 根均量线'} · 折线为截至本根最近 32 根的变化">
      <span>${name}<small>${status}</small></span><span><strong>${num(value)}</strong>${trace(view.rows,i,key,color)}</span></button>`
  }
  const level=channelState(b),direction=level==='收盘上破'?'pos':level==='收盘下破'?'neg':''
  const selected=mode==='locked'?'锁定':mode==='hover'?'光标':missing?'上次':'周期'
  renderLens(view,b,mode,missing,options)
  $('gateLines')?.setAttribute('aria-pressed',String(options.gates))
  const ema=(v,n)=>b.count<n?`<span title="连续 ${b.count} 根，EMA${n} 预热中" class="muted">预热</span>`:px(v)
  $('indicators').innerHTML=`<div class="row"><h3>指标速览 · ${tf(view.tf)}</h3>
    <button class="flag ${missing?'amber':grade(b)}" ${mode?`data-event="${b.closed}"`:'data-goto="trend"'}
    title="${missing?'应有的完整周期缺失':esc(diagnostic(b))} · ${mode?'定位到该收盘':'查看走势推演'}">${missing?'收盘缺失':b.trend}${icon('right')}</button></div>
    <div class="row reading-time"><span class="${mode?'amber':''}">${selected}收盘　${time(b.closed)}</span>
    <button class="link" id="details">全部指标 ${icon('right')}</button></div>
    <div class="indicators">
    ${metric('rsi','RSI 14',b.rsi>=70?'超买':b.rsi<=30?'超卖':'中性区',15,'violet','rsi')}
    ${metric('adx','ADX 14',b.adx>=20?'有方向':'弱趋势',28,'blue','dmi')}
    ${metric('atr','ATR 14',percent(b.atrPercent),15,'gold','atr')}
    ${metric('ratio','量比 20',b.ratio>=1.5?'放量':b.ratio<.8?'缩量':'常态',21,'up','')}
    </div>
    ${row('MACD 柱',b.count<34?'预热':num(b.hist),b.count<34?'muted':tone(b.hist))}
    ${row('+DI / −DI',`<span class="pos">${num(b.plus)}</span>　/　<span class="neg">${num(b.minus)}</span>`)}
    ${row('EMA20 / 50',ema(b.ema20,20)+'　/　'+ema(b.ema50,50))}`
  $('levels').innerHTML=`<div class="row"><h3>前 20 根通道</h3>
      <button class="flag ${direction}" data-channel title="切换主图通道 · 不含当前柱">${level} ${icon('right')}</button></div>
    ${b.high20!=null?barMeter(b,b.low20,b.high20):`<small>连续 ${b.count} / 21 根</small>`}
    <div class="row zonehead"><h3>${z&&!z.active?'前一中枢':'笔级中枢'}</h3>
    ${z?`<button class="link" data-event="${z.formed}" title="回放至中枢首次确认 ${local(z.formed)}">${z.units} 笔 · ${esc(z.phase)} ${icon('right')}</button>`:'<small>尚未确认</small>'}</div>
    ${z?barMeter(b,z.low,z.high):''}`
  activity(view,b)
  $('details').onclick=()=>showDetails(view,b)
}

function activity(view,b){
  const events=view.overlay.events
  const latest=view.changes.slice(Math.max(0,b.through-5),b.through).reverse()
  const changes=latest.map(r=>`<button class="event change" data-event="${r.at}" title="${esc(comparison(r))}">
    <span class="flag ${tone(r.side)}">${esc(r.group)}</span><span>${esc(r.name)}</span><time>${time(r.at)}</time>${icon('right')}</button>`).join('')
  const pending=b.pending.map(p=>`<button data-event="${p.at}" title="定位到该版本首次可见的收盘">待确认 · ${esc(p.name)} v${p.version}　${time(p.at)}</button>`).join('')
  $('signals').innerHTML=`<div class="row"><div class="activity">
    <button aria-pressed="${!technical}" data-log="chan">缠论信号</button><button aria-pressed="${technical}" data-log="indicator">指标变化</button></div>
    <button class="link" id="events">查看记录 ${icon('right')}</button></div>
    ${technical?changes||'<div class="empty">图内暂无变化</div>':
    reviewButton(view,b)+priceButton(view,b)+flowButton(view,b)+pulseButton(view,b)+closeButton(view,b)+currentPoints(b)+(pending?`<div class="pending">${pending}</div>`:'')+signalList(events.slice(b.head,b.head+5))}`
  if($('flowReview'))$('flowReview').onclick=()=>showPrices(view,b,{flag:'flow',source:$('flowReview').dataset.source})
  if($('minutePulse'))$('minutePulse').onclick=()=>showPulse(view,b)
  if($('closeTrial'))$('closeTrial').onclick=()=>showCloseTrial(view,b)
  if($('priceReview'))$('priceReview').onclick=()=>{
    showPrices(view,b,{flag:focusPrice(b.priceSignals)})
  }
  if(!technical)$('chanReview').onclick=()=>{
    const last=view.chanLog.notices[b.noticed-1]
    showReview(view,b,last?.quick?'quick':last?.selected?'selected':last?.enhanced?'enhanced':last?'first':'quick')
  }
  $('signals').querySelectorAll('[data-log]').forEach(el=>el.onclick=()=>{
    technical=el.dataset.log==='indicator'
    activity(view,b)
  })
  $('events').onclick=()=>technical?showChanges(view.changes.slice(0,b.through).reverse()):showEvents(events.slice(b.head))
}

function comparison(r){
  const precision=Math.abs(r.value-r.level)<.001?8:4
  return num(r.value,precision)+' '+(r.value>r.level?'>':r.value<r.level?'<':'=')+' '+num(r.level,precision)
}

function showChanges(items,filter='全部',limit=80){
  const all=items.filter(r=>filter==='全部'||r.group===filter)
  dialog('指标变化',`<div class="pills">${['全部','量价','趋势','动能'].map(k=>`<button data-group="${k}" class="${k===filter?'active':''}">${k}</button>`).join('')}</div>
    <p>图内截至所选收盘有 ${all.length} 条。右侧时间可回放。数值分别为当时读数与比较线，交叉用相邻两根完整收盘判定。这里仅列指标变化，不计作缠论点或交易。</p>
    ${all.slice(0,limit).map(r=>`<article class="event-detail"><div class="row"><b class="${tone(r.side)}">${esc(r.name)}</b>
      <button class="link" data-event="${r.at}">${local(r.at)} ${icon('right')}</button></div>
      <span class="mono">${esc(comparison(r))}</span></article>`).join('')||'<p>这一组暂无记录</p>'}
    ${all.length>limit?'<button class="btn" id="moreChanges">查看更多</button>':''}`)
  $('popbody').querySelectorAll('[data-group]').forEach(el=>el.onclick=()=>showChanges(items,el.dataset.group))
  if($('moreChanges'))$('moreChanges').onclick=()=>{
    const scroll=$('popbody').scrollTop
    showChanges(items,filter,limit+80)
    $('popbody').scrollTop=scroll
  }
}

function showDetails(view,b){
  const warm=(v,n,fmt=num)=>b.count<n?`预热 ${b.count}/${n} 根`:fmt(v)
  const values=[
    ['开 / 高 / 低 / 收',[b.open,b.high,b.low,b.close].map(px).join(' / ')],
    ['成交量 · '+coin(view.quote.id),num(b.volume,4)],['前 20 根均量',num(b.meanVolume20,4)],
    ['前 20 根低 / 高',[b.low20,b.high20].map(px).join(' / ')],
    ['EMA 20 / 50 / 200',[20,50,200].map(n=>warm(b['ema'+n],n,px)).join(' / ')],
    ['BOLL 上 / 中 / 下',[b.upper,b.mid,b.lower].map(px).join(' / ')],['带宽',percent(b.bandwidth)],
    ['DIF / DEA / 柱',warm(null,34,()=>[b.dif,b.dea,b.hist].map(v=>num(v,4)).join(' / '))],
    ['RSI 14',num(b.rsi)],['K / D / J',[b.k,b.d,b.j].map(v=>num(v)).join(' / ')],
    ['+DI / −DI / ADX',[b.plus,b.minus,b.adx].map(v=>num(v)).join(' / ')],
    ['ATR / ATR%',num(b.atr,4)+' / '+percent(b.atrPercent)],
    ['量比 20',b.meanVolume20===0?'前 20 根均量为零':num(b.ratio)],
  ]
  dialog(`${coin(view.quote.id)} · ${tf(view.tf)}收盘指标`,`<p>北京时间 ${local(b.openTime)} 至 ${local(b.closed)}<br>连续 ${b.count.toLocaleString('en-US')} 根 · ${b.trend} · ${esc(diagnostic(b))}</p>
    <div class="readings">${values.map(([name,value])=>row(name,value)).join('')}</div>
    <p>${view.indicatorVersion} · 缺口后重新预热，数值只取截至这根收盘的行情。</p>
    <div class="dialogactions"><button class="btn" id="formula">计算说明</button><button class="btn primary" data-event="${b.closed}">回放到此刻</button></div>`)
  $('formula').onclick=showFormulas
}

function showFormulas(){
  dialog('指标计算与时点',`<div class="formulas">
    <h3>周期和时点</h3><p>所有时间为北京时间，日线按 UTC 00:00 切分，即北京 08:00。横轴和十字线标注收盘时间，顶部行情为所选分钟，周期图只到最近完整收盘。单击锁定读数，双击回放。缺口以虚线分隔，指标从下一段首根重新计算。</p>
    <h3>价格与成交量</h3><p>EMA 20、50、200 从首根收盘递推，满相应根数再显示。BOLL 为含当前柱的 20 根收盘均值 ± 2 倍总体标准差，带宽为上下轨之差除以中轨。通道取此前 20 根最高与最低，均量线也排除本根。量比为本根量除以前 20 根均量，均量为零时留空。量比 ≥ 1.5 标放量，低于 0.8 标缩量。</p>
    <h3>行情研判与推演</h3><p>周期栏展示各周期的趋势和近六根涨跌，按所看主柱的收盘对齐。蓝、金线标出下一步观察的上下关口。未突破时用前 20 根高低，突破后用旧边界和突破柱的新极值。可在“走势推演”切换推演根数并固定起点复盘。</p>
    <p>右侧推演带按独立横轴显示相似历史的分布，深浅区域为 P25–75、P10–90，紫色虚线为中位。青色实线为本币量价与时段校准后的 P10–90。短周期还会结合十币四小时、六币十五分钟完整收盘，缺档时逐级减少输入。双击更早的柱可回到该收盘重新计算。区间和首越均不保证涨跌方向。</p>
    <h3>动能与波动</h3><p>MACD 的 DIF 为 EMA12 − EMA26，DEA 为 DIF 的 EMA9，柱为 2 × (DIF − DEA)。从首根递推，盘面满 34 根显示。RSI 用 14 期 Wilder 平滑涨跌幅度，平盘无变化时为 50。KDJ 用最近 9 根含本根的高低区间求 RSV，平区间取 50。K、D 初值 50，依次按 1/3 平滑，J = 3K − 2D。</p>
    <p>ATR 为 14 期 Wilder 平滑真实波幅，ATR% 为 ATR 除以本根收盘价。DMI 用 14 期平滑方向运动与真实波幅求 ±DI，ADX 从第 28 根显示。趋势判定需要 50 根。ADX 低于 20 记震荡，否则按收盘、EMA20、EMA50 与 ±DI 的方向是否一致区分趋势和分歧。</p>
    <h3>结构与信号</h3><p>笔和线段连接已确认的极值，中枢浅色虚框表示形成前的结构范围。确认点和预判点均落在首次可见或修订时的收盘价。空心点为当时有效的预判，后续可能撤销。信号动态保留版本记录，待确认只列所选收盘仍有效的版本。结构价不代表成交价。</p>
    <h3>提前提示与逐根核验</h3><p>圆环为原始预判，三角为精选，菱形为快验，实心圆为严格确认。精选与快验同柱时合并为快验，逐根核验中分列。首报增强只在原始首报当根筛选，距极值至少 1.5 ATR。</p>
    <p>精选要求反向标准 K 线跨距至少 4，越过三根邻域且保持区间极值。上级线段会截断延续回试时排除类二。精选条件下收盘距极值达到 2.5 ATR，或反向分型初现、当前区间分离且距极值达到 1.25 ATR，触发快验。各阶段每编号只报一次。快速提示仍可能撤销，不改变正式确认或策略。</p>
    <h3>五分钟方向观察 · 实验</h3><p>方框代表快验条件仍满足、原极值之后的标准柱余量至少 0.25 ATR，且本币方向分数为正。可能在快验之后出现，条件不满足就不发。按周更新，未满 10 个周组不发。分数不表示成功概率。点击右侧“六根顺向”核对满 48 根的提示和未通过样本，结果不含交易成本。</p>
    <p>“快验 · 首报条件”按首次触发区分反向延伸和分型初现。本柱提示各标“延伸”或“分型”。“正式点 · 固定 52 周”在正式确认当根比较方向。实心“同”为原分数同向，前后两个 26 周都同向时优先显示实心“双”。</p>
    <p>“行情与点型”按发报前 6 小时核对上行、下行与震荡。展开快验明细可看发报前两段各 26 周的历史。“等待对照”试算反向延伸后等分型或按点型分档等候，主图与策略仍使用各自原有的时钟。</p>
    <p>一分钟图的“五分钟快验 · 逐分试算”在分钟实际收盘显示 R1，列出近 7 天的原快验和分钟记录。只作试算，不改一分钟和五分钟原信号。</p>
    </div>`)
}

export function settings(options,apply){
  const draft={...options}
  const check=(k,name)=>`<label><input type="checkbox" name="${k}" ${draft[k]?'checked':''}>${name}</label>`
  const group=(name,checks)=>`<fieldset><legend>${name}</legend>${checks.map(([k,v])=>check(k,v)).join('')}</fieldset>`
  const select=(key,title,optional)=>`<label>${title}<select name="${key}">${optional?'<option value="">关闭</option>':''}
    ${Object.entries(oscillators).map(([v,n])=>`<option value="${v}" ${draft[key]===v?'selected':''}>${n}</option>`).join('')}</select></label>`
  dialog('指标设置',`<form id="indicatorForm">
    ${group('均线',[['ema20','EMA 20'],['ema50','EMA 50'],['ema200','EMA 200']])}
    ${group('量价',[['boll','布林带'],['channel','前 20 根通道'],['volumeMean','前 20 根均量']])}
    ${group('走势推演',[['gates','上下关口'],['fan','历史分布推演带'],['median','历史中位线']])}
    ${group('区间校准',[['pulse','1 至 30 分钟'],['pulseHour','1 小时实验对照']])}
    ${group('缠论结构',[['pens','笔'],['segments','线段'],['zones','中枢']])}
    ${group('买卖点',[['preview','原始预判'],['selected','精选预判'],['quick','快验'],['priceWatch','方向观察 · 5 分钟'],['points','严格确认']])}
    <div class="inputs">${select('osc','第一副图',false)}${select('compare','对照副图',true)}</div>
    <p>对照副图可同时显示另一项指标。设置只影响显示，不改变策略或信号计算。</p>
    <label class="remember"><input type="checkbox" id="remember">设为启动默认，仅保存在本机</label>
    <div id="displayError" class="amber" role="status"></div>
    <div class="dialogactions"><button type="button" id="formula" class="link">计算说明</button>
    <button type="button" id="restoreLayers" class="btn">恢复默认</button><button class="btn primary">应用</button></div></form>`)
  $('formula').onclick=showFormulas
  const form=$('indicatorForm')
  for(const k of ['ema20','ema50','ema200'])if(!draft.ema)form.elements[k].checked=false
  for(const k of ['pens','segments','zones'])if(!draft.chan)form.elements[k].checked=false
  $('restoreLayers').onclick=()=>{
    const keep=$('remember').checked
    settings(defaults,apply)
    $('remember').checked=keep
    $('displayError').textContent='已载入默认显示选项，点应用生效'
  }
  form.onsubmit=async e=>{
    e.preventDefault()
    for(const input of form.querySelectorAll('input[name],select'))draft[input.name]=input.type==='checkbox'?input.checked:input.value
    draft.ema=draft.ema20 || draft.ema50 || draft.ema200
    draft.chan=draft.pens || draft.segments || draft.zones
    if(draft.compare===draft.osc)draft.compare=''
    if($('remember').checked){
      form.querySelector('.primary').disabled=true
      try{
        await api('board-display',draft)
        toast('已保存本机盘面设置')
      }catch(err){
        form.querySelector('#displayError').textContent=err.message
        form.querySelector('.primary').disabled=false
        return
      }
      if(!form.isConnected || !$('popup').open)return
    }
    $('popup').close()
    apply(draft)
  }
}

export function saveBars(view,until){
  const headers=['指标版本','合约','周期(分钟)','开盘(北京)','收盘(北京)','收盘UTC毫秒','连续根数','开','高','低','收','成交量(币)',
    'EMA20','EMA50','EMA200','BOLL上','BOLL中','BOLL下','带宽(%)','前20高','前20低','前20均量','量比20',
    'DIF','DEA','MACD柱','RSI14','ADX14','正DI','负DI','ATR14','ATR(%)','K','D','J','趋势','通道状态',
    '中枢首次确认(北京)','中枢下沿','中枢上沿','中枢阶段','正式确认','当时有效预判变更','撤销或筛除','收盘待确认','指标变化',
    '交易所','连续行情起点(北京)','当柱信号版本及结构价','缠论提示版本','原始首报','首报增强','精选预判','快验','当柱提示证据',
    '方向版本','方向观察','快验及方向观察依据','正式同向','正式当根方向依据','双段版本','双段同向','正式双段依据','快验首报条件',
    '行情分组版本','发报前6小时行情','同版分型早于快验','历史对照版本','快验发报前两段26周',
    '上次确认笔收盘(北京)','距上次确认笔(根)','等待对照版本','分档等待试算','等到分型试算','分钟等待版本','分钟反转试算','收盘越界版本','收盘越界试算']
  const minuteAt=(b,plan)=>b.waitSignals.filter(r=>r.plan===plan&&r.at>b.openTime&&r.at<=b.closed).map(r=>
    `${r.name} v${r.version} [${r.id}] 跟随${r.follow} ${r.action} 发报 ${local(r.at)} 收盘 ${r.close} 主钟 ${local(r.mainAt)} 极值柱 ${local(r.extreme)} 结构价 ${r.price} 原快验 ${local(r.earlyAt)} v${r.earlyVersion} 等待${(r.at-r.earlyAt)/60000}分钟${r.standardHigh!=null?' 标准高 '+r.standardHigh+' 标准低 '+r.standardLow:''}${r.ready?'':' 未预热未计分'}`).join(' | ')
  const waitAt=(b,plan)=>b.waitSignals.filter(r=>r.plan===plan&&r.at===b.closed).map(r=>
    `${r.name} v${r.version} [${r.id}] 跟随${r.follow} ${r.action} 极值柱 ${local(r.extreme)} 结构价 ${r.price} 原快验 ${local(r.earlyAt)} v${r.earlyVersion} ${r.earlyExtension?'延伸':'分型'} 等待${(r.at-r.earlyAt)/view.width}根${plan==='tier'?' 同版上限'+r.limit+'根':''}${r.ready?'':' 未预热未计分'}`).join(' | ')
  const previous=p=>p?['branch','point','regime'].map((k,i)=>{
    const x=p[k]
    return `${['同分支','同点型','同行情'][i]} 顺向${x.favorable}/${x.total} 确认${x.confirmed}/${x.total} 有报${x.weeks}周`
  }).join('，'):'未满期'
  const list=events=>events.map(r=>`${r.name} ${phaseLabel(r)} v${r.version} @${local(r.at)} [${r.id}]`).join(' | ')
  const notices=(b,flag)=>b.notices.filter(r=>r[flag]).map(r=>
    `${r.name} v${r.version} @${local(r.at)} 收盘 ${r.close} 结构价 ${r.price} 原版可见 ${local(r.seen)} [${r.id}] 跟随${r.follow}`).join(' | ')
  const rows=view.rows.slice(0,until+1).map(b=>[view.indicatorVersion,view.quote.id,view.tf,local(b.openTime),local(b.closed),b.closed,b.count,
    b.open,b.high,b.low,b.close,b.volume,...[20,50,200].map(n=>b.count>=n?b['ema'+n]:null),b.upper,b.mid,b.lower,b.bandwidth,
    b.high20,b.low20,b.meanVolume20,b.ratio,...(b.count>=34?[b.dif,b.dea,b.hist]:[null,null,null]),
    b.rsi,b.adx,b.plus,b.minus,b.atr,b.atrPercent,b.k,b.d,b.j,b.trend,channelState(b),
    b.center?local(b.center.formed):null,b.center?.low,b.center?.high,b.center?.phase,
    list(b.current.filter(r=>r.phase==='确认')),list(b.current.filter(r=>r.preview)),
    list(b.current.filter(r=>r.phase==='撤销'||r.phase==='确认前筛除')),list(b.pending),b.changes.map(r=>r.group+' · '+r.name).join(' | '),
    'OKX',local(b.closed-b.count*view.width),
    b.current.map(r=>`${r.name} ${phaseLabel(r)} v${r.version} 极值柱开盘 ${local(r.extreme)} 结构价 ${r.price}`).join(' | '),
    view.chanLog.version,...['first','enhanced','selected','quick'].map(key=>notices(b,key)),
    b.notices.map(r=>`${r.name} v${r.version} 极值柱开盘 ${local(r.extreme)} 跨距 ${r.span} 反向分型 ${r.opposite?'是':'否'} 距离 ${r.move??'未预热'} ATR 跨段 ${r.crosses?'是':'否'}`).join(' | '),
    view.priceLog?.version??'',notices({notices:b.priceSignals},'watch'),
    b.priceSignals.filter(r=>r.quick||r.watch).map(r=>`${r.name} v${r.version} [${r.id}] 跟随${r.follow} 原快验 ${local(r.origin)} v${r.originVersion} ${r.extension?'延伸':'分型'} 余量 ${r.clearance} ATR 有符号分数 ${r.score??'预热中'} 训练截至 ${local(r.trained)} 样本 ${r.samples}`).join(' | '),
    notices({notices:b.priceSignals},'aligned'),
    b.priceSignals.filter(r=>r.formal).map(r=>`${r.name} v${r.version} [${r.id}] 跟随${r.follow} 确认 ${local(r.at)} 有符号分数 ${r.score??'预热中'} 训练截至 ${local(r.trained)} 样本 ${r.samples??0}`).join(' | '),
    view.priceLog?.splitVersion??'',
    notices({notices:b.priceSignals.filter(r=>r.split?.both)},'formal'),
    b.priceSignals.filter(r=>r.formal).map(r=>`${r.name} v${r.version} [${r.id}] 跟随${r.follow} 确认 ${local(r.at)} `+
      (r.split?`全年 ${r.split.annual} 前26周 ${r.split.earlier} 后26周 ${r.split.later} 标签自 ${local(r.trained+view.width-52*7*86400000)} 至 ${local(r.trained)} 每段52416根`:'未满52个完整标签周')).join(' | '),
    b.priceSignals.filter(r=>r.quick).map(r=>`${r.name} v${r.version} [${r.id}] 跟随${r.follow} ${r.extension?'反向延伸':'分型初现'}`).join(' | '),
    view.priceContext?.version??'',
    b.priceSignals.map(r=>{
      const p=view.backgrounds?.get(r.key)
      if(p?.at!==b.closed)return ''
      return `${r.name} v${r.version} [${r.id}] 跟随${r.follow} ${r.formal?'正式':r.quick?'快验':r.watch?'观察':'精选'} ${p.regime}`+
        (p.through===b.openTime && p.z!=null?` z ${p.z} 截至 ${local(p.through)}`:'')
    }).filter(Boolean).join(' | '),
    b.priceSignals.filter(r=>r.quick && r.extension===false).map(r=>{
      const p=view.backgrounds?.get(r.key)
      return p?.at===b.closed && p.priorTurn>=r.seen && p.priorTurn<b.closed?
        `${r.name} v${r.version} [${r.id}] 跟随${r.follow} 同版形态 ${local(p.priorTurn)} 早 ${(b.closed-p.priorTurn)/view.width} 根`:''
    }).filter(Boolean).join(' | '),
    view.priceContext?.priorVersion??'',
    b.priceSignals.filter(r=>r.quick).map(r=>{
      const p=view.pricePrior?.get(r.key)
      return p?.at===b.closed && p.weekStart<=b.closed?
        `${r.name} v${r.version} [${r.id}] 跟随${r.follow} 截至${local(p.weekStart)}前 近26周 ${previous(p.later)} 前26周 ${previous(p.earlier)}`:''
    }).filter(Boolean).join(' | '),b.lastPen?local(b.lastPen):null,b.penBars,
    view.priceTiming?.version??'',waitAt(b,'tier'),waitAt(b,'turn'),view.priceMinute?.version??'',minuteAt(b,'minute'),
    view.priceEdge?.version??'',minuteAt(b,'edge')])
  const field=v=>typeof v==='string'?'"'+v.replaceAll('"','""')+'"':v??''
  const csv=[headers,...rows].map(row=>row.map(field).join(',')).join('\r\n')
  download(`${view.quote.id}-${view.tf}m-${view.rows[until].closed}-指标.csv`,new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'}))
}
