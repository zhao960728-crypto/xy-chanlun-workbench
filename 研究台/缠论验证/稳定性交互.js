const U=Stability,$=id=>document.getElementById(id)
const fmt=(v,k=2)=>!Number.isFinite(v)?'—':v.toLocaleString('zh-CN',{minimumFractionDigits:k,maximumFractionDigits:k})
const n=v=>fmt(v,0),pct=v=>v==null?'—':fmt(v)+'%'
const sn=(v,k=2)=>v==null?'—':(v>0?'+':'')+fmt(v,k)
const delta=(x,k=2)=>`<b class="${x==null||!x?'':x>0?'up':'down'}">${sn(x,k)}</b>`
const date=t=>new Date(t*60000).toISOString().slice(0,10)
const small=s=>'<small>'+s+'</small>'
const cell=(a,b)=>'<b>'+a+'</b>'+small(b)
const fraction=r=>cell(pct(r.p),n(r.y)+' / '+n(r.n))
const name=s=>s.replace('类二','跟随类二')
const colors=['#0b806c','#c76631','#345bb8','#8363a9']
const phaseText=k=>k==='0'?'整五分钟':'偏移 '+k+' 分'
const periods=[['前推','前推 · 2023 起'],['近期','近期 · 116 天'],['长期','长期 · 2021 起']]
const settings={
 venue:['交易所',[['OKX','OKX'],['Binance','币安']]],
 shift:['五分钟起点',[0,1,2,3,4].map(i=>[String(i),phaseText(String(i))])],
 coin:['币种',[[-1,'BTC + ETH'],[0,'BTC'],[1,'ETH']]],
 family:['点类',U.familyList.map(x=>[x,name(x)])],
 side:['方向',[[0,'双向'],[1,'买点'],[-1,'卖点']]],
 regime:['发报前六小时',[[9,'全部行情'],[1,'上行'],[0,'震荡'],[-1,'下行']]],
 period:['分期',periods],
 stage:['信号阶段',[2,0,1,3].map(k=>[k,U.markers[k]])]
}
const def={venue:'OKX',shift:'0',coin:-1,family:'全部',side:0,regime:9,period:'前推',stage:2,subset:'全部'}
const state={...def,tab:0,idx:-1,visible:[true,true,false,true],raw:false,plan:'L逐分'}
const methods={
 Q:['原快验','原始规则，每号与跟随层第一次达到快验条件就报。后续的原极值确认、改价和撤销各自保留。'],
 L逐分:['逐分补报','原快验还未出现，五分钟反向分型已满足试算前提。在下一柱前四个已收分钟里首次同时通过守价、距离、收盘位置和量比检查就补报。否则保留原快验。'],
 R10:['延伸抢先','在原快验之前的首次合格延伸机会，按已成熟的历史估计新增误报风险、方向变化和早十且顺变化。风险较低且后两项为正才抢先。'],
 R10L:['抢先加补报','延伸抢先、逐分补报和原快验同时跟踪，按各自真实时间取同号同跟随层第一报。'],
 EP1L:['相邻验证加补报','延伸抢先还须有同点型、方向、跟随层和同一真实触价分钟的相邻起点证据。没有抢先仍可逐分补报。'],
 SB1:['留足误报额度','按已经兑现的临收覆盖、历史误报和当天未处置的机会，给抢先信号留足一整次失败的余量。额度或排序不足就保留逐分补报和原快验。'],
 A12:['量价判断早晚','延伸机会同时满足两种风险判断，且当前方向读数优于迟五分钟的估计才抢先。临收只在首个机会的实际分钟量价方向为正时补报。'],
 临价:['量价同向补报','只在第一次通过逐分补报时，再核对截至该分钟完整收盘的量价读数。方向为正才补报，其余保留原快验，后续不再试第二次。'],
 双风险:['两种风险都低','在延伸抢先的条件上再要求纯结构的风险估计也在低档。临收按原逐分规则。'],
 早价:['抢先检查价格','在两种风险都低的基础上，再要求预计当刻报比等五分钟更有利。临收仍按原逐分规则。']
}
let info,scope,selected,windows,axisRows,currentMethods
const currentKey=()=>state.venue+state.shift
const venue=()=>state.venue==='OKX'?'OKX':'币安'
const button=(k,v,x)=>`<button class="link" data-change="${k}" data-val="${v}">${x}</button>`
const card=(name,value,s)=>`<div class="card stat"><span>${name}</span><b>${value}</b><small>${s}</small></div>`
const legend=i=>`<i class="dot" style="--c:${colors[i]}"></i>${U.markers[i]}`
function table(titles,rows){
  return `<div class="scroll"><table><thead><tr>${titles.map(x=>'<th>'+x+'</th>').join('')}</tr></thead><tbody>${rows.map(([active,...cols])=>`<tr class="${active?'highlight':''}">${cols.map(s=>'<td>'+s+'</td>').join('')}</tr>`).join('')}</tbody></table></div>`
}
function choose(k,v){
  state[k]=typeof def[k]==='number'?Number(v):v
  render()
}
function controls(){
  const names=[['venue','shift','coin','family','side','regime'],['venue','shift','period','stage','coin','family','side','regime'],['venue','shift','period','subset']][state.tab]
  $('bar').innerHTML=names.map(k=>{
    const [s,opts]=settings[k]
    return `<label class="${k==='period'||k==='subset'?'wide':''}">${s}<select id="${k}">${opts.map(([val,txt])=>`<option value="${val}" ${val===state[k]?'selected':''}>${txt}</option>`).join('')}</select></label>`
  }).join('')+'<button id="reset">重置</button>'
  $('reset').onclick=()=>{Object.assign(state,def,{idx:info.timepoints.length-1,visible:[true,true,false,true],plan:'L逐分',raw:false});$('cluster').value='1';render()}
  document.querySelectorAll('[data-tab]').forEach((x,i)=>x.setAttribute('aria-pressed',state.tab===i))
  ;['trend','byPoint','method'].forEach((id,i)=>$(id).hidden=state.tab!==i)
  const [a,b]=state.tab===0?[info.periods.长期[0],info.periods.近期[1]]:info.periods[state.period]
  $('scope').innerHTML=`<span><b>${venue()} · ${phaseText(state.shift)}</b>　${date(a)} — ${date(b)}（不含结束日） · UTC</span><span>实际发报后次开至 30 分收　|　未计费用及滑点</span>`
}
function render(){
  controls()
  scope=info.streams[currentKey()]
  if(state.tab!==2)selected=U.select(scope,state)
  if(!state.tab)trend()
  else if(state.tab===1)breakdown()
  else compare()
}
function trend(){
  const rows=U.markers.map((k,i)=>['长期','前推','近期'].map(p=>U.count(selected,info.periods[p],i)))
  const first=rows[0]
  $('cards').innerHTML=first.map((r,i)=>card(['长期 · 分型初现','前推 · 分型初现','近期 · 分型初现'][i],pct(r.p),n(r.y)+' / '+n(r.n)+' 条顺向')).join('')+
     card('近期减长期',sn(U.diff(first[2].p,first[0].p)),first[2].n<30?'近期不足 30 条，单位为百分点':'分型初现 · 百分点')
  $('compareHistory').innerHTML=table(['阶段','长期','前推','近期','近期减长期'],rows.map(([l,p,r],i)=>[i===0,legend(i),fraction(l),fraction(p),fraction(r),delta(U.diff(r.p,l.p))]))
  $('trendNote').textContent='长期从 2021 年起，前推从 2023 年起，两者均不含近期。近期从 2026-09-01 起。差值单位为百分点。每段独立留足 240 分钟。'
  windows=U.series(selected,info.timepoints,info.span)
  const candidates=windows.filter(r=>r.b<=info.periods.近期[0]&&r.branch[0].n>=20)
  $('peak').disabled=!candidates.length
  if(candidates.length){
    const r=candidates.reduce((a,b)=>a.branch[0].p>=b.branch[0].p?a:b)
    const next=U.count(selected,[r.b,r.b+info.span],0)
    const pos=windows.indexOf(r)
    $('peak').onclick=()=>{state.visible[0]=true;focusWindow(pos)}
    $('historyNote').innerHTML=`在近期之前、分型初现满 20 条的 ${n(candidates.length)} 窗中，${date(r.b-info.span)} 至 ${date(r.b)} 前最高，<b>${pct(r.branch[0].p)}</b>（${n(r.branch[0].y)}/${n(r.branch[0].n)}）。紧接着的 116 天为 <b>${pct(next.p)}</b>（${n(next.y)}/${n(next.n)}）。这是按原始顺向率事后选出的高点，只用于对照。`
  }else $('historyNote').textContent='此前没有分型初现满 20 条的窗口。'
  $('slider').max=windows.length-1
  if(state.idx<0)state.idx=windows.length-1
  draw()
  rare()
}
function draw(){
  const cur=windows[state.idx]
  const svg=$('spark')
  const mobile=svg.clientWidth<560
  const h=mobile?345:281,w=mobile?610:900
  svg.setAttribute('viewBox','0 0 '+w+' '+h)
  const left=mobile?53:44,right=w-20,ymin=14,ymax=h-36
  const shown=state.visible.map((x,i)=>x?i:null).filter(v=>v!==null)
  $('legend').innerHTML=U.markers.map((x,i)=>`<button data-line="${i}" aria-pressed="${state.visible[i]}" ${shown.length===1&&shown[0]===i?'disabled':''}>${legend(i)}</button>`).join('')
  const good=windows.flatMap(z=>shown.map(k=>z.branch[k]).filter(r=>r.n>=20).map(r=>r.p))
  const min=Math.floor(Math.min(35,...good)/10)*10,max=Math.ceil(Math.max(65,...good)/10)*10
  const y=p=>ymax-(p-min)*(ymax-ymin)/(max-min),x=j=>left+(right-left)*j/(windows.length-1)
  let html=''
  for(let p=min;p<=max;p+=10){
    html+=`<path stroke="${p===50?'#849aaa':'#e3ebef'}" stroke-dasharray="${p===50?'4 4':'0'}" d="M${left} ${y(p)} H${right}"/><text x="${left-8}" y="${y(p)+4}" text-anchor="end">${p}%</text>`
  }
  let last=''
  for(const [j,row] of windows.entries()){
    const year=date(row.b).slice(0,4)
    if(year===last)continue
    last=year
    html+=`<text x="${x(j)}" y="${h-9}" text-anchor="${j===0?'start':'middle'}">${year}</text>`
  }
  for(const k of shown.slice().reverse()){
    let path='',move=true
    windows.forEach((row,j)=>{
      const v=row.branch[k]
      if(v.n<20){move=true;return}
      path+=(move?'M':'L')+x(j).toFixed(2)+' '+y(v.p).toFixed(2)
      move=false
    })
    if(path)html+=`<path fill="none" stroke="${colors[k]}" stroke-width="${k===0?2.7:1.7}" stroke-linejoin="round" stroke-linecap="round" d="${path}"/>`
  }
  html+=`<path stroke="#234258" stroke-width="1.1" stroke-dasharray="3 3" d="M${x(state.idx)} ${ymin} V${ymax}"/>`
  for(const k of shown){
    const r=cur.branch[k]
    if(r.n>=20)html+=`<circle cx="${x(state.idx)}" cy="${y(r.p)}" r="4.6" stroke="white" stroke-width="1.5" fill="${colors[k]}"/>`
  }
  if(!good.length)html+=`<text x="${w/2}" y="${h/2-13}" text-anchor="middle">本组没有满 20 条的窗口</text>`
  svg.innerHTML=html
  svg.onclick=e=>{
    const box=svg.getBoundingClientRect()
    focusWindow(Math.round(((e.clientX-box.left)*w/box.width-left)/(right-left)*(windows.length-1)))
  }
  $('slider').value=state.idx
  $('before').disabled=!state.idx;$('after').disabled=state.idx===windows.length-1
  $('latest').disabled=$('after').disabled
  $('selectedTitle').textContent=date(cur.b-info.span)+' — '+date(cur.b)
  $('selected').innerHTML=cur.branch.map((r,i)=>`<div class="slice"><b>${legend(i)}</b><strong>${pct(r.p)}</strong><small>${n(r.y)} / ${n(r.n)} 条顺向</small><small>${r.n<20?'样本较少':' '}</small></div>`).join('')
  $('selectedHint').textContent='结束日不计。全部快验包含上方两个分支，正式点按另一次实际收盘计价。'
}
function focusWindow(j){state.idx=Math.max(0,Math.min(j,windows.length-1));draw()}
function rare(){
  if(state.family!=='全部'||state.side||state.coin!==-1||state.regime!==9){
    $('cluster').disabled=true
    $('rare').innerHTML='<p class="warnLine">周扰动只复核同所双币、不分点类和行情的原始组。可重置后查看。窄组同时比较的次数更多，不能套用总体尾率。</p>'
    return
  }
  $('cluster').disabled=false
  const z=info.diagnosis[currentKey()+'/'+$('cluster').value]
  $('rare').innerHTML=`<p class="warnLine">按周波动标准化后，最近一窗的分型初现升幅在 ${info.timepoints.length} 窗中排第 <b>${z[1]}</b>。本项固定看最后一窗，不随滑杆变化。</p>`+
    table(['允许挑选的范围','扰动达到此升幅的比例'],['固定本所、本起点和末窗','同一条曲线，任一截止日','两所、五起点、各截止日','再包含反向延伸、正式点'].map((x,j)=>[false,x,pct(z[j+2]*100)]))+
    '<p class="note">保留样本日期、数量及同周关联，将去均值的方向结果按块随机翻转 5,000 次。下方各行允许从更多组中挑最大值。比例越大，寻找高值越容易。属于事后敏感性检验，无法据此预测下一段。</p>'
}
function breakdown(){
  const when=info.periods[state.period],stage=state.stage
  const at=U.count(selected,when,stage),g=U.stageGaps(selected,when,stage)
  $('pointCards').innerHTML=card(U.markers[stage]+' · 顺向',pct(at.p),n(at.y)+' / '+n(at.n)+' 条')+
     card('原极值确认',pct(at.confirmed),stage===3?'正式点不计预判确认':n(at.ok)+' / '+n(at.n)+' 条')+
     card('上档减下档',sn(g.gap),'百分点 · 迟两分等长 '+sn(g.late))+
     card('迟两分等长顺向',pct(at.late),'晚 2 分开盘，至第 32 分收盘')
  $('families').innerHTML=table(['点类','长期','前推','近期','近期减前推'],U.familyList.map(k=>{
    const seq=U.select(scope,{...state,family:k})
    const [x,y,z]=['长期','前推','近期'].map(p=>U.count(seq,info.periods[p],stage))
    return [k===state.family,button('family',k,name(k)),fraction(x),fraction(y),fraction(z),delta(U.diff(z.p,y.p))]
  }))
  $('axisNote').textContent='点类表同时列出三个区间。格内小字是顺向数 / 满期数。量价分层按上方指定的点类和区间重新统计。小组可能只差数条提示。'
  axisRows=[]
  const axisTable=(k,title,note)=>{
    const cells=U.byAxis(selected,when,stage,k)
    const rows=cells.map(row=>{
      axisRows.push([title,row.name,row.n,row.y,row.p,row.confirmed,row.late])
      return [false,row.name,fraction(row),pct(U.ratio(row.n,at.n)),pct(row.confirmed),pct(row.late)]
    }).filter((r,i)=>!r[1].startsWith('未')||cells[i].n)
    return table([title,'顺向','占比','确认率','迟两分'],rows)+'<p class="note">'+note+'</p>'
  }
  $('grading').innerHTML=axisTable('band','同类位置','按本币、同类、同阶段过去的读数划档，满 60 次才分。当前分支、行情的筛选不改变历史档位。')
  $('match').innerHTML=`同类上档本身的顺向率为 <b>${pct(g.top.p)}</b>，下档为 ${pct(g.low.p)}。${Math.min(g.top.n,g.low.n)<30?'至少一档不足 30 条，差值容易受个别结果影响。':'两档信号组成可能不同。分差不能证明当前信号优于同环境的普通收盘。'}`
  const desc=[
    ['votes','多周期同向数','15 分、1 小时、4 小时各自最近四根完整柱的净方向与点位相同记一票。'],
    ['volGroup','当柱量比','本根量除以前 20 根均量。满 1.5 为放量，小于 0.75 为缩量。'],
    ['trendGroup','六柱强弱','六柱净变化除以六次价差绝对值之和，卖点反向。以 ±0.35 区分。'],
    ['regime','发报前六小时','按点位发报当时已见行情。上方已选行情时只在指定的组内保留样本。']
  ]
  $('axes').innerHTML=desc.map(([k,title,note])=>`<section class="box" id="axis-${k}"><h2>${title}</h2>${axisTable(k,'分层',note)}</section>`).join('')
  let j=0
  for(const [k,title] of desc){for(let i=0;i<U.fields[k].length;i++)axisRows[U.fields.band.length+j++][0]=title}
  $('offsets').innerHTML=table(['起点','顺向','迟两分','上档','下档','上减下','迟两分档差'],[0,1,2,3,4].map(s=>{
    const data=U.select(info.streams[state.venue+s],state)
    const all=U.count(data,when,stage)
    const z=U.stageGaps(data,when,stage)
    return [s===+state.shift,button('shift',s,phaseText(String(s))),fraction(all),pct(all.late),fraction(z.top),fraction(z.low),delta(z.gap),delta(z.late)]
  }))
}
const deltaScore=(d,k)=>delta(k===3?d==null?null:d*60:d,k===3?1:3)
const metricText=['顺向率','确认率','覆盖率','平均提前','早十且顺率']
function compare(){
  const t=state,rows=U.comparison(info,currentKey(),t.period,t.subset)
  currentMethods=rows
  const Q=rows[0]
  $('raw').setAttribute('aria-pressed',state.raw)
  $('raw').textContent=state.raw?'看相对差':'看绝对值'
  $('policyTitle').textContent=`原快验 ${n(Q.n)} 条满期，顺向 ${pct(Q.scores[0])}，确认 ${pct(Q.scores[1])}，提前覆盖 ${pct(Q.scores[2])}。正式 ${n(Q.m)} 个，共同正式 ${n(Q.core)} 个。${state.raw?'提前量按分钟。':'率差按百分点，提前差按秒。'}`
  const titles=['首报规则','顺向 / 满期',...(state.raw?['顺向率','确认率','覆盖率','平均早 · 分','早十且顺']:['顺向差','确认差','覆盖差','早差 · 秒','早十且顺差']),'净覆盖','丢原覆盖']
  $('policyTable').innerHTML=table(titles,rows.map(v=>{
    const metrics=state.raw?[...v.scores.slice(0,3).map(pct),fmt(v.scores[3]),n(v.good)]:
      [...v.delta.slice(0,4).map(deltaScore),delta(v.joint,0)]
    return [v.name===t.plan,button('plan',v.name,methods[v.name][0]),n(v.y)+' / '+n(v.n),...metrics,delta(v.more,0),n(v.lost)]
  }))
  const found=rows.find(x=>x.name===t.plan)
  const p=found.name
  $('selectedPlan').textContent=methods[p][0]+' · '+p
  $('planText').textContent=methods[p][1]
  const item=(label,a)=>'<div><small>'+label+'</small><strong>'+a+'</strong></div>'
  $('policyNumbers').innerHTML=item('顺向率',pct(found.scores[0]))+item('原极值确认率',pct(found.scores[1]))+
    item('提前覆盖率',pct(found.scores[2]))+item('抢先 / 临收',n(found.e)+' / '+n(found.l))+
    item('新增 / 丢失覆盖',n(found.added)+' / '+n(found.lost))+item('早十且顺',n(found.good)+' / '+n(found.core))
  const losses=[]
  if(found.delta[0]<0)losses.push('顺向率下降')
  if(found.delta[1]<0)losses.push('原极值确认率下降')
  if(found.more<0)losses.push('覆盖减少')
  if(found.lost)losses.push('丢失了 '+n(found.lost)+' 个原覆盖点')
  if(found.joint<0)losses.push('早十且顺减少')
  $('planGuard').textContent=p==='Q'?'原快验保留为默认。正式点按原确认收盘独立计价。':
    (losses.length?'这组'+losses.join('，')+'。':!found.n?'这组没有满期记录。':'这组的满期顺向率、确认率和提前覆盖没有下降。')+
    (found.e+found.l<30?'满期提前机会不足 30 条。':'')+'还需核对不同年份、所别及收盘起点，不能根据此组切换默认信号。'
  $('planCI').innerHTML=p==='Q'||t.subset!=='全部'?'<div class="empty">区间只对同所双币全体方案相对原快验的变化估计。请选择全体和任一试验方案。</div>':
    table(['指标','变化','下界','上界'],found.ci.map(([d,a,b],j)=>[false,metricText[j]+(j===3?' · 秒':' · 点'),deltaScore(d,j),deltaScore(a,j),deltaScore(b,j)]))
  function line(kind,val,title){
    const opts={...state,[kind]:val}
    const row=U.comparison(info,opts.venue+opts.shift,opts.period,opts.subset).find(x=>x.name===opts.plan)
    return [t[kind]===val,button(kind,val,title),delta(row.delta[0],3),delta(row.delta[1],3),delta(row.more,0),n(row.lost),delta(row.joint,0)]
  }
  const cols=['顺向差','确认差','净覆盖','丢失','早十且顺差']
  $('planPeriods').innerHTML=table(['分期',...cols],periods.map(([k])=>line('period',k,k)))+'<p class="note">差值相对同一时段原快验。前推是长期内的较晚子段。</p>'
  $('planShifts').innerHTML=table(['起点',...cols],['0','1','2','3','4'].map(k=>line('shift',k,k==='0'?'整五分':'+'+k+' 分')))+'<p class="note">两项率差用百分点。其余三项为个数。五行共享行情。</p>'
}
function csv(name,head,rows){
  const mark=[venue(),state.shift]
  const content=[['平台','起点偏移分',...head],...rows.map(x=>[...mark,...x])].map(row=>row.map(v=>'"'+String(v??'').replaceAll('"','""')+'"').join(',')).join('\r\n')
  const link=document.createElement('a')
  link.href=URL.createObjectURL(new Blob(['\ufeff',content],{type:'text/csv;charset=utf-8'}))
  link.download=name+'-'+currentKey()+'.csv';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000)
}
function labels(){
  return ['coin','family','side','regime'].map(k=>settings[k][1].find(([v])=>v===state[k])[1])
}
async function boot(){
  const buf=Uint8Array.from(atob($('binary').textContent),s=>s.charCodeAt(0))
  const raw=await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
  if(globalThis.crypto?.subtle){
    const sha=await crypto.subtle.digest('SHA-256',raw)
    if(Array.from(new Uint8Array(sha),v=>v.toString(16).padStart(2,'0')).join('')!==HASH)throw Error('数据校验失败')
  }
  info=U.decode(JSON.parse(new TextDecoder().decode(raw)))
  settings.subset=['统计分组',info.groups.map(x=>[x,name(x)])]
  $('app').hidden=false
  $('status').hidden=true
  $('bar').onchange=e=>choose(e.target.id,e.target.value)
  document.addEventListener('click',e=>{
    const hit=e.target.closest('button')
    if(!hit)return
    const {tab,change,val,line}=hit.dataset
    if(tab!=null){state.tab=+tab;render()}
    if(change)choose(change,val)
    if(line!=null){state.visible[line]=!state.visible[line];draw()}
  })
  $('windows').onclick=()=>csv('原始116天',['币种','点类','方向','发报前六小时','UTC开始','UTC终点不含','阶段','满期','顺向','顺向率%'],
      windows.flatMap(r=>r.branch.map((v,i)=>[...labels(),date(r.b-info.span),date(r.b),U.markers[i],v.n,v.y,v.p])))
  $('grades').onclick=()=>csv('量价分层',['币种','点类','方向','发报前六小时','分期','阶段','条件','分组','满期','顺向','顺向率%','确认率%','迟两分等长顺向率%'],
     axisRows.map(row=>[...labels(),state.period,U.markers[state.stage],...row]))
  $('methodsCSV').onclick=()=>csv('提前方案',['分期','分组','方案','说明',...info.cells,...info.metrics.map(x=>x+(x==='全体平均早分钟'?'':'%')),
      '净覆盖','新增覆盖','早十且顺净增',...info.metrics.map(x=>x+'差'),...info.metrics.flatMap(x=>[x+'差下界',x+'差上界'])],
    currentMethods.map(x=>[state.period,state.subset,x.name,methods[x.name][0],...x.values,...x.scores,x.more,x.added,x.joint,...x.delta,...x.ci.flatMap(r=>r?r.slice(1):[null,null])]))
  $('raw').onclick=()=>{state.raw=!state.raw;compare()}
  $('before').onclick=()=>focusWindow(state.idx-1)
  $('after').onclick=()=>focusWindow(state.idx+1)
  $('latest').onclick=()=>focusWindow(windows.length-1)
  $('slider').oninput=e=>focusWindow(+e.target.value)
  $('cluster').onchange=rare
  window.addEventListener('resize',()=>{if(!state.tab&&windows)draw()})
  render()
  document.body.dataset.ready='true'
}
boot().catch(e=>{$('app').hidden=true;$('status').hidden=false;$('status').textContent='请用支持离线解压的现代浏览器打开。'+e.message;document.body.dataset.ready='error';console.error(e)})
