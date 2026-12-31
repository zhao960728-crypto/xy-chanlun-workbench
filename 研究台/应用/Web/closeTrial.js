import { $, coin, dialog, download, esc, icon, local, num, px, rate, signed, time, tone } from './common.js'
import { requestCloseFlow, decisionSummary, directionTitle, directionDetails, directionNotes, flowFields, flowColumns } from './closeFlow.js'

const M=60000,day=1440*M,due=240*M
const extra=r=>!r.quick && !r.formal
const plans={trial:'逐分试报',last:'仅余一分钟',flow:'量价同向'}
const identity=(r,t)=>[r.id,r.follow,r.extreme,r.price,t].join('|')
const label=r=>r.formal?'正式确认':extra(r)?'临收补报':r.extension?'反向延伸':'分型初现'
const ratio=(x,n)=>n?rate(x/n,2):'—'
const tally=(items,test)=>items.reduce((n,x)=>n+Number(test(x)),0)
const names={extra:'仅临收补报',quick:'原快验',trial:'含补报首报',formal:'正式点'}
const scopes={...names,decisions:'判定依据'}

// 预判、正式和各自结果沿独立时间流推进。光标右方的确认或行情中断不能改变当前状态。
export function closeStudy(view,b,{range=90,kind=0,side=0,plan='trial'}={}){
  const book=view.closeTrial,through=b.closed,from=through-Number(range)*day
  const flow=plan==='flow'
  if(flow && view.closeFlow?.at!==through)throw Error('当前时刻还没有量价试算')
  const available=book.notices.filter(r=>r.at>from && r.at<=through && (r.quick||r.formal||r[flow?'trial':plan]) &&
    (!Number(kind) || (r.follow?4:r.kind)===Number(kind)) && (!Number(side) || r.side===Number(side)))
  const visible=available.filter(r=>r.ready)
  const observed=list=>new Map(list.filter(x=>x.at<=through).map(x=>[x.key,x]))
  const outcomes=observed(book.outcomes),paths=observed(book.paths)
  const gap=(lo,hi)=>(view.gaps??[]).some(g=>g.start<hi && g.end>lo)
  const formal=new Set(visible.filter(r=>r.formal).map(r=>identity(r,r.at)))
  const common=new Set()
  const left=Math.max(from,(book.first??from)-5*M)
  const rows=visible.map(r=>{
    const stop=r.at+due,cut=Math.min(stop,through)
    const o=outcomes.get(r.key),p=paths.get(r.key)
    const known=!r.formal && o && o.at>r.at && o.at<=stop?o:null
    const path=p && p.at===r.at+30*M && !gap(r.at,p.at)?p:null
    const interrupted=gap(r.at,cut) || known?.reason==='行情断点'
    const hit=known?.status==='原极值确认' && !gap(r.at,known.at) && formal.has(identity(r,known.at))
    const lead=hit?(known.at-r.at)/M:null
    const mature=through>=stop && !interrupted && !!path
    const status=r.formal?'正式确认':hit?'原极值确认':known?.status==='原极值确认'?'未匹配本段正式点':
      known?.status??(interrupted?'行情断点':through>=stop?'240 分钟内未确认':'待确认')
    if(r.formal && r.at-due>left && stop<=through && !gap(r.at-due,stop))common.add(identity(r,r.at))
    return {r,known,path,hit,lead,status,mature,interrupted}
  }).sort((a,b)=>b.r.at-a.r.at || b.r.key-a.r.key)
  function group(items){
    const mature=items.filter(x=>x.mature)
    const linked=new Map()
    // 同一正式点至多记一次，若有多条可匹配提示则取最早那条。
    for(const x of items)if(x.hit)linked.set(identity(x.r,x.known.at),x)
    const links=[...linked.values()],total=formal.size
    return {items,linked,n:mature.length,good:tally(mature,x=>x.path.move>0),right:tally(mature,x=>x.hit),
      covered:linked.size,total,ahead:total?links.reduce((v,x)=>v+x.lead,0)/total:null,
      one:tally(links,x=>x.lead===1),two:tally(links,x=>x.lead>=2),five:tally(links,x=>x.lead>=5),ten:tally(links,x=>x.lead>=10),
      joint:tally(links,x=>x.lead>=10 && x.mature && x.path.move>0 && common.has(identity(x.r,x.known.at)))}
  }
  const quick=group(rows.filter(x=>x.r.quick && !x.r.formal))
  const trial=group(rows.filter(x=>x.r[plan] && !x.r.formal))
  const decisions=rows.filter(x=>extra(x.r))
  const supplements=group(decisions.filter(x=>x.r[plan]))
  const official=rows.filter(x=>x.r.formal).map(x=>{
    const key=identity(x.r,x.r.at)
    return {...x,q:quick.linked.get(key),test:trial.linked.get(key)}
  })
  return {through,from,plan,quick,trial,extra:supplements,formal:{items:official},total:formal.size,common:common.size,
    ...(flow?{meta:view.closeFlow,decisions:{items:decisions}}:{}),
    gained:tally(official,x=>!!x.test && !x.q),lost:tally(official,x=>!!x.q && !x.test),cold:available.length-visible.length}
}

export function closeButton(view,b){
  if(!view.closeTrial || ![1,5].includes(view.tf))return ''
  const last=view.closeTrial.notices.findLast(r=>extra(r) && r.trial && r.ready && r.at<=b.closed && r.at>b.closed-90*day)
  const note=last?`${esc(last.name)} · ${last.at===b.closed?'本分发报':time(last.at)}`:'近 90 天暂无补报'
  return `<button id="closeTrial" title="按实际分钟核对临收试验和原快验"><b>临收补报 <small>试验</small></b><span>${note} ${icon('right')}</span></button>`
}

export function closeCsv(view,study,scope='extra'){
  const head=['合约','截止北京','窗口起点北京（不含）','试验方案','列表','类型','点位','编号','跟随层','版本','发报北京','发报UTC毫秒',
    '主钟北京','主钟UTC毫秒','来源可见UTC毫秒','极值柱UTC毫秒','极值价','当时收盘','原快验','试验首报','正式点',
    '本柱已收分','本柱剩余分','标准尾柱高','标准尾柱低','已收分钟高','已收分钟低','ATR14','距极值ATR','边界余量ATR','同长度量比',
    '已见状态','处置UTC毫秒','处置说明','有效提前分','可见次开','第30分收','有向bp','取价完成UTC毫秒',
    '满期计分','观察中断','正式点对应原快验提前分','正式点对应试验提前分','试验版本']
  if(study.meta)head.push(...flowColumns)
  const data=study[scope].items.map(({r,known,path,lead,status,mature,interrupted,q,test})=>{
    const m=r.measures
    return [view.quote.id,local(study.through),local(study.from),plans[study.plan],scopes[scope],r.decision&&!r.flow?'临收未入选':label(r),r.name,r.id,r.follow,r.version,
      local(r.at),r.at,local(r.mainAt),r.mainAt,r.seen,r.extreme,r.price,r.close,+r.quick,+r[study.plan],+r.formal,
      m?.used,m?5-m.used:null,m?.standardHigh,m?.standardLow,m?.high,m?.low,m?.atr,m?.distance,m?.margin,m?.volumeRatio,
      status,known?.at,known?.reason,lead,path?.entry,path?.finish,path?path.move*10000:null,path?.at,
      r.formal?null:+(mature && (!r.decision || r.flow)),+interrupted,q?.lead,test?.lead,view.closeTrial.version,...(study.meta?flowFields(study.meta,r):[])]
  })
  const cell=x=>'"'+String(x??'').replaceAll('"','""')+'"'
  return '\uFEFF'+[head,...data].map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n'
}

const go=(at,five=false,title=local(at))=>`<button class="link" data-event="${at}" ${five?'data-five-clock':'data-minute-clock'}="1"
    title="按${five?'五':'一'}分钟回放到 ${local(at)}">${title} ${icon('right')}</button>`
const linked=x=>x?go(x.r.at,!extra(x.r),'早 '+x.lead+' 分'):'未覆盖'
function entry({r,known,path,lead,status,mature,interrupted,q,test},plan){
  const m=r.measures
  const price=path?`<b class="${tone(path.move)}">${path.move>0?'顺向':'未顺向'} ${signed(10000*path.move,2)} bp</b>`:'—'
  const caseTitle=extra(r)?'临收量价与取价':'核对版本与取价'
  const record=r.formal?`<span>原快验 ${linked(q)}</span><span>含补报 ${linked(test)}</span>`:
    `<span>${esc(status)}${lead==null?'':' · 早 '+lead+' 分'} ${known?go(known.at,false,time(known.at)):''}</span>
    <span>${price} ${interrupted?'观察中断':!mature?'未满期':''}</span>`
  return `<article class="price-case" data-close-at="${r.at}" data-close-key="${r.key}">
    <div class="row"><span><b class="${tone(r.side)}">${esc(r.name)}${r.follow?' · 跟随'+r.follow:''}</b>　${r.decision&&!r.flow?'临收未入选':label(r)} v${r.version}${r.quick&&!r[plan]?' · 仅原快验':''}</span>${go(r.at,!extra(r))}</div>
    ${directionTitle(r)}
    <div class="row">${record}</div>
    ${m?`<div class="row"><span>主钟 ${go(r.mainAt,true,time(r.mainAt))} · 距收盘 ${5-m.used} 分</span>
      <span>距极值 ${num(m.distance,2)} ATR · 余量 ${num(m.margin,2)} ATR · 量比 ${num(m.volumeRatio,2)}×</span></div>`:''}
    <details><summary>${caseTitle}</summary>
      ${directionDetails(r)}
      <div>极值柱开盘 ${local(r.extreme)} · 结构价 ${px(r.price)} · 发报收盘 ${px(r.close)}</div>
      ${m?`<div>标准尾柱 ${px(m.standardLow)} 至 ${px(m.standardHigh)} · ATR14 为 ${num(m.atr,4)}</div>
      <div>前 ${m.used} 分钟 ${px(m.low)} 至 ${px(m.high)} · 收于${r.side>0?'上':'下'}半区</div>
      <div>当刻门槛 · 距极值 ${num(.75*Math.sqrt(5-m.used),3)} ATR · 边界余量 ${num(.5*Math.sqrt(5-m.used),3)} ATR</div>`:''}
      ${known?`<div>结构处置 ${local(known.at)}　${esc(known.reason)}</div>`:''}
      ${path?`<div>次开 ${px(path.entry)} → 第 30 分收 ${px(path.finish)}　${go(path.at,false,time(path.at))}</div>`:''}
      <div>${esc(r.id)}</div>
    </details></article>`
}

function comparison(data){
  const {total,quick,trial}=data
  const count=(n,m)=>`<b>${ratio(n,m)}</b><small>${n} / ${m}</small>`
  const delay=x=>x.ahead==null?'—':num(x.ahead,2)
  const cells=[
    ['30 分顺向',x=>count(x.good,x.n)],['原极值确认',x=>count(x.right,x.n)],
    ['提前覆盖',x=>count(x.covered,total)],['至少 2 分',x=>count(x.two,total)],
    ['至少 5 分',x=>count(x.five,total)],['至少 10 分',x=>count(x.ten,total)],
    ['平均早 / 分',x=>`<b>${delay(x)}</b><small>全部正式点</small>`]
  ]
  const row=(name,f,k)=>`<div class="ct-line" data-close-row="${k}"><b>${name}</b>${cells.map(([title,fn])=>`<span><small>${title}</small>${fn(f)}</span>`).join('')}</div>`
  return `<div class="ct-comparison" aria-label="两种发报方式">
    ${row('原快验',quick,'quick')}${row('含补报',trial,'trial')}</div>`
}

const choose=(id,title,options,value)=>`<label>${title}<select id="${id}" aria-label="${title}">${options.map(([k,v])=>
  `<option value="${k}" ${String(k)===String(value)?'selected':''}>${v}</option>`).join('')}</select></label>`

export function showCloseTrial(view,bar){
  const b={closed:bar.closed}
  const filters={range:'90',kind:'0',side:'0',scope:'extra',plan:'trial'}
  const title=coin(view.quote.id)+' · 临收补报试验'
  let scored=null,pending=null
  function loadFlow(error=''){
    const area=$('closeStudy')
    area.innerHTML=`<div class="ct-choices">${choose('closePlan','方案',Object.entries(plans),'flow')}</div>
      <p class="ct-empty" role="status">${error?esc(error):'正在按当时已收的分钟计算量价方向。首次计算稍久。'}</p>
      ${error?'<button id="closeRetry" class="link">重新计算</button>':''}`
    const change=$('closePlan')
    change.onchange=()=>{
      pending?.abort()
      filters.plan=change.value
      render()
    }
    if(error){$('closeRetry').onclick=()=>loadFlow();return}
    const controller=pending=new AbortController()
    const popup=$('popup'),stop=()=>controller.abort()
    const active=()=>!controller.signal.aborted && popup.open && area===$('closeStudy') && change===$('closePlan')
    popup.addEventListener('close',stop,{once:true})
    requestCloseFlow(view,b.closed,controller.signal).then(snapshot=>{
      if(!active())return
      scored=snapshot
      render()
      $('closePlan').focus({preventScroll:true})
    }).catch(e=>{
      if(active())loadFlow(e.message||'试算失败，请重试')
    }).finally(()=>popup.removeEventListener('close',stop))
  }
  function render(){
    const flow=filters.plan==='flow'
    if(flow && !scored){loadFlow();return}
    if(!flow && filters.scope==='decisions')filters.scope='extra'
    const study=closeStudy(flow?scored:view,b,filters)
    const {extra:x,quick,trial,gained,lost,common}=study
    const {range,kind,side,scope,plan}=filters
    const rows=study[scope].items
    const body=`<section class="price-study" id="closeStudy">
      <div class="ct-choices">
        ${choose('closePlan','方案',Object.entries(plans),plan)}
        ${choose('closeRange','范围',[[90,'近 90 天'],[30,'近 30 天'],[7,'近 7 天']],range)}
        ${choose('closeKind','点型',[[0,'全部点型'],[1,'一类'],[2,'二类'],[4,'跟随类二'],[3,'三类']],kind)}
        ${choose('closeSide','方向',[[0,'双向'],[1,'只看买'],[-1,'只看卖']],side)}
      </div>
      <div class="row ct-lead"><span>历史补报多数只早 <b>1–4 分钟</b>，原快验和正式确认时间不变。</span><small>截至 ${local(b.closed)} 北京时间</small></div>
      ${flow?decisionSummary(study):''}
      <div class="ct-extra" aria-label="单独补报">
        <div><small>临收补报</small><b>${x.items.length} 条</b><small>${x.n} 条满期</small></div>
        <div><small>补报顺向</small><b>${ratio(x.good,x.n)}</b><small>${x.good} / ${x.n}</small></div>
        <div><small>补报确认</small><b>${ratio(x.right,x.n)}</b><small>${x.right} / ${x.n}</small></div>
        <div><small>净增覆盖</small><b>${signed(gained-lost,0)} 个</b><small>新增 ${gained} · 丢失 ${lost}</small></div>
      </div>
      ${comparison(study)}
      <div class="ct-caption">补报命中 ${x.covered} 个，其中 ${x.one} 个只早 1 分钟。${x.n<30?'补报满期不足 30 条。':''}
        ${study.cold?'另有 '+study.cold+' 条未预热，未计入。':''}</div>
      <details class="price-notes"><summary>提前且顺向、试报条件与统计口径</summary>
        ${flow?directionNotes(study.meta):''}
        <p>至少早 10 分钟且顺向 · 原快验 ${quick.joint} / ${common}，含补报 ${trial.joint} / ${common}。分母只含窗口内前后各留 240 分钟且无断点的正式点。</p>
        <p>五分钟反向分型已经出现，原快验仍未发。逐分方案在下一柱第 1 至 4 分钟每次收盘检查，首次达标就报。仅余一分钟方案只检查第 4 分钟。</p>
        <p>本柱已收部分高低相对标准尾柱同向移动且仍守价。距原极值、距可能造成包含的边界分别至少为 0.75 和 0.5 ATR，两道门槛都乘以剩余分钟数的平方根。买点收在上半区，卖点收在下半区。成交量大于零，最多为此前 20 个五分钟柱同期均量的 1.5 倍。</p>
        <p>含补报方案按同一编号、同跟随层最先发报的记录计算。未提前试报时照用原快验。两行各保留撤销与改价，均只统计已预热记录。选择的时间段不含起点，含截止时间。</p>
        <p>满 240 分钟且无断点才计入顺向率和确认率。顺向从次分钟开盘到第 30 分钟收盘，买涨卖跌，平价未顺。价格结果可先在明细查看，未计费用或滑点。</p>
        <p>240 分钟内同一原极值连续有效并正式确认才算命中。已知命中即可计入覆盖。覆盖与平均提前均按本段全部正式点，未覆盖计 0 分。各提前门槛累计统计。${esc(view.closeTrial.version)}</p>
      </details>
      <div class="row ct-list"><div>${choose('closeScope','明细',Object.entries(flow?scopes:names),scope)}<small>${rows.length} 条</small></div>
        <button class="link" id="closeCSV" ${rows.length?'':'disabled'}>导出可见记录 ${icon('download')}</button></div>
      ${scope==='decisions'?'<div class="ct-caption">未入选的记录按机会时刻取价，供事后对照。它们不计入补报和试验首报统计。</div>':''}
      ${rows.map(x=>entry(x,plan)).join('')||`<p class="ct-empty">${scope==='extra'?'这段时间没有符合筛选的临收补报。可切换到原快验或正式点查看。':'当前没有已预热记录。可扩大范围或切换点型。'}</p>`}
    </section>`
    if($('closeStudy') && $('popup').open)$('popbody').innerHTML=body
    else dialog(title,body)
    for(const name of ['Plan','Range','Kind','Side','Scope']){
      const id='close'+name
      $(id).onchange=()=>{
        filters[name.toLowerCase()]=$(id).value
        const y=$('popbody').scrollTop
        render()
        $('popbody').scrollTop=name==='Scope'?y:0
        $(id).focus({preventScroll:true})
      }
    }
    $('closeCSV').onclick=()=>download(coin(view.quote.id)+'-临收试验-'+plans[plan]+'-'+scopes[scope]+'-'+b.closed+'.csv',
      new Blob([closeCsv(view,study,scope)],{type:'text/csv;charset=utf-8'}))
  }
  render()
}
