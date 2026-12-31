import { $, coin, local, time, esc, dialog, icon, tone, px, num, rate, signed } from './common.js'
import { flowEvidence, showFlow } from './flowReview.js'

const DAY=86400000
const stages=[['selected','精选预判'],['quick','快验'],['watch','方向观察'],['formal','严格确认'],['aligned','正式同向']]
const branchStages=[['quickAll','全部快验'],['quickExt','反向延伸'],['quickTurn','分型初现']]
const waitStages=[['waitBase','原快验',''],['waitTier','分档等待','tier'],['waitTurn','等到分型','turn']]
const waitMinute=['waitMinute','分钟反转','minute']
const waitEdge=['waitEdge','收盘越界','edge']
const waitItems=view=>[...waitStages,...(view.priceMinute?[waitMinute]:[]),...(view.priceEdge?[waitEdge]:[])]
const minuteGo=(t,caption=local(t),edge=false)=>`<button class="link" data-event="${t}" data-minute-clock="1" data-pulse-target="${edge?'edge':'clock'}" title="在一分钟图按真实收盘回放">${caption} ${icon('right')}</button>`
const markets=[['phaseAll','全部行情'],['phaseUp','上行'],['phaseDown','下行'],['phaseFlat','震荡'],['phaseCold','未预热']]
const splitStages=[['base52','同期正式',()=>true],['same52','正式同向',r=>r.aligned],['annual52','全年同向',r=>r.split.annual>0],['both52','双段同向',r=>r.split.both]]
const go=(t,caption=local(t))=>`<button class="link" data-event="${t}">${caption} ${icon('right')}</button>`
const ratio=(a,b)=>b?rate(a/b,1):'—'
const pointType=r=>r.follow?4:r.kind
const median=a=>{
  if(!a.length)return '—'
  a.sort((x,y)=>x-y)
  const i=Math.floor(a.length/2)
  return (a[i]+a[a.length-i-1])/2
}
const formKey=(r,at)=>[r.id,r.follow,r.extreme,r.price,at].join('|')
const leadMinutes=[5,10,15,20,30]
// 每个正式点只算一次，按当时已经看见的同极值提示计算。分档累计，不能相加。
function countLeads(leads,width){
  const result=leadMinutes.map(()=>0)
  for(const lead of leads){
    for(let i=0;i<leadMinutes.length && lead*width>=leadMinutes[i]*60000;i++)result[i]++
  }
  return result
}

function regimeAt(view,r){
  const x=view.backgrounds?.get(r.key)
  return x?.at===r.at && x.through===r.at-view.width && Number.isFinite(x.z)?x.regime:'未预热'
}

// 只作复盘。分母先固定，不能按预判是否命中、价格是否顺向改变正式点集合。
export function jointLeads(view,b,from,strict,list){
  const margin=48*view.width,left=Math.max(from,view.priceLog.first-view.width)
  const common=new Set()
  for(const {r,mature} of strict){
    if(!r.ready || !r.formal || !mature || r.at-margin<=left || r.at+margin>b.closed)continue
    if((view.gaps??[]).some(g=>g.start<r.at+margin && g.end>r.at-margin))continue
    common.add(formKey(r,r.at))
  }
  const linked=new Map()
  for(const s of list){
    if(!s.r.ready || !s.hit || !s.mature || s.r.at<=from || s.known.at<=s.r.at || s.known.at-s.r.at>margin)continue
    const key=formKey(s.r,s.known.at)
    if(common.has(key) && (!linked.has(key) || s.r.at<linked.get(key).r.at))linked.set(key,s)
  }
  const hits=[...linked.values()],minutes=s=>(s.known.at-s.r.at)/60000
  return {total:common.size,covered:countLeads(hits.map(minutes),60000),
    forward:countLeads(hits.filter(s=>s.path.move>0).map(minutes),60000)}
}

// 只合并看到的结果。第六根后可见价格，整体统计等待满 48 根，缺口单列。
export function priceState(view,r,closed){
  if(r.at>closed)return null
  const due=r.at+48*view.width
  const outcome=(r.plan?view.waitOutcomes:view.outcomes).get(r.key),step=(r.plan?view.waitPaths:view.paths).get(r.key)
  const known=outcome?.at<=closed?outcome:null
  const path=step?.at<=closed?step:null
  const check=view.latePaths?.get(r.key)
  const late=check?.at===r.at+32*60000&&check.at<=closed?check:null
  const gap=(view.gaps??[]).some(g=>g.start<Math.min(closed,due) && g.end>r.at) || known?.reason==='行情断点'
  const hit=known?.status==='原极值确认'
  const mature=closed>=due && !gap && !!path
  const status=gap?'行情中断':r.formal?'正式确认':hit?'原极值确认':known?.status??(closed>=due?'超出48根':'待确认')
  return {r,known,path,late,hit,status,gap,mature,lead:hit?(known.at-r.at)/view.width:null}
}

export function priceWindow(view,b,range='90',side='0',kind='0',layer=null,showWait=false){
  const from=range==='chart'?view.rows[0].openTime:b.closed-Number(range)*DAY
  const items=view.priceLog.notices.filter(r=>r.at>from && r.at<=b.closed &&
    (!Number(side) || r.side===Number(side)) && (!Number(kind) || pointType(r)===Number(kind)))
  const available=items.filter(r=>r.ready).map(r=>priceState(view,r,b.closed))
  const formal=new Set(available.filter(s=>s.r.formal).map(s=>formKey(s.r,s.r.at)))
  function summarize(flag,name,list){
    const mature=list.filter(s=>s.mature)
    const favorable=mature.filter(s=>s.path.move>0).length
    const hits=mature.filter(s=>s.hit)
    const lead=median(hits.map(s=>s.lead))
    const mean=mature.length?mature.reduce((sum,s)=>sum+s.path.move*1e4,0)/mature.length:null
    const cover=new Map(list.filter(s=>s.hit && formal.has(formKey(s.r,s.known.at))).map(s=>[formKey(s.r,s.known.at),s.lead]))
    const ahead=formal.size?[...cover.values()].reduce((total,n)=>total+n,0)/formal.size:null
    const delay=flag==='aligned'||flag==='formal'?median(list.map(({r})=>(r.at-r.extreme)/view.width-1)):null
    return {flag,name,list,mature,hits,lead,mean,favorable,ahead,delay,cover:flag==='aligned'?list.length:cover.size,strict:formal.size,
      leadCounts:countLeads(cover.values(),view.width)}
  }
  const rows=stages.map(([flag,name])=>summarize(flag,name,available.filter(s=>s.r[flag])))
  // 只拆分快验首次发报。之后的观察可能换分支或换版，不能回写到第一次上。
  const quick=rows[1]
  const branches=branchStages.map(([flag,name])=>flag==='quickAll'?{...quick,flag,name}:
    summarize(flag,name,quick.list.filter(s=>s.r.extension===(flag==='quickExt'))))
  // 两个半年模型需各自有完整 26 周。严禁把预热不足的正式点放进分母。
  const eligible=rows[3].list.filter(s=>s.r.split!=null)
  const split=splitStages.map(([flag,name,test])=>{
    const list=eligible.filter(s=>test(s.r))
    const mature=list.filter(s=>s.mature)
    const favorable=mature.filter(s=>s.path.move>0).length
    const mean=mature.length?mature.reduce((sum,s)=>sum+s.path.move*1e4,0)/mature.length:null
    const delay=median(list.map(({r})=>(r.at-r.extreme)/view.width-1))
    return {flag,name,list,mature,favorable,mean,delay,cover:list.length,strict:eligible.length}
  })
  // 行情取发报柱之前。每组价格、命中、提前按早报行情；正式点覆盖按正式点当时行情。
  const regimes=[]
  if(layer && view.backgrounds){
    const source=branches.find(p=>p.flag===layer)
    const regime=r=>regimeAt(view,r)
    const matched=new Map(source.list.filter(s=>s.hit && formal.has(formKey(s.r,s.known.at)))
      .map(s=>[formKey(s.r,s.known.at),s]))
    for(const [flag,name] of markets){
      const inRegime=s=>flag==='phaseAll'||regime(s.r)===name
      const list=source.list.filter(inRegime)
      const strict=rows[3].list.filter(inRegime)
      const links=strict.map(({r})=>matched.get(formKey(r,r.at))).filter(Boolean)
      const stats=summarize(flag,name,list)
      regimes.push({...stats,strict:strict.length,cover:links.length,
        leadCounts:countLeads(links.map(s=>s.lead),view.width),
        fromOther:links.filter(s=>!inRegime(s)).length,contribution:stats.cover,
        ahead:strict.length?links.reduce((total,s)=>total+s.lead,0)/strict.length:null})
    }
  }
  const waits=[]
  if(showWait && view.priceTiming){
    const seq=[...view.priceTiming.notices,...(view.priceMinute?.notices??[]),...(view.priceEdge?.notices??[])].filter(r=>r.at>from && r.at<=b.closed && r.ready &&
      (!Number(side)||r.side===Number(side)) && (!Number(kind)||pointType(r)===Number(kind)))
    const links=list=>new Set(list.filter(s=>s.hit && formal.has(formKey(s.r,s.known.at))).map(s=>formKey(s.r,s.known.at)))
    const first=links(quick.list)
    const origins=new Map(view.priceLog.notices.filter(r=>r.quick && r.at<=b.closed)
      .map(r=>[[r.id,r.follow,r.version,r.at].join('|'),r]))
    for(const [flag,name,plan] of waitItems(view)){
      const list=plan?seq.filter(r=>r.plan===plan).map(r=>priceState(view,r,b.closed)):quick.list
      if(plan)for(const s of list){
        const r=s.r
        const q=origins.get([r.id,r.follow,r.earlyVersion,r.earlyAt].join('|'))
        if(q){
          s.early=priceState(view,q,b.closed)
          if(q.ready && q.at>from && r.at>q.at && r.version===q.version && r.price===q.price &&
            r.extreme===q.extreme && s.early.mature && s.mature){
            s.change=Number(s.path.move>0)-Number(s.early.path.move>0)
          }
        }
      }
      const stats=summarize(flag,name,list)
      const linked=links(list)
      const fill=rows[3].mature.filter(s=>!linked.has(formKey(s.r,s.r.at)))
      const total=stats.mature.length+fill.length
      const forward=stats.favorable+fill.filter(s=>s.path.move>0).length
      const paired=stats.mature.filter(s=>s.change!=null)
      const checked=stats.mature.filter(s=>s.late)
      const fixed=checked.filter(s=>(s.late.same-s.late.entry)*s.r.side>0).length
      const rolling=checked.filter(s=>(s.late.finish-s.late.entry)*s.r.side>0).length
      const leadMinutes=median(stats.hits.map(s=>(s.known.at-s.r.at)/60000))
      waits.push({...stats,fill:fill.length,total,forward,paired:paired.length,leadMinutes,
        lateN:checked.length,lateSame:fixed,lateFull:rolling,
        improve:paired.filter(s=>s.change>0).length,worse:paired.filter(s=>s.change<0).length,
        lost:[...first].filter(k=>!linked.has(k)).length,
        gain:[...linked].filter(k=>!first.has(k)).length})
    }
  }
  return {from,rows,branches,split,regimes,waits,warm:items.filter(r=>!r.ready && r.quick).length}
}

export function focusPrice(signals){
  for(const flag of ['watch','both52','aligned','formal']){
    if(signals.some(r=>flag==='both52'?r.split?.both:r[flag]))return flag
  }
  const q=signals.filter(r=>r.quick && r.ready)
  if(!q.length)return 'watch'
  return q.every(r=>r.extension)?'quickExt':q.every(r=>r.extension===false)?'quickTurn':'quickAll'
}

export function priceButton(view,b){
  if(!view.priceLog)return ''
  const {rows,split,branches,warm}=priceWindow(view,b)
  const g=rows[2],q=rows[1]
  const focus=focusPrice(b.priceSignals)
  const branch=branches.find(r=>r.flag===focus)
  const here=b.priceSignals.filter(r=>r.watch)
  const both=b.priceSignals.filter(r=>r.split?.both)
  const same=b.priceSignals.filter(r=>r.aligned)
  const hint=here.length?`本柱观察 · ${here.map(x=>esc(x.name)).join(' / ')}`:
    both.length?`双段同向 · ${both.map(x=>esc(x.name)).join(' / ')}`:same.length?`正式同向 · ${same.map(x=>esc(x.name)).join(' / ')}`:
    branch?`快验 · ${branch.flag==='quickAll'?'两种首报':branch.name}`:'六根顺向 · 近 90 天'
  const counts=g.mature.length?`观察 ${g.favorable}/${g.mature.length}`:
    g.list.length?'观察未满 48 根':warm && !q.list.length?'模型预热中':'暂无观察'
  const summary=branch?`近 90 天顺向 ${branch.mature.length?branch.favorable+'/'+branch.mature.length:'未满期'}　快验 ${ratio(q.favorable,q.mature.length)}`:
    both.length && !here.length?`双段 ${ratio(split[3].favorable,split[3].mature.length)}　同期正式 ${ratio(split[0].favorable,split[0].mature.length)}`:
    same.length && !here.length?`同向 ${ratio(rows[4].favorable,rows[4].mature.length)}　全部正式 ${ratio(rows[3].favorable,rows[3].mature.length)}`:
    `${counts}　快验 ${ratio(q.favorable,q.mature.length)}`
  const elapsed=b.penBars??(b.count-1)
  const quiet=view.tf===5 && view.penCloses && elapsed*view.width>=7*DAY?
    `<div class="amber price-regime" role="note" title="严格笔上次确认按当时可见的收盘计算。遇缺口重计。">${b.lastPen?'距上次确认笔':'本段尚无确认笔，已过'} ${elapsed} 根 · 至少一周未成新笔</div>`:''
  return quiet+`<button id="priceReview" title="按此收盘核对命中、等待和价格方向，含后续失效的提示">
    <span><b>${hint}</b><small>${summary}</small></span>
    <span>${branch||(same.length||both.length) && !here.length?'核验':ratio(g.favorable,g.mature.length)} ${icon('right')}</span></button>`
}

// 只有确认当根确实匹配到原极值的早报，才能出现在确认记录的时间线上。
function earlier(view,r){
  const prior=view.priceLog.notices.filter(p=>!p.formal && p.at<r.at && p.at>=r.at-48*view.width &&
    formKey(p,r.at)===formKey(r,r.at) && view.outcomes.get(p.key)?.at===r.at &&
    view.outcomes.get(p.key)?.status==='原极值确认')
  const links=prior.map(p=>{
    const names=[p.selected?'精选':'',p.quick?'快验':'',p.watch?'观察':''].filter(Boolean).join('·')
    return `<div>${go(p.at,names+' v'+p.version+' '+time(p.at))}　早 ${(r.at-p.at)/view.width} 根　当时收盘 ${px(p.close)}</div>`
  })
  return links.join('')||'<div>此前 48 根没有连续有效且命中该极值的分层提示。</div>'
}

function priorEvidence(view,r,compact=false){
  if(!r.quick)return ''
  const prior=view.pricePrior?.get(r.key),bg=view.backgrounds?.get(r.key)
  if(!prior || prior.at!==r.at || prior.weekStart>r.at)return ''
  if(!prior.later)return compact?'':'<div class="price-regime">发报前未积满 26 个连续周，暂不作对照。</div>'
  const span=26*7*DAY
  const describe=v=>v?.total?`${v.favorable}/${v.total}`:v?'无样本':'未满期'
  if(compact)return `<div class="price-prior-line">同分支${esc(r.name)}顺向 · 近 26 周 ${describe(prior.later.point)}${prior.earlier?'　前段 '+describe(prior.earlier.point):''}</div>`
  const value=v=>v?.total?`<span>${describe(v)} 顺向<small>${v.confirmed}/${v.total} 确认 · ${v.weeks} 周有报</small></span>`:`<span>${describe(v)}</span>`
  const entries=[['branch','同分支'],['point',r.name],['regime',r.name+' · '+(bg?.regime??'')]]
  return `<div class="price-prior">
    <div>本币${r.extension?'反向延伸':'分型初现'}快验，按实际发报周固定。${prior.later.point.total<30?'近段同点型不足 30 条。':''}</div>
    <div class="past-line"><b>比较范围</b><b>前 26 周</b><b>近 26 周</b></div>
    ${entries.map(([k,name])=>`<div class="past-line"><span>${esc(name)}</span>${value(prior.earlier?.[k])}${value(prior.later[k])}</div>`).join('')}
    <div>${prior.earlier?'前段从 '+local(prior.weekStart-2*span)+' 起。':''}近段从 ${local(prior.weekStart-span)} 至 ${local(prior.weekStart)} 前。</div>
    <div>各段只算段末前已满 48 根的首报，包含撤销。每行在上一行基础上细分，历史结果不代表本次成功概率。</div></div>`
}

function lateDetail(s){
  const p=s.late
  if(!p)return ''
  const value=px2=>signed((px2/p.entry-1)*s.r.side*1e4,1)+' bp'
  return `<div>晚两分钟取价 ${px(p.entry)} · 同截止 ${value(p.same)} · 满 30 分 ${value(p.finish)}　${minuteGo(p.at,'第 32 分 '+time(p.at),s.r.plan==='edge')}</div>`
}

function waitDetail(view,s){
  const {r,path,status,gap,hit,known,lead,early}=s
  const n=(r.at-r.earlyAt)/view.width
  const prior=early?.path
  const version=r.version===r.earlyVersion?'同版':'换版'
  const edge=r.plan==='edge'
  const minute=edge||r.plan==='minute'
  const marker=edge?'收盘越界':minute?'分钟反转':r.plan==='tier'?'分档等待':'等到分型'
  const jump=minute?(t,label)=>minuteGo(t,label,edge):go
  const part=r.earlyExtension?'反向延伸':'分型初现'
  const display=p=>`<span class="${tone(p.move)}" title="次开 ${px(p.entry)} 至 30 分钟收盘 ${px(p.finish)}">${signed(p.move*1e4)} bp</span>`
  const trial=path&&prior&&n>0?(path.move>0&&prior.move<=0?'转顺向':path.move<=0&&prior.move>0?'转未顺向':'方向未变'):''
  const bg=view.backgrounds?.get(early?.r.key)
  return `<article class="price-case" data-price-at="${r.at}" data-key="${r.key}">
    <div class="row"><span><b class="${tone(r.side)}">${esc(r.name)} v${r.version}</b>　${marker}${marker===r.action?'触发':' · '+esc(r.action)}</span>${jump(r.at)}</div>
    <div class="row"><span>收盘 ${px(r.close)}　${esc(status)}${hit?' · 早 '+(minute?(known.at-r.at)/60000+' 分钟':lead+' 根'):''}</span>
      ${path?display(path):`<small>${gap?'无连续价格':minute?'未满 30 分钟':'未满六根'}</small>`}</div>
    <div class="row"><span>${n?go(r.earlyAt,'原快验 '+time(r.earlyAt)):'与原快验同柱'} · ${part}${n?' · '+version+'晚 '+(minute?(r.at-r.earlyAt)/60000+' 分钟':n+' 根'):''}</span>
      ${n&&prior?`<span>原 ${display(prior)}　${trial}</span>`:''}</div>
    ${r.action==='重新达标'?'<div class="price-regime">等待中原条件中断，沿用原编号，在新条件达标当根另算时间。</div>':''}
    <details><summary>对比两次收盘及核验时间</summary>
      <div>原快验 ${local(r.earlyAt)} v${r.earlyVersion} · 收盘 ${px(r.earlyClose)} · ATR ${num(r.earlyAtr,4)}</div>
      ${minute?`<div>最后已收五分钟主钟 ${go(r.mainAt,local(r.mainAt))} · 本次按一分钟收盘发报</div>`:''}
      ${edge&&r.standardHigh!=null?`<div>标准尾柱 ${px(r.standardLow)} 至 ${px(r.standardHigh)} · 分钟收盘 ${px(r.close)} ${r.side>0?'跌破下沿':'突破上沿'}</div>`:''}
      ${minute&&r.peak!=null?`<div>跟踪${r.side>0?'高':'低'}点 ${px(r.peak)} · 前分钟${r.side>0?'低':'高'}点 ${px(r.edge)} · 回撤 ${num((r.peak-r.close)*r.side/r.earlyAtr,3)} ATR</div>`:''}
      ${r.plan==='tier'&&r.earlyExtension?`<div>${bg?.at===r.earlyAt?'快验前行情 '+esc(bg.regime)+' · ':''}原同版等待上限 ${r.limit} 根</div>`:''}
      ${prior&&n?`<div>原快验次开 ${px(prior.entry)} → ${px(prior.finish)}　${go(prior.at,'原第六根 '+time(prior.at))}</div>`:''}
      <div>本次极值柱开盘 ${local(r.extreme)} · 结构价 ${px(r.price)} · 极值后 ${minute?(r.at-r.extreme-view.width)/60000+' 分钟':((r.at-r.extreme)/view.width-1)+' 根'}</div>
      <div>${go(r.seen,'本版首次可见 '+time(r.seen))}</div>
      ${known?`<div>${go(known.at,esc(known.status)+' '+time(known.at))} ${esc(known.reason)}</div>`:''}
      ${path?`<div>本次次开 ${px(path.entry)} → ${px(path.finish)}　${jump(path.at,(minute?'本次第 30 分 ':'本次第六根 ')+time(path.at))}</div>`:''}
      ${lateDetail(s)}
      <div>${esc(r.id)} · 跟随层级 ${r.follow}</div>
    </details></article>`
}

function priceDetail(view,s){
  const {r,path,known,status,hit,lead}=s
  if(r.plan)return waitDetail(view,s)
  const origin=r.origin!=null,delay=origin?(r.at-r.origin)/view.width:0
  const age=(r.at-r.extreme)/view.width-1
  const branch=r.extension?'反向延伸':'分型初现'
  const bg=view.backgrounds?.get(r.key)
  const tag=bg?.at===r.at && bg.through===r.at-view.width && Number.isFinite(bg.z)?
    `发报前 6 小时 · ${esc(bg.regime)}　z ${signed(bg.z,2)}　截至 ${local(bg.through)}`:''
  const earlierTurn=r.quick && r.extension===false && bg?.at===r.at && bg.priorTurn>=r.seen && bg.priorTurn<r.at?
    `<div>同版形态早 ${(r.at-bg.priorTurn)/view.width} 根出现，当时幅度未达快验。${go(bg.priorTurn,'看当时收盘')}</div>`:''
  const ver=origin && r.version!==r.originVersion
  const timing=origin?(delay?`${ver?'换版':'同版'}晚 ${delay} 根`:'与快验同柱'):''
  const labels=r.formal?['严格确认',r.aligned?'正式同向':'',r.split?.both?'双段同向':''].filter(Boolean).join(' · '):stages.filter(([k])=>r[k]).map(([,v])=>v).join(' · ')
  return `<article class="price-case" data-price-at="${r.at}" data-key="${r.key}">
    <div class="row"><span><b class="${tone(r.side)}">${esc(r.name)} v${r.version}</b>　${labels}</span>${go(r.at)}</div>
    <div class="row"><span>收盘 ${px(r.close)}　${status}${hit?' · 早 '+lead+' 根':''}</span>
      ${path?`<span title="次开 ${px(path.entry)} 至第六根收盘 ${px(path.finish)}" class="${tone(path.move)}">${signed(1e4*path.move)} bp</span>`:`<small>${s.gap?'无连续价格':'未满六根'}</small>`}
    </div>
    ${origin?`<div class="row"><span>${delay?'观察当根':'快验首报'} · ${branch} · ${r.watch?timing:'快验当根未通过观察'}</span>
      ${delay?go(r.origin,'原快验 '+time(r.origin)):''}</div>`:''}
    ${tag?`<div class="price-regime">${tag}</div>`:''}
    ${earlierTurn}
    ${r.quick&&age>=48?`<div class="price-regime"><b class="neg">极值收盘后已过 ${age} 根才首报。</b>48 根验证从首报重新起算。</div>`:''}
    ${priorEvidence(view,r,true)}
    ${flowEvidence(view,r)}
    <details><summary>查看当时依据和核验时间</summary>
      <div>极值柱开盘 ${local(r.extreme)} · 结构价 ${px(r.price)} · 极值后 ${(r.at-r.extreme)/view.width-1} 根</div>
      ${origin?`<div>标准柱余量 ${num(r.clearance,4)} ATR　方向分数 ${signed(r.score,5)}</div>
      <div>训练标签截至 ${local(r.trained)} · ${num(r.samples,0)} 根 · 快验 v${r.originVersion}</div>`:''}
      ${r.formal?`<div>确认当根方向分数 ${signed(r.score,5)} · ${r.aligned?'同向':'未同向'}<br>训练标签截至 ${local(r.trained)} · ${num(r.samples,0)} 根</div>`:''}
      ${r.split?`<div>全年 ${signed(r.split.annual,5)} · 前 26 周 ${signed(r.split.earlier,5)}　后 26 周 ${signed(r.split.later,5)} · ${r.split.both?'双段同向':'未同时同向'}<br>
        训练标签区间 ${local(r.trained+view.width-52*7*DAY)} 至 ${local(r.trained)} · 各 52,416 根</div>`:r.formal?'<div>尚未积满 52 个完整训练周。</div>':''}
      ${r.formal?earlier(view,r):''}
      ${!r.formal?go(r.seen,'本版首次可见 '+time(r.seen)):''}
      ${known?`<div>${go(known.at,esc(known.status)+' '+time(known.at))} ${esc(known.reason)}</div>`:''}
      ${path?`<div>次开 ${px(path.entry)} → ${px(path.finish)}　${go(path.at,'第六根 '+time(path.at))}</div>`:''}
      ${lateDetail(s)}
      ${priorEvidence(view,r)}
      <div>${esc(r.id)} · 跟随层级 ${r.follow}</div>
    </details></article>`
}

function leadCoverage(chosen,context){
  const {name,flag,strict,leadCounts}=chosen
  return `<section class="price-lead" data-lead-flag="${flag}" aria-label="按提前分钟核对覆盖">
    <div><strong>${esc(name)} · 至少提前多久</strong><span>${strict?'按'+(context?'该行情下的':'本段')+strict+' 个正式点计算':'本组尚无正式点'}</span></div>
    <div class="lead-cells">${leadMinutes.map((m,i)=>{
      const n=leadCounts[i]
      return `<div data-lead-min="${m}" data-count="${n}" data-total="${strict}">
        <span>≥ ${m} 分</span><b>${ratio(n,strict)}</b>
        <div class="lead-meter"><i style="width:${strict?100*n/strict:0}%"></i></div>
        <small>${n}/${strict}</small></div>`
    }).join('')}</div>
  </section>`
}

function jointCoverage(view,b,stats,chosen,context,choice){
  // 先按正式时的行情分组，再从整支快验回查。首报与确认可能分属不同行情。
  const group=stats.rows[3].list
  const strict=context && chosen.flag!=='phaseAll'?group.filter(s=>regimeAt(view,s.r)===chosen.name):group
  const source=context?stats.branches.find(s=>s.flag===choice.layer):chosen
  const {total,covered,forward}=jointLeads(view,b,stats.from,strict,source.list)
  const ten=leadMinutes.indexOf(10)
  const insight=total?'早 ≥ 10 分且顺向 '+forward[ten]+'/'+total+' · '+ratio(forward[ten],total):'暂无留足前后 4 小时的正式点'
  return `<details class="price-joint" data-joint-flag="${chosen.flag}" ${choice.joint?'open':''}>
    <summary>提前且顺向<span>${insight}</span></summary>
    <div class="price-regime">${esc(chosen.name)} · 共 ${total} 个正式点，前后各留满 4 小时。${context?'行情按正式确认时分组。':''}</div>
    <div class="joint-key"><span>够早且 30 分钟顺向</span><span>够早但未顺向</span></div>
    <div class="lead-cells">${leadMinutes.map((m,i)=>{
      const n=forward[i],early=covered[i]
      return `<div data-joint-min="${m}" data-count="${n}" data-total="${total}" data-covered="${early}" title="至少早 ${m} 分钟的有 ${early} 个，其中 ${n} 个顺向">
        <span>≥ ${m} 分</span><b>${ratio(n,total)}</b>
        <div class="lead-meter"><i style="width:${total?100*n/total:0}%"></i><i style="width:${total?100*(early-n)/total:0}%"></i></div>
        <small>${n}/${total}</small></div>`
    }).join('')}</div>
    <div class="price-regime">未提前的正式点仍计入分母。确认后才知道提前多久，不能按这个结果筛选当时的提示。</div>
  </details>`
}

function stability(view,b,from,chosen){
  const start=Math.max(from+view.width,view.priceLog.first)
  const mid=Math.ceil((start+b.closed)/2/view.width)*view.width
  const counts=(label,items)=>{
    const n=items.length,k=items.filter(s=>s.path.move>0).length
    return `<span>${label} <b>${ratio(k,n)}</b> ${k}/${n}</span>`
  }
  const a=chosen.mature.filter(s=>s.r.at<mid && s.r.at+48*view.width<=mid)
  const c=chosen.mature.filter(s=>s.r.at>=mid)
  const excluded=chosen.mature.length-a.length-c.length
  return `<div class="price-stability" title="两半各自留足 48 根 · 分界 ${local(mid)} · 跨中线 ${excluded} 条">
    ${counts('前半段',a)}${counts('后半段',c)}
    <small>分界 ${local(mid)} · 各自满 48 根${excluded?' · 跨界 '+excluded+' 条':''}</small></div>`
}

function priceModes(view,active){
  const buttons=[['watch','预判与确认'],['quickAll','快验 · 首报条件']]
  if(view.priceFlow)buttons.push(['flow','多周期量价'])
  if(view.priceContext)buttons.push(['phaseAll','行情与点型'])
  if(view.priceTiming)buttons.push(['waitTier','等待对照'])
  buttons.push(['both52','正式点 · 固定 52 周'])
  return `<div class="pills price-mode">${buttons.map(([key,text])=>
    `<button data-price-mode="${key}" class="${key===active?'active':''}" aria-pressed="${key===active}">${text}</button>`).join('')}</div>`
}

export function showPrices(view,b,initial={}){
  if(!view.priceLog)return
  const choice={range:'90',kind:'0',side:'0',flag:'watch',result:'all',layer:'quickTurn',axis:'peer',source:'quick',band:'全部',...initial}
  const {range,kind,side,flag,result,layer}=choice
  if(flag==='flow' && view.priceFlow){
    const states=view.priceLog.notices.filter(r=>r.quick||r.formal).map(r=>priceState(view,r,b.closed))
    return showFlow(view,b,states,choice,priceModes(view,'flow'),priceDetail,update=>showPrices(view,b,{...choice,...update}))
  }
  const context=!!view.priceContext && markets.some(([key])=>key===flag)
  const waiting=!!view.priceTiming && waitItems(view).some(([k])=>k===flag)
  const stats=priceWindow(view,b,range,side,kind,context?layer:null,waiting)
  const {rows,split,branches,regimes,waits,warm,from}=stats
  const fixed=splitStages.some(([key])=>key===flag)
  const byBranch=branchStages.some(([key])=>key===flag)
  const group=context?regimes.filter(r=>r.flag!=='phaseCold'||r.list.length||r.strict||r.flag===flag):
    fixed?split:byBranch?branches:waiting?waits:rows
  const chosen=group.find(r=>r.flag===flag)
  const base=split[0]
  const diff=r=>r.mature.length && base.mature.length?
    100*(r.favorable/r.mature.length-base.favorable/base.mature.length):null
  const baseLabel=base.list.length?`本段可比 ${base.list.length} 个正式点，首个可比时间 ${local(base.list[0].r.at)}。`:'本段暂无可比正式点。'
  const skipped=rows[3].list.length-base.list.length
  const select=(k,list,label)=>`<select data-price-filter="${k}" aria-label="${label}">${list.map(([v,n])=>
    `<option value="${v}" ${choice[k]===v?'selected':''}>${n}</option>`).join('')}</select>`
  const values=group.map(r=>{
    const strict=fixed||r.flag==='formal'||r.flag==='aligned'
    const n=r.mature.length
    return `<button data-price-group="${r.flag}" aria-pressed="${r.flag===flag}" class="price-line">
      <span>${r.name}</span><span>${ratio(r.favorable,n)}<small>${n?r.favorable+' / '+n:''}</small></span>
      <span class="${tone(r.mean)}">${signed(r.mean,1)}</span>
      <span>${fixed?(r===base?'基准':signed(diff(r),2)):strict?'—':ratio(r.hits.length,n)}<small>${strict||!n?'':r.hits.length+' / '+n}</small></span>
      <span>${fixed?r.delay:strict?'—':waiting?r.leadMinutes:r.lead}</span>
      <span>${(r.flag==='formal'||r===base)?num(r.strict,0)+' 点':ratio(r.cover,r.strict)}<small>${r.flag==='formal'||r===base||!r.strict?'':r.cover+' / '+r.strict}</small></span></button>`
  }).join('')
  const visible=chosen.list.filter(s=>result==='all' || (result==='up' && s.path?.move>0) ||
    (result==='down' && s.path && s.path.move<=0) || (result==='miss' && !s.r.formal && s.mature && !s.hit) ||
    (result==='early' && s.r.watch && s.r.at===s.r.origin) || (result==='late' && s.r.watch && s.r.at>s.r.origin) ||
    (result==='waitLater' && s.r.at>s.r.earlyAt) || (result==='waitRetry' && s.r.action==='重新达标') ||
    (result==='waitImprove' && s.change>0) || (result==='waitWorse' && s.change<0) ||
    (result==='waitFractal' && s.r.action==='原生分型') || (result==='waitReverse' && s.r.action==='分钟反转') ||
    (result==='waitAcross' && s.r.action==='分钟收破') ||
    (result==='waitAfter' && ['延伸后分型','分型与到期同根'].includes(s.r.action))).reverse()
  const shown=visible.slice(0,40)
  const waitDiff=waiting&&chosen.strict?5*(chosen.ahead-waits[0].ahead):null
  const timing=waiting?
    `${chosen.strict?'按本段全部正式点，未提前按 0 计，平均早 '+num(chosen.ahead*5,2)+' 分钟。':'暂无可比正式点。'}${chosen!==waits[0]&&waitDiff!=null?
      '比原快验'+(waitDiff===0?'平均提前量相同':(waitDiff>0?'多提前 ':'少提前 ')+num(Math.abs(waitDiff),2)+' 分钟')+'，新增覆盖 '+chosen.gain+' 个，少覆盖 '+chosen.lost+' 个。':''}
     ${chosen.total?'未提前的满期正式点补入 '+chosen.fill+' 个，整组顺向 '+chosen.forward+'/'+chosen.total+'（'+ratio(chosen.forward,chosen.total)+'）。':''}`:
    context?
    `${chosen.mature.length?'极值收盘至快验首报的中位等待为 '+median(chosen.mature.map(({r})=>(r.at-r.extreme)/view.width-1))+' 根。':''}按${chosen.name}的正式点计，提前覆盖 ${chosen.cover}/${chosen.strict}${chosen.fromOther?'，其中 '+chosen.fromOther+' 条早报发出时行情不同':''}。${chosen.strict?'未提前按 0 计，平均早 '+num(chosen.ahead*5,2)+' 分钟。':''}`:
    chosen.delay!=null?
    (chosen.list.length?`该组从极值柱收盘到正式确认中位 ${chosen.delay} 根，在确认行展开可看对应早报。`:''):
    (chosen.strict?`全段 ${chosen.strict} 个正式点从极值到确认中位 ${rows[3].delay} 根。未提前按 0 计，${chosen.name}平均提前 ${num(chosen.ahead,2)} 根。`:'')
  const branchNote=byBranch&&chosen!==branches[0]&&chosen.mature.length?
    `占满期快验 ${ratio(chosen.mature.length,branches[0].mature.length)}，六根顺向相差 ${signed(100*(chosen.favorable/chosen.mature.length-branches[0].favorable/branches[0].mature.length),2)} 个百分点。`:''
  const instructions=`<details class="price-notes"><summary>条件、分母和时间口径</summary>
    ${waiting?`<p>原快验走分型分支时，各方案均立即报。反向延伸按快验前 6 小时行情判断顺势、震荡和逆势。分档等待的同版上限依次为一类及三类 0、1、2 根，普通二类 0、1、1 根，跟随类二 1、2、2 根。无预热立即报。</p>
      <p>原版本连续有效时，分档等待遇分型或相对快验收盘不利回撤达原 ATR 的 0.25 倍就提前结束，否则到期发。“等到分型”只看反向分型。两种都不再要求原离开幅度。若改版或条件中断，只在此后首次重新符合快验时发，可能等得更久，也可能不再发。</p>
      ${view.priceEdge?`<p>收盘越界在仍满足精选延伸且净空为正时观察。以买点为例，下一至四个已收分钟的高点都低于刚收完的标准尾柱高点，且本分钟收盘跌破尾柱低点才试报。卖点反向。后续包含仍可能改变分型。${esc(view.priceEdge.version)}</p>`:''}
      ${view.priceMinute?`<p>分钟反转从原延伸柱的最后一分钟开始。买点跟踪分钟最高，新的高点严格更低、收盘跌破上一分钟最低，且从跟踪高点回撤至少原 ATR 的 0.5 倍才报。卖点镜像。两种分钟试算遇主钟分型先到即发。柱内触及原极值，冻结该柱余下的抢先机会。改版仍须重新达标。${esc(view.priceMinute.version)}</p>
      <p>时间按实际分钟。点击分钟方案发报时刻进入一分钟图。晚 2 分钟按第三分钟开盘计价，同截止仍看第 30 分钟收，满 30 分看第 32 分钟收。此项只改变取价，结构和信号都不动。</p>`:''}
      <p>每组从自己的发报后次开算到满 30 分钟的收盘。整组在正式确认时补入未被本段有效早报提前覆盖的正式点，保留所有误报。新旧记录跨窗口或换版，分母可能不同。比较只用于回放，保留原快验和正式点。${esc(view.priceTiming.version)}</p>`:''}
    ${view.priceContext?`<p>发报前 6 小时取触发柱之前 73 个连续五分钟收盘。净变动除以 72 次价差的平方和开方得到 z。达到 +1 为上行，达到 −1 或更低为下行，其余和全平为震荡。该分类与均线趋势独立。分型初现指本编号首次快验走分型分支；同版形态可能更早出现，明细会标明。</p>
      <p>行情与点型页中，价格、原极值确认和早几根按快验当时的行情分组。覆盖列按正式确认时的行情计算，计入此前其他行情中发出的有效早报。前后半段按可见收盘时间等分，各自留足 48 根。未满期不参与顺向率。${esc(view.priceContext.version)}</p>
      <p>单条快验明细另按当时已结束的 26 周与此前 26 周核对原始快验。每周以北京时间周一 08:00 为界，左端含界，满 48 根的时刻须严格早于右端。每段需要连续数据和 73 个在先收盘。先固定本币与分支，再看同点型同买卖方向，最后再限于同一行情。跟随类二合并不同跟随层。此处不需要方向模型分数。${esc(view.priceContext.priorVersion??'')}</p>`:''}
    <p>方向观察是五分钟研究分层。本收盘满足快验条件，处理包含关系后，极值右边的标准柱留有至少 0.25 ATR 余量，且本币估计方向与点位一致。同一编号和跟随层级仅报首次。可能与快验同柱，也可能晚发或换版。不改变原始点和策略。</p>
    <p>正式同向仅在正式确认当根单独计算方向分数，严格大于零才纳入。实心点名前缀“同”表示该层，同时满足双段同向时优先显示“双”。它是全部正式点的子集，覆盖列按当前预热后全部正式点计该层占比，不改变确认时间。此项为事后补充研究。</p>
    <p>双段同向把前 52 个完整周按时间分为两半，独立拟合，两个有符号分数都大于零。只在正式点确认当根读取，实心前缀“双”。两组可重叠，也可能只有双段同向。全年同向把同一段的 52 周合并拟合一次。四行使用相同的可比正式点范围，差值为相对同期正式点的六根顺向率差，单位为百分点。延迟取可见正式点距极值收盘的中位根数。占比按当前可比正式点计，含未满 48 根。</p>
    <p>本次底本首根收盘为 ${local(view.priceLog.first)}。补入更早的行情可能改变分数与入选记录。遇到缺口重新预热。</p>
    <p>每周一 08:00 北京时间更新，仅用周界前已有第六根结果的样本，最多 156 周，需先经过 10 个周组。方向分数不表示概率，近期也可能低于快验。</p>
    <p>顺向按次开到 30 分钟收盘，五分钟方案即第六根收盘。卖点反向，平价计未顺向。均值以基点计，1 bp 为 0.01%，未扣费。表内价格、确认、提前仅计满 240 分钟且连续的提示，包含失效和撤销。明细到时可看价格。</p>
    <p>确认只认原极值连续有效。提前取命中时提前量的中位数，等待对照以分钟计，其他表以根数计。所有层仅比较模型预热后的时段。覆盖用该时段内的全部正式点作分母，计该段已发且命中的对应提示，包含已确认但未满 48 根的提示。各层可重合，不能相加。</p>
    ${context||waiting||byBranch?'<p>至少提前多久按正式确认收盘减去该方案实际发报收盘的分钟数。每档采用相同的正式点分母。早 12 分钟同时计入至少 5 和 10 分钟两档。未提前的正式点仍计入分母。</p>':''}
    <small>${esc(view.priceLog.version)} · ${esc(view.priceLog.splitVersion??'')} · 北京时间</small></details>`
  dialog(`价格顺向核验 · ${coin(view.quote.id)} · 5 分钟`,`<div class="price-study">
    ${priceModes(view,fixed?'both52':byBranch?'quickAll':context?'phaseAll':waiting?'waitTier':'watch')}
    <div class="price-filters">${select('range',[['90','近 90 天'],['30','近 30 天'],['chart','仅图内']],'时间范围')}
    ${select('kind',[['0','全部点型'],['1','一类'],['2','二类'],['4','类二'],['3','三类']],'点型')}
    ${select('side',[['0','买卖双向'],['1','只看买点'],['-1','只看卖点']],'方向')}
    ${context?select('layer',branchStages,'首次快验分支'):''}</div>
    <div class="price-sub">${waiting?local(Math.max(from,view.priceLog.first-view.width))+' 之后至 '+local(b.closed)+'（含）　北京主钟收盘':local(Math.max(from+view.width,view.priceLog.first))+' — '+local(b.closed)+'　北京收盘'}</div>
    ${byBranch?'<p>只认第一次快验。反向延伸要求离开极值至少 2.5 ATR，分型初现至少 1.25 ATR 并满足分离条件。同版形态可能更早出现。两组互斥，后来的观察或撤销不会改变归组。覆盖用全段正式点作分母。</p>':''}
    ${waiting?`<p>原快验照常显示。反向延伸可按行情与点型等 0 至 2 根，或等到分型。条件中断须重新达标，可能超限。提前按命中中位分钟显示。${view.priceMinute?'分钟方案逐分判断，这里只显示到五分钟收盘。点击发报时间，或从当前收盘'+minuteGo(b.closed,'进入一分钟图逐分试算',flag==='waitEdge'):''}</p>`:''}
    ${context?`<p>按快验发报前 6 小时分组，排除触发柱。覆盖按正式点确认前的行情计。${b.lastPen?'距本段上次确认笔 '+b.penBars+' 根（'+local(b.lastPen)+'）。':'本段尚无确认笔。'}点选行可逐条核对。</p>`:''}
    ${fixed?`<p>原分数看“正式同向”，52 周合并看“全年同向”。前后各 26 周都同向才标“双”。${baseLabel}${skipped?' 另有 '+skipped+' 个正式点未积满 52 周。':''}</p>`:''}
    <div class="price-table${fixed?' fixed52':waiting?' wait-table':''}">
      <div class="price-line"><span>点击看明细</span><span>${waiting?'顺向 30 分':'六根顺向'}</span><span>均值 bp</span><span>${fixed?'差值 · 百分点':'原极值确认'}</span><span>${fixed?'延迟根数':waiting?'早几分':'早几根'}</span><span>${fixed?'占比':'覆盖'}</span></div>
      ${values}</div>
    ${context||waiting||byBranch?leadCoverage(chosen,context)+jointCoverage(view,b,stats,chosen,context,choice):''}
    ${context||waiting?stability(view,b,from,chosen):''}
    ${waiting&&view.priceMinute?`<div class="price-regime wait-late">晚 2 分钟取价 · 同截止 ${chosen.lateSame}/${chosen.lateN}（${ratio(chosen.lateSame,chosen.lateN)}）　满 30 分 ${chosen.lateFull}/${chosen.lateN}（${ratio(chosen.lateFull,chosen.lateN)}）</div>`:''}
    ${timing||branchNote?`<div class="price-timing">${branchNote}${timing}</div>`:''}
    ${waiting&&chosen!==waits[0]?`<div class="price-regime wait-pairs">同版推迟且两次均在本段满 48 根的 ${chosen.paired} 条中，${chosen.improve} 条转顺向，${chosen.worse} 条转未顺向。可在记录中筛选。</div>`:''}
    <p>${chosen.flag==='watch'&&chosen.mature.length&&rows[1].mature.length&&
      chosen.favorable/chosen.mature.length<rows[1].favorable/rows[1].mature.length?
      '<b class="neg">本组观察顺向率低于快验。</b>':''}${fixed&&diff(chosen)<0?'<b class="neg">本组顺向率低于同期正式点。</b>':''}${chosen.mean<0?'<b class="neg">均值为负。</b>':''}研究分层按当前收盘统计，满 48 根才计分。${warm&&!fixed?'预热期另有 '+warm+' 条快验未参与比较。':''}${chosen.mature.length<30?'本组满期样本不足 30 条，结果容易波动。':''}</p>
    ${instructions}
    <div class="row price-caption"><b>${chosen.name} · ${visible.length} 条</b>
    ${select('result',[['all','全部记录'],['up',waiting?'30 分顺向':'六根顺向'],['down',waiting?'30 分未顺向':'六根未顺向'],...(!fixed&&flag!=='formal'&&flag!=='aligned'?[['miss','结构未中']]:[]),
      ...(flag==='waitMinute'?[['waitReverse','分钟反转触发']]:[]),
      ...(flag==='waitEdge'?[['waitAcross','分钟收破触发']]:[]),
      ...(waiting&&flag!=='waitBase'?[['waitLater','晚于快验'],['waitImprove','同版转顺向'],['waitWorse','同版转未顺向'],['waitFractal','原生分型'],['waitAfter','延伸后分型'],['waitRetry','重新达标']]:[]),
      ...(flag==='watch'?[['early','与快验同柱'],['late','晚于快验']]:[])],'记录筛选')}</div>
    <div class="price-cases">${shown.map(s=>priceDetail(view,s)).join('')||'<div class="empty">该组暂无记录，可扩大时间范围或切换点型</div>'}</div>
    ${shown.length<visible.length?'<button id="priceMore" class="link">再看 40 条</button>':''}
    </div>`)
  const body=$('popbody')
  const joint=body.querySelector('.price-joint')
  if(joint)joint.ontoggle=()=>{choice.joint=joint.open}
  body.querySelectorAll('[data-price-mode]').forEach(el=>el.onclick=()=>showPrices(view,b,{...choice,flag:el.dataset.priceMode,
    layer:byBranch && el.dataset.priceMode==='phaseAll'?flag:layer,result:'all'}))
  body.querySelectorAll('[data-price-filter]').forEach(el=>el.onchange=()=>showPrices(view,b,{...choice,[el.dataset.priceFilter]:el.value}))
  body.querySelectorAll('[data-price-group]').forEach(el=>el.onclick=()=>showPrices(view,b,{...choice,flag:el.dataset.priceGroup,result:'all'}))
  if($('priceMore')){
    let n=shown.length
    $('priceMore').onclick=()=>{
      body.querySelector('.price-cases').insertAdjacentHTML('beforeend',visible.slice(n,n+40).map(s=>priceDetail(view,s)).join(''))
      n+=40
      if(n>=visible.length)$('priceMore').remove()
    }
  }
}
