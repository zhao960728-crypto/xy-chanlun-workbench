import { $, coin, dialog, download, esc, icon, local, num, rate, signed, time, tone } from './common.js'

const DAY=86400000,cold='未分档'
const sources=[['quick','全部快验'],['extension','反向延伸'],['turn','分型初现'],['formal','正式确认']]
const axes=[['peer','同类位置'],['votes','多周期同向数'],['volume','当柱量比'],['strength','六柱强弱'],['market','普通行情参照']]
const bands=['上档','中档','下档',cold]
const choices={peer:bands,market:bands,votes:['3 周期同向','2 周期同向','1 周期同向','0 周期同向',cold],
  volume:['放量','常量','缩量',cold],strength:['顺向较强','拉锯','逆向较强',cold]}
const guidance={
  peer:'按同币、同类的历史方向读数分档。一类、二类、跟随类二与三类各自比较，买卖方向已换算。上档也可能低于 50%。',
  market:'按此前普通行情的方向读数分档。快验与普通收盘的分布不同，各档数量可能相差很大。',
  votes:'每个周期最近四根完整柱的净变动与信号一致得一票。15 分、1 小时、4 小时各一票，平价不计。票数多不代表更可靠。',
  volume:'当柱成交量除以前 20 柱均量。达到 1.5 倍记放量，低于 0.75 倍记缩量。分母为零时不分档。',
  strength:'六柱净变动除以六次价差绝对值之和，卖点反向。达到 +0.35 为顺向较强，降至 −0.35 为逆向较强。'
}
const tag=r=>r.formal?'正式确认':r.extension?'延伸快验':'分型初现'
const multiple=v=>Number.isFinite(v)?num(v,2)+'×':'—'
const ratio=(n,d)=>d?rate(n/d,1):'—'
const count=(n,d)=>d?ratio(n,d)+` (${n}/${d})`:'—'
const basis=v=>v==null?'—':Math.abs(v)<.005?'0.00':signed(v,2)
const form=(r,t)=>[r.id,r.follow,r.extreme,r.price,t].join('|')
const votes=m=>[m.move15,m.move60,m.move240].filter(v=>v>0).length

export function flowAt(view,r){
  const value=view.flowReadings?.get(r.key)
  return value?.at===r.at && (r.quick||r.formal)?value:null
}

export function flowClass(item,axis){
  const m=item?.measures
  if(axis==='peer')return item?.peerBand??cold
  if(axis==='market')return item?.marketBand??cold
  if(!m)return cold
  if(axis==='volume')return !Number.isFinite(m.volumeRatio)?cold:m.volumeRatio>=1.5?'放量':m.volumeRatio<.75?'缩量':'常量'
  if(axis==='strength')return m.efficiency6>=.35?'顺向较强':m.efficiency6<=-.35?'逆向较强':'拉锯'
  return `${votes(m)} 周期同向`
}

// 只对已满期的两端做事后解释。少一端的条件无法比较，单独披露保留数量。
export function comparableFlow(top,bottom){
  const cells=new Map()
  for(const [idx,group] of [top,bottom].entries()){
    for(const s of group.items){
      if(!s.mature)continue
      const r=s.r
      const key=[r.id.split('/')[0],r.follow?4:r.kind,r.side,tag(r),new Date(r.at).getUTCFullYear()].join('|')
      if(!cells.has(key))cells.set(key,[0,0,0,0])
      const v=cells.get(key)
      v[idx]++
      if(s.path.move>0)v[idx+2]++
    }
  }
  let count=0,upper=0,lower=0,weight=0,delta=0
  for(const [a,b,x,y] of cells.values()){
    if(!a||!b)continue
    const w=a*b/(a+b)
    count++;upper+=a;lower+=b;weight+=w
    delta+=w*(x/a-y/b)
  }
  return {count,upper,lower,gap:weight?100*delta/weight:null}
}

export function flowTable(view,b,states,choice){
  const {range,kind,side,source,axis}=choice
  const from=range==='chart'?view.rows[0].openTime:b.closed-Number(range)*DAY
  const all=states.filter(s=>s && s.r.at>from && s.r.at<=b.closed &&
    (!Number(kind) || (s.r.follow?4:s.r.kind)===Number(kind)) && (!Number(side)||s.r.side===Number(side)))
  const formal=new Set(all.filter(s=>s.r.formal).map(({r})=>form(r,r.at)))
  const primary=source==='formal'
  const included=all.filter(({r})=>primary?r.formal:
    r.quick && (source==='quick' || source==='turn'&&r.extension===false || source==='extension'&&r.extension===true))
  const data=included.map(s=>{
    const reading=flowAt(view,s.r)
    return {...s,reading,band:flowClass(reading,axis)}
  }).sort((a,b)=>b.r.at-a.r.at || b.r.key-a.r.key)
  const link=s=>s.hit && s.known.at>s.r.at && s.known.at-s.r.at<=48*view.width && formal.has(form(s.r,s.known.at))
  function group(name,items){
    const mature=items.filter(s=>s.mature)
    const good=mature.filter(s=>s.path.move>0).length
    const right=mature.filter(s=>s.hit).length
    const covered=new Map(items.filter(link).map(s=>[form(s.r,s.known.at),(s.known.at-s.r.at)/60000]))
    const n=mature.length
    return {name,items,n,good,right,turn:mature.filter(s=>s.r.quick && s.r.extension===false).length,
      total:formal.size,covered:covered.size,
      ahead:formal.size?[...covered.values()].reduce((a,v)=>a+v,0)/formal.size:null,
      mean:n?mature.reduce((a,v)=>a+v.path.move*10000,0)/n:null}
  }
  return {from,total:group('全部',data),groups:choices[axis].map(n=>group(n,data.filter(s=>s.band===n))),primary}
}

export function flowButton(view,b){
  if(!view.priceFlow || !view.priceLog)return ''
  const row=view.priceLog.notices.findLast(r=>r.at<=b.closed && r.at>b.closed-90*DAY && (r.quick||r.formal))
  const info=row?flowAt(view,row):null
  const m=info?.measures
  const title=row?`${row.at===b.closed?'本柱':'最近'}${tag(row)} · ${esc(row.name)} · ${time(row.at)}`:'近 90 天暂无提示'
  return `<button id="flowReview" data-source="${row?.formal?'formal':'quick'}" title="在快验和正式各自收盘，查看量价与同类历史">
    <span><b>多周期量价</b><small>${title}</small></span>
    <span><b>${info?.peerBand??cold} ${icon('right')}</b><small>${m?`同向 ${votes(m)}/3 · 量 ${multiple(m.volumeRatio)}`:'等待已收盘数据'}</small></span></button>`
}

function detailCard(r,d){
  const m=d?.measures,h=d?.prior
  if(!d)return '<p>该条暂无量价记录</p>'
  const axes=m?[[15,'15 分'],[60,'1 小时'],[240,'4 小时']].map(([k,label])=>{
    const x=m['move'+k],up=x*r.side
    return `<div><small>${label} · ${time(m['closed'+k])}</small><b class="${tone(up)}">${up===0?'→':up>0?'↑':'↓'} ${x>0?'同向':x<0?'反向':'走平'}</b></div>`
  }).join(''):''
  const past=h?.inBand!=null?
    `按本季分界回看同类 ${h.count} 条，落入此档 ${h.inBand} 条，顺向 ${count(h.inBandPositive,h.inBand)}。${h.inBand<30?'同档不足 30 条。':''}`:
    d.score==null?'连续历史尚不足以估计方向。':`同类仅 ${h?.count??0} 条，满 60 条才分档。`
  return `<section class="flow-card">
    <div class="row"><b>${tag(r)} · ${esc(r.name)} v${r.version}</b><button class="link" data-event="${r.at}">${local(r.at)} ${icon('right')}</button></div>
    <div class="flow-tiles">${axes}${m?`<div><small>当柱 / 前 20 柱</small><b>${multiple(m.volumeRatio)}</b></div>
      <div><small>六柱效率</small><b>${signed(m.efficiency6,2)}</b></div>`:'<small>未满 301 根连续五分钟柱</small>'}</div>
    <div class="flow-prior"><strong>同类${d.peerBand}</strong>　${past}</div>
    <details class="flow-model"><summary>收盘时的量价依据</summary>
      <div>普通行情${d.marketBand} · 方向读数 ${signed(d.score,5)} · 同类档界 ${signed(h?.low,5)} / ${signed(h?.high,5)}</div>
      ${m?`<div>15 分、1 小时、4 小时的顺向强度依次为 ${signed(m.move15)}、${signed(m.move60)}、${signed(m.move240)}。近六柱均量相对前 36 柱为 ${multiple(m.recentVolumeRatio)}，36 柱方向效率 ${signed(m.efficiency36)}。</div>`:''}
      <div>季初 ${local(d.quarter)} · 最多回看两年 · 可用训练柱 ${num(d.samples,0)} 根</div>
      <div>${d.through==null?'未达到训练要求。':`训练收盘 ${local(d.through-(d.samples-1)*300000)} 至 ${local(d.through)}。`}本地历史起点变化会影响读数和同类分档。</div>
      ${h?`<div>同类按当时收盘读数归档，历史最后一条 ${local(h.last)}。同类整体 ${count(h.positive,h.count)}。</div>`:''}
      <div>价量分档独立于原方向观察层。读数按买卖方向换算，数值不代表发生概率。</div>
    </details></section>`
}

export function flowEvidence(view,r){
  const d=flowAt(view,r)
  if(!d)return ''
  const m=d.measures
  return `<details class="flow-evidence"><summary>量价 · 同类${d.peerBand}${m?`　同向 ${votes(m)}/3　量 ${multiple(m.volumeRatio)}`:''}</summary>${detailCard(r,d)}</details>`
}

export function flowCsv(view,b,rows){
  const head=['合约','观察截止北京','阶段','点位','编号','跟随层','版本','发报北京','发报UTC毫秒','极值UTC毫秒','极值价','收盘价',
    '同类位置','普通行情档','方向读数','同类下界','同类上界','同类历史数','历史同档数','历史同档顺向','历史最近UTC毫秒',
    '季初UTC毫秒','训练最后UTC毫秒','训练根数','15分截止','1小时截止','4小时截止','15分强度','1小时强度','4小时强度',
    '当柱量比','近六柱量比','六柱效率','36柱效率','当前分组','截至处置','已满期','可见次开','可见第六收','已知方向bp','有效提前分钟']
  const body=rows.map(({r,reading:d,band,status,mature,path,hit,lead})=>{
    const h=d?.prior,m=d?.measures
    return [view.quote.id,local(b.closed),tag(r),r.name,r.id,r.follow,r.version,local(r.at),r.at,r.extreme,r.price,r.close,
      d?.peerBand,d?.marketBand,d?.score,h?.low,h?.high,h?.count,h?.inBand,h?.inBandPositive,h?.last,d?.quarter,d?.through,d?.samples,
      m?.closed15,m?.closed60,m?.closed240,m?.move15,m?.move60,m?.move240,m?.volumeRatio,m?.recentVolumeRatio,m?.efficiency6,m?.efficiency36,
      band,status,mature?'是':'否',path?.entry,path?.finish,path?path.move*1e4:null,hit?lead*5:null]
  })
  const cell=x=>'"'+String(x??'').replaceAll('"','""')+'"'
  return '\uFEFF'+[head,...body].map(line=>line.map(cell).join(',')).join('\r\n')+'\r\n'
}

export function showFlow(view,b,states,choice,tabs,priceDetail,refresh){
  const {axis}=choice
  const {from,total,groups,primary}=flowTable(view,b,states,choice)
  const available=[total,...groups.filter(g=>g.items.length||g.name!==cold)]
  const selected=available.find(g=>g.name===choice.band)??total
  const visible=selected.items.filter(s=>choice.result==='up'?s.path?.move>0:choice.result==='down'?s.path && s.path.move<=0:
    choice.result==='miss'?s.mature && !s.hit:choice.result==='open'?!s.mature:true)
  const first=visible[0]
  const high=groups[0],low=groups.at(-2),peer=comparableFlow(high,low)
  const thin=peer.upper<30 || peer.lower<30 || peer.upper<.7*high.n || peer.lower<.7*low.n
  const split=choice.source==='quick'
  const position=(a,b)=>a.n && b.n?signed(100*(a.good/a.n-b.good/b.n),2)+' 个百分点':'样本不足'
  const select=(key,items,text)=>`<label>${text}<select data-flow-filter="${key}" aria-label="${text}">${items.map(([id,t])=>
    `<option value="${id}" ${choice[key]===id?'selected':''}>${t}</option>`).join('')}</select></label>`
  const table=available.map(g=>`<button class="flow-group" data-flow-group="${g.name}" aria-pressed="${g===selected}">
    <span><b>${g.name}</b><small>${g.items.length} 条提示</small>${split?`<small class="flow-turns" title="满期内分型初现条数 / 全部满期">分型 ${g.turn}/${g.n}</small>`:''}</span>
    <span><b>${ratio(g.good,g.n)}</b><small>${g.good} / ${g.n} 顺向</small></span>
    <span class="flow-range"><i style="width:${g.n?g.good*100/g.n:0}%"></i></span>
    <span><b>${basis(g.mean)}</b><small>平均基点</small></span>
    <span><b>${primary?ratio(g.n,total.n):ratio(g.right,g.n)}</b><small>${primary?'满期占比':'原极值确认'}</small></span>
    <span><b>${primary?g.items.length:ratio(g.covered,g.total)}</b><small>${primary?'正式点':g.covered+' / '+g.total+' 覆盖'}</small></span></button>`).join('')
  dialog(`多周期量价 · ${coin(view.quote.id)} · 5 分钟`,`<div class="price-study flow-study">
    ${tabs}
    <div class="flow-filters">${select('source',sources,'阶段')}${select('axis',axes,'观察项')}
      ${select('kind',[['0','全部点型'],['1','一类'],['2','二类'],['4','跟随类二'],['3','三类']],'点型')}
      ${select('side',[['0','双向'],['1','只看买'],['-1','只看卖']],'方向')}
      ${select('range',[['90','近 90 天'],['30','近 30 天'],['chart','仅图内']],'范围')}</div>
    <div class="price-sub">${local(Math.max(from+view.width,view.priceLog.first))} — ${local(b.closed)}　北京时间 · 预热期仍保留</div>
    <div class="flow-overview"><div><small>全组顺向</small><b>${ratio(total.good,total.n)}</b> ${total.good}/${total.n}</div>
      <div><small>${groups[0].name} 减 ${groups.at(-2).name}</small><b>${position(groups[0],groups.at(-2))}</b></div>
      <div><small>${primary?'可见正式点':'全体正式点平均提前'}</small><b>${primary?total.total+' 个':total.total?num(total.ahead,2)+' 分钟':'—'}</b></div></div>
    <p>${guidance[axis]}${axis==='peer'&&!primary&&choice.kind==='4'?'跟随类二在历史前推中曾出现上档低于下档，谨慎解读。':''}</p>
    <div class="flow-groups" aria-label="分组顺向与覆盖">${table}</div>
    <div class="flow-match"><b>同条件比较</b><span>${peer.gap==null?'暂无两端都出现的组':`${high.name} 减 ${low.name}　${signed(peer.gap,2)} 个百分点`}</span>
      <small>可比 ${peer.count} 组 · 两端纳入 ${peer.upper}/${high.n} 和 ${peer.lower}/${low.n}</small></div>
    <p class="flow-warning">${split?'“分型”为满期内分型初现条数。可切换阶段分别核对。':''}${selected.n<30?'当前组满期不足 30 条。':''}${thin?'可比样本较少或缺少对应组，差值容易波动。':''}${primary?'正式与快验分别取数。':'原极值确认与价格顺向分别统计。'}</p>
    <details class="price-notes"><summary>如何分档和计分</summary>
      <p>每季初取本币此前最多两年普通五分钟行情，留满 240 分钟再隔一天。按已收的分钟、5 分、15 分、1 小时和 4 小时价量估计 30 分钟方向。训练需至少 17,280 根。量价与原结构确认独立。</p>
      <p>同类位置用各次历史提示在当时得到的读数，每季开始时按同阶段同类的三等分界线划档。跨过上界记上档，低于下界记下档。同类未满 60 条保留为未分档。即使当前训练已满两年，旧季度的可见历史仍可能更短，档位可能与长历史报告不同。单条卡片的历史同档比例不能当成当笔概率。普通行情参照用多空镜像后的普通时钟分布。</p>
      <p>每档按真实首报的次开到第六收、平价未顺、含撤销，未扣费用。满 48 根且无缺口才进顺向率。明细可在第六根提前看价格。各档不删报，不延时。这里保留预热记录，与其他表只比较已预热阶段的分母可能不同。</p>
      <p>同条件比较只看已满期的样本。按同币、同点类、同买卖方向、同分支、同 UTC 年比较两端顺向率。正式点单列。各组按“两端条数之积 ÷ 条数之和”加权，缺一端的组不参与。任一端可比不足 30 条或不足原档七成时提醒。该差值仅用于复盘，不参与分档。</p>
      <p>提前覆盖以范围内同买卖方向和点型过滤后的全部正式点为分母，未覆盖按 0 分钟计入全体平均。分支或档位显示各自贡献。确认与快验分开，各取其出现时的读数。${esc(view.priceFlow.version)}</p>
    </details>
    <div class="row price-caption"><b>${selected.name} · ${visible.length} 条</b>
      ${select('result',[['all','全部记录'],['up','六根顺向'],['down','六根未顺'],['open','未满期'],...(!primary?[['miss','结构未中']]:[])],'记录')}
      <button class="link" id="flowCsv" ${visible.length?'':'disabled'}>导出明细</button></div>
    ${first?`<small class="flow-selected">所选记录中最新一条 · 发报时可见</small>${detailCard(first.r,first.reading)}`:''}
    <div class="price-cases">${visible.slice(0,30).map(s=>priceDetail(view,s)).join('')||'<div class="empty">范围内暂无相符记录，可切换阶段或点型</div>'}</div>
    ${visible.length>30?'<button class="link" id="flowMore">再看 30 条</button>':''}
    </div>`)
  const body=$('popbody')
  body.querySelectorAll('[data-price-mode]').forEach(el=>el.onclick=()=>refresh({flag:el.dataset.priceMode,band:'全部',result:'all'}))
  body.querySelectorAll('[data-flow-filter]').forEach(el=>el.onchange=()=>{
    const key=el.dataset.flowFilter
    refresh({...(key==='result'?{}:{band:'全部',result:'all'}),[key]:el.value})
  })
  body.querySelectorAll('[data-flow-group]').forEach(el=>el.onclick=()=>refresh({band:el.dataset.flowGroup,result:'all'}))
  $('flowCsv').onclick=()=>download(`${coin(view.quote.id)}-多周期量价-${b.closed}.csv`,new Blob([flowCsv(view,b,visible)],{type:'text/csv;charset=utf-8'}))
  if($('flowMore')){
    let limit=30
    $('flowMore').onclick=()=>{
      body.querySelector('.price-cases').insertAdjacentHTML('beforeend',visible.slice(limit,limit+30).map(s=>priceDetail(view,s)).join(''))
      limit+=30
      if(limit>=visible.length)$('flowMore').remove()
    }
  }
}
