const C=CloseData,$=id=>document.getElementById(id)
const fmt=(x,k=2)=>Number.isFinite(x)?x.toLocaleString('zh-CN',{minimumFractionDigits:k,maximumFractionDigits:k}):'—'
const num=x=>fmt(x,0),pair=(a,b)=>num(a)+' / '+num(b)
const sign=(x,k=2)=>!Number.isFinite(x)?'—':(x>0?'+':'')+fmt(x,k)
const hue=x=>!Number.isFinite(x)||!x?'':x>0?'up':'down'
const plus=(x,k=2)=>`<b class="${hue(x)}">${sign(x,k)}</b>`
const pct=x=>x==null?'—':fmt(x)+'%'
const time=t=>new Date(t*60000).toISOString().slice(0,16).replace('T',' ')
const date=t=>time(t).slice(0,10)
const options={
  venue:['交易所',[['OKX','OKX'],['Binance','币安']]],
  c:['币种',[[-1,'BTC + ETH'],[0,'BTC'],[1,'ETH']]],
  period:['分期',[['前推','前推 · 2023 起'],['近期','近期 · 116 天'],['长期','长期 · 2021 起'],['起步','起步 · 2021–22'],...[2021,2022,2023,2024,2025,2026].map(y=>[String(y),y===2026?'2026 · 1–8 月':y+' 年']),['预热','2020 · 预热'],['全库','全库 · 含预热']]],
  shift:['五分钟起点',[0,1,2,3,4].map(k=>[k,k?'偏移 '+k+' 分':'整五分钟'])],
  kind:['点型',[0,1,2,4,3].map(k=>[k,C.kind[k]])],
  side:['买卖方向',[[0,'双向'],[1,'买点'],[-1,'卖点']]],
  plan:['补报方案',[[2,'逐分试报'],[4,'仅余一分钟'],[32,'量价同向']]]
}
const value=(k,v)=>options[k][1].find(x=>String(x[0])===String(v))[1]
const bounds=(v,p)=>['全库','预热'].includes(p)?[Date.UTC(2020,v==='OKX'?0:8,1)/60000,p==='全库'?META.periods.近期[1]:META.periods.起步[0]]:META.periods[p]
const ui={serial:0,view:0,list:[],index:0,page:0,step:0}
const cache=new Map()
function inputs(){
  $('filters').innerHTML=Object.entries(options).map(([k,[name,items]])=>`<label>${name}<select id="${k}">${items.map(([v,s])=>`<option value="${v}">${s}</option>`).join('')}</select></label>`).join('')+'<button id="reset">重置</button>'
  $('filters').onchange=update
  $('reset').onclick=()=>{inputs();ui.view=0;$('focus').value='delta';update()}
}
async function fetchLocal(key){
  const body=Uint8Array.from(atob($(key).textContent),c=>c.charCodeAt(0))
  const bytes=await new Response(new Blob([body]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
  if(globalThis.crypto?.subtle){
    const z=await crypto.subtle.digest('SHA-256',bytes)
    if(Array.from(new Uint8Array(z),v=>v.toString(16).padStart(2,'0')).join('')!==META.frames[key].sign)throw Error('本地数据校验失败')
  }
  const data=C.parse(new TextDecoder().decode(bytes),META)
  if(data.rows.length!==META.frames[key].n)throw Error('记录条数不符')
  return data
}
function read(key){
  if(!cache.has(key))cache.set(key,fetchLocal(key))
  return cache.get(key)
}
async function update(){
  const token=++ui.serial
  const s={}
  for(const k in options)s[k]=['period','venue'].includes(k)?$(k).value:+$(k).value
  s.bounds=bounds(s.venue,s.period)
  const [a,b]=s.bounds
  $('status').hidden=false
  $('status').textContent='正在读入本地试算记录…'
  $('overview').hidden=$('replay').hidden=true
  document.body.dataset.ready='loading'
  try{
    const all=await Promise.all([0,1,2,3,4].map(i=>read(s.venue+i)))
    if(token!==ui.serial)return
    const source=all[s.shift],study=C.collect(source,s)
    Object.assign(ui,{s,all,source,study})
    $('scope').innerHTML=`<span><b>${date(a)} — ${date(b)}</b>（不含结束日） · UTC · ${value('venue',s.venue)} · ${value('c',s.c)} · ${num(study.m)} 个正式点</span><span>${['全库','预热'].includes(s.period)?'包含 2020 预热期，只供追溯　|　':'实际发报后次开至第 30 分钟收盘　|　'}未计费用及滑点</span>`
    $('search').value=''
    render()
    $('status').hidden=true
    openView(ui.view)
    document.body.dataset.ready='true'
  }catch(e){
    $('status').textContent='请使用支持离线解压的现代浏览器打开。'+e.message
    document.body.dataset.ready='error';console.error(e)
  }
}
function table(head,rows){
  return `<div class="scroll"><table><thead><tr>${head.map(x=>'<th>'+x+'</th>').join('')}</tr></thead><tbody>${rows.map(([key,active,...cells])=>`<tr ${key?'data-go="'+key+'"':''} class="${active?'active':''}">${cells.map((v,j)=>'<td>'+(j||!key?v:`<button class="link">${v}</button>`)+'</td>').join('')}</tr>`).join('')}</tbody></table></div>`
}
const card=(name,a,b)=>`<div class="stat card"><span>${name}</span><b>${a}</b><small>${b}</small></div>`
const fraction=(v,n)=>`<strong>${pct(C.ratio(v,n))}</strong><small>${pair(v,n)}</small>`
function render(){
  const {s,study:r,source,all}=ui
  const {old:q,trial:l,added:e,m}=r
  $('stats').innerHTML=card('含补报 · 顺向率',pct(l.p),'原快验 '+pct(q.p)+' · '+sign(r.price,3)+' 个百分点')+
    card('原极值确认率',pct(l.confirm),'原快验 '+pct(q.confirm)+' · '+sign(r.confirm,3)+' 个百分点')+
    card('正式点提前覆盖',pct(l.cover),'原快验 '+pct(q.cover)+' · 净增 '+sign(r.gained-r.lost,0)+' 个')+
    card('全体正式点平均早',l.lead==null?'—':fmt(l.lead)+' 分钟','原快验 '+fmt(q.lead)+' 分 · 变化 '+sign(r.ahead==null?null:r.ahead*60,1)+' 秒')
  const plans=[['原快验',q],['含补报',l],['仅补报',e]]
  $('effect').innerHTML=table(['首报','顺向','确认','覆盖贡献','迟两分','迟五分'],plans.map(([label,v],i)=>[null,i===1,label,fraction(v.good,v.n),fraction(v.ok,v.n),fraction(v.early.length,m),pct(v.late),pct(v.later)]))
  const key=[s.venue,s.shift,s.period,({2:'L逐分',4:'L4',32:'临价'})[s.plan]].join('.')
  const band=META.ci[key],late=META.lateCI[key]
  let message='当前筛选未单独估计周区间。小组的顺向率可能随几次发报明显改变。'
  if(band&&s.c===-1&&!s.side&&!s.kind){
    if(Math.abs(band[0]-r.price)>.000002)throw Error('时钟分母与周区间不一致')
    message=`顺向率变化的周重抽 95% 区间为 <b>${sign(band[1],3)} 至 ${sign(band[2],3)}</b> 个百分点。${band[1]<=0&&band[2]>=0?'区间包含零，不能确认有稳定改善。':'仅描述该时段，不能保证重复。'}`
    if(late){
      if(Math.abs(late[0]-l.later+q.later)>.000002)throw Error('迟五分的分母与周区间不一致')
      message+=`迟五分时差 ${sign(late[0],3)} 个百分点，95% 区间为 ${sign(late[1],3)} 至 ${sign(late[2],3)}。`
    }
  }
  $('ci').innerHTML=message
  $('gain').innerHTML=`<div><small>补到正式 · 丢失原覆盖</small><strong>${num(r.gained)} 个 · ${num(r.lost)} 个</strong></div><div><small>早至少 10 分且顺向</small><strong>${num(q.joint)} → ${num(l.joint)}</strong></div>`
  $('tip').textContent=(s.plan===32?'首次逐分机会的量价读数为正才补报，未满足时继续等原快验。':'仅补报只计实际补报，变价或撤销也计入。')+(e.n<30?'补报满期不足 30 条。':'')+'两种延迟取价都保持 30 分钟，分别在第 32、35 分钟收盘。'
  $('ladder').innerHTML=table(['至少早','原快验','含补报','覆盖净增','早且顺净增'],q.totals.map(([k,n,core,up],i)=>{
    const b=l.totals[i]
    return [null,k===10,k+' 分',num(n),num(b[1]),plus(b[1]-n,0),plus(b[3]-up,0)]
  }))
  $('ladderNote').textContent=`覆盖按 ${num(m)} 个正式点。早且顺按前后各留满 240 分钟的 ${num(r.core)} 个正式点。每行累计，同一列各档不能相加。`
  function matrix(target,k,long=false){
    const opts=k==='period'?[options.period[1][0],options.period[1][3],...options.period[1].slice(4,-2),options.period[1][1],options.period[1][2],...options.period[1].slice(-2)]:options[k][1]
    const data=opts.map(([v,label])=>{
      const row=C.collect(k==='shift'?all[v]:source,k==='period'?{...s,bounds:bounds(s.venue,v)}:{...s,[k]:v},true)
      return [k+'/'+v,s[k]===v,label,pair(row.added.good,row.added.n),pct(row.old.p),pct(row.trial.p),plus(row.price,3),
        plus(row.cover),...(long?[plus(row.confirm,3),plus(row.ahead==null?null:row.ahead*60,1),plus(row.joint,0)]:[])]
    })
    $(target).innerHTML=table([options[k][0],'补报顺向','原顺向率','新顺向率','顺向差','覆盖差',...(long?['确认差','平均早差 · 秒','早十且顺差']:[])],data)
  }
  matrix('byKind','kind');matrix('byShift','shift');matrix('byPeriod','period',true)
  $('byKind').innerHTML+='<p class="note">补报列为顺向数 / 满期补报数。新顺向率计入全部试验首报，顺向差和覆盖差均为百分点。</p>'
  $('byShift').innerHTML+='<p class="note">每种起点都重建五分钟结构和实际首报。各行有重叠，不可相加。差值单位为百分点。</p>'
  $('byPeriod').innerHTML+='<p class="note">率差为百分点，早十且顺差为个数。集中的短时异动可能在多个市场同时出现，各段分开留窗。2026 年 1–8 月计入前推，9 月起单列。</p>'
  $('playBtn').disabled=!e.n;$('playBtn').textContent=e.n?'查看 '+num(e.n)+' 条补报':'本组无补报'
  heatmap()
}
function heatmap(){
  const {s,study:r}=ui
  const k=$('focus').value
  const seq=k==='formal'?r.formal.filter(v=>v.t<=s.bounds[1]-240):
    k==='turn'||k==='ext'?r.old.ready.filter(v=>!!(v.mode&16)===(k==='ext')):
    k==='old'?r.old.ready:k==='extra'?r.added.ready:r.trial.ready
  const difference=k==='delta',ref=difference?C.grid(r.old.ready):null
  const figures=C.grid(seq).map((x,i)=>ref?C.delta(x,ref[i]):x)
  if(figures[0]==null){
    $('heat').innerHTML='<div class="empty">当前筛选没有足够的满期记录。</div>';$('headNote').innerText='';return
  }
  const low=Math.min(...figures),high=Math.max(...figures)
  const center=difference?0:50,limit=Math.max(Math.abs(low-center),Math.abs(high-center),.01)
  $('headNote').textContent=difference?
    `满期为 ${num(seq.length)} / ${num(r.old.n)} 条。55 个组合中顺向率差为正 ${figures.filter(v=>v>0).length} 次，范围 ${sign(low,3)} 至 ${sign(high,3)} 个百分点。`:
    `共 ${num(seq.length)} 条。55 个组合的顺向率在 ${pct(low)} 至 ${pct(high)} 之间。${pct(C.ratio(C.sum(seq,x=>Array.from({length:54},(_,j)=>C.win(x,j+1)).some(v=>v!==C.win(x,0))),seq.length))} 的记录有过方向变化。`
  const rows=[0,1,2,4,5].map((start,j)=>{
    const body=figures.slice(j*11,j*11+11).map((v,i)=>{
      const b=v-center,alpha=.04+.18*Math.abs(b)/limit
      return `<td class="${!j&&i===5?'focus':''}" title="起价 +${start} 分，终点 +${i+25} 分" style="background:rgba(${b>0?'8,137,108':b<0?'190,74,33':'150,162,182'},${alpha})">${difference?sign(v,3):pct(v)}</td>`
    }).join('')
    return `<tr><td>+${start} 分开</td>${body}</tr>`
  }).join('')
  $('heat').innerHTML=`<div class="scroll"><table><thead><tr><th>起价 / 终点</th>${Array.from({length:11},(_,i)=>'<th>+'+(i+25)+' 分收</th>').join('')}</tr></thead><tbody>${rows}</tbody></table></div>`
}
function openView(i){
  ui.view=i
  $('overviewBtn').setAttribute('aria-pressed',i===0);$('casesBtn').setAttribute('aria-pressed',i===1)
  if(!$('status').hidden)return
  $('overview').hidden=!!i;$('replay').hidden=!i
  if(i)search()
}
function search(){
  const query=$('search').value.trim().toLowerCase()
  ui.list=ui.study.added.ready.filter(r=>!query||[time(r.t),C.id(r),C.type(r)].join(' ').toLowerCase().includes(query)).reverse()
  $('csv').disabled=$('random').disabled=!ui.list.length
  jump(0)
}
const size=18
function jump(n){ui.index=n;ui.page=Math.floor(n/size);drawList();showCase()}
function drawList(){
  const base=ui.page*size,x=ui.list
  $('prev').disabled=base<=0;$('next').disabled=base+size>=x.length
  $('count').textContent=x.length?`${num(base+1)}–${num(Math.min(base+size,x.length))} / ${num(x.length)}`:'没有记录'
  $('cases').innerHTML=x.slice(base,base+size).map((r,j)=>`<button data-index="${base+j}" class="${base+j===ui.index?'active':''}"><span>${time(r.t)}</span><b>${C.coin(r)} · ${C.type(r)}</b></button>`).join('')
}
function showCase(){
  const r=ui.list[ui.index]
  if(!r){$('reading').innerHTML='<div class="empty">没有符合条件的补报。可更换时段、点型或搜索内容。</div>';return}
  const v=ui.source.examples[C.key(r)]
  const d=v.flow
  const flow=d?`<div class="direction" data-included="${Number(!!(r.mode&32))}">
    <div><b>量价同向 · ${d.score==null?'训练不足':d.score>0?'入选':'未入选'}</b>　实际起点 +${d.shift} 分　方向读数 ${plus(d.score,6)}</div>
    <div>五分钟训练 ${num(d.samples)} 根${d.samples?' · '+time(d.first/60000)+' 至 '+time(d.last/60000):''}　UTC</div>
    ${d.t15?`<div>已收方向强度　${[15,60,240].map(k=>k+' 分 '+sign(d['m'+k],3)+'（'+time(d['t'+k]/60000).slice(-5)+'）').join('　')}</div>
      <div>完整五分钟量比 ${fmt(d.volume)}×　半小时量比 ${fmt(d.recent)}×　三小时方向效率 ${sign(d.slow,3)}</div>`:''}
    </div>`:'<p class="note">该条仅在第四分钟方案触发，未在本分钟另作量价同向判断。</p>'
  const cell=(name,x)=>`<div><small>${name}</small><b>${x}</b></div>`
  $('reading').innerHTML=`<div class="row"><h2>${C.coin(r)} · ${C.type(r)}　v${r.version}</h2><span class="badge">${time(r.t)} UTC</span></div>
    <p class="note">主钟 ${time(r.t-r.used)}　·　距下次主收盘 ${5-r.used} 分钟　·　极值柱始于 ${time(r.extreme)}　${fmt(r.price/100)}</p>
    <div id="meterLine">${cell('发报收盘',fmt((v.offset+v.bars[5][3])/100))}${cell('已收分钟',r.used+' / 5')}${cell('距原极值',fmt(r.distance/1e5)+' ATR')}${cell('边界余量',fmt(r.margin/1e5)+' ATR')}${cell('同段量比',fmt(r.vol/1e5)+'×')}</div>
    ${flow}
    <div class="row space"><strong id="label"></strong><small>发报前 5 分至发报后 35 分</small></div>
    <svg id="bars" class="chart" viewBox="0 0 750 306" role="img" aria-label="截至所选分钟的 K 线和成交量"></svg>
    <p class="mini" id="lastBar"></p>
    <div id="walk"><button id="back" aria-label="退一分钟">−1</button><input type="range" aria-label="信号后推进分钟数" id="run" min="0" max="35" step="1"><button id="more" aria-label="进一分钟">+1</button>
    <button data-minute="0">发报</button><button data-minute="${5-r.used}">下一主钟</button><button data-minute="30">30 分</button><button data-minute="35">35 分</button><button data-minute="240">满期</button></div>
    <div id="result"></div><p class="note">${C.id(r)}　·　跟随层 ${r.follow}<br>标准尾柱 ${fmt(v.low)} – ${fmt(v.high)}，ATR14 为 ${fmt(v.atr,4)}。试报时只用已经收盘的分钟，处置和价格到达才显示。</p>`
  $('back').onclick=()=>step(ui.step===240?35:ui.step-1)
  $('more').onclick=()=>step(ui.step+1)
  $('run').oninput=e=>step(+e.target.value)
  $('walk').querySelectorAll('[data-minute]').forEach(b=>b.onclick=()=>step(+b.dataset.minute))
  step(0)
}
function step(step){
  const r=ui.list[ui.index]
  if(!r)return
  ui.step=Math.max(0,step===240?240:Math.min(35,step))
  const elapsed=ui.step,n=Math.min(35,elapsed)
  $('run').value=n;$('back').disabled=!elapsed;$('more').disabled=n===35
  $('label').textContent=`${time(r.t+elapsed)}　·　${elapsed===240?'已满期，图停在 +35 分':elapsed?'发报后 '+elapsed+' 分钟':'刚发报'}`
  const v=ui.source.examples[C.key(r)]
  const candles=v.bars.slice(0,n+6)
  const high=Math.max(...candles.map(v=>v[1])),low=Math.min(...candles.map(v=>v[2])),spread=Math.max(1,high-low)
  const scale=p=>209-(p-low)*185/spread,x=j=>89+16*j
  const peak=Math.max(1e-20,...v.vol.slice(0,n+6))
  let img=''
  img+=`<text x="72" y="250" text-anchor="end">量</text><path stroke="#dde6eb" d="M79 268 H742"/>`
  img+=`<rect fill="#f9edd7" opacity=".63" x="${x(6-r.used)-8}" width="${16*r.used}" y="12" height="256"/>`
  for(let j=0;j<5;j++){
    const y=scale(low+spread*j/4)
    img+=`<path stroke="#e3ebee" d="M79 ${y} H742"/><text text-anchor="end" x="74" y="${y+4}">${fmt((low+v.offset+spread*j/4)/100)}</text>`
  }
  for(const m of [-5,0,5,10,15,20,25,30,35]){
    img+=`<text x="${x(m+5)}" y="292" text-anchor="middle">${m?sign(m,0):'发报'}</text>`
    if(m===0||m===30)img+=`<path stroke="${m?'#be7d37':'#4262aa'}" stroke-dasharray="4 4" d="M${x(m+5)} 12 V268"/>`
  }
  if(n>0){
    const y=scale(r.start-v.offset)
    img+=`<path d="M${x(6)-5} ${y} H${x(5+n)+8}" stroke="#4263a8" stroke-dasharray="4 3"/>`
  }
  candles.forEach(([o,h,l,c],i)=>{
    const color=o<c?'#087c73':o>c?'#b53e32':'#6c7b8d'
    const height=v.vol[i]/peak*46
    img+=`<g><title>${time(r.t+i-5)} 收盘 · 开高低收 ${[o,h,l,c].map(a=>fmt((a+v.offset)/100)).join(' / ')} · 量 ${fmt(v.vol[i],4)}</title>
      <rect x="${x(i)-5}" width="10" height="${height}" y="${268-height}" fill="${color}" opacity=".7"/>
      <path d="M${x(i)} ${scale(h)} V${scale(l)}" stroke="${color}" stroke-width="1.5"/><rect x="${x(i)-5}" y="${scale(Math.max(o,c))}" width="10" height="${Math.max(1.4,Math.abs(scale(o)-scale(c)))}" fill="${color}"/></g>`
  })
  $('bars').innerHTML=img
  $('lastBar').textContent=`淡黄区域是试报已收的 ${r.used} 分钟，量 ${fmt(v.vol.slice(6-r.used,6).reduce((a,b)=>a+b,0))}，前 20 桶同期均量 ${fmt(v.base)}。图末分钟开高低收 ${candles.at(-1).map(p=>fmt((p+v.offset)/100)).join(' / ')}，量 ${fmt(v.vol[n+5])}。`
  const reveal=r.lead>0&&elapsed>=r.lead
  const status=reveal?['待定','原极值确认','撤销','极值变更'][r.status]+' · +'+r.lead+' 分':elapsed>=240?'满期未中':'待确认'
  const pair=(name,s)=>`<div><small>${name}</small><b>${s}</b></div>`
  const move=n?(candles.at(-1)[3]+v.offset-r.start)*Math.sign(r.k)*10000/r.start:null
  $('result').innerHTML=pair('结构处置',status)+pair('实际次开',n?fmt(r.start/100):'待下一分收盘')+pair('当前有向价差 · 基点',n?plus(move):'—')+
    pair('第 30 分钟收盘',n>=30?fmt(r.end/100):'尚未到达')+pair('30 分钟方向',n>=30?(C.win(r)?'顺向':'未顺向'):'尚未到达')+
    pair('迟两分等长',n>=32?(C.win(r,29)?'顺向':'未顺向'):'尚未到达')+
    pair('迟五分等长',n>=35?(C.win(r,54)?'顺向':'未顺向'):'尚未到达')
}
function download(){
  const {s,list}=ui
  const head=['平台','偏移分','补报方案','币','编号','点型','跟随层','版本','极值UTC毫秒','极值价','发报UTC毫秒','主钟UTC毫秒','发报收盘','已收分钟','同长度量比','距极值ATR','边界余量ATR','处置','处置UTC毫秒','命中提前分钟','次开','第30分收','30分顺向','迟两分等长顺向']
  head.push('迟五分等长顺向','量价同向入选','实际起点分','方向读数','训练条数','训练首条UTC毫秒','训练末条UTC毫秒','15分强度','60分强度','240分强度','五分钟量比','半小时量比','三小时效率')
  const data=list.map(r=>{
    const e=ui.source.examples[C.key(r)],d=e.flow
    return [s.venue,s.shift,value('plan',s.plan),C.coin(r),C.id(r),C.type(r),r.follow,r.version,r.extreme*60000,r.price/100,
      r.t*60000,(r.t-r.used)*60000,(e.offset+e.bars[5][3])/100,r.used,r.vol/1e5,r.distance/1e5,r.margin/1e5,['未中','原极值确认','撤销','极值变更'][r.status],
      r.lead?(r.t+r.lead)*60000:'',r.status===1?r.lead:'',r.start/100,r.end/100,C.win(r),C.win(r,29),C.win(r,54),
      d?Number(!!(r.mode&32)):'',...[d?.shift,d?.score,d?.samples,d?.first,d?.last,d?.m15,d?.m60,d?.m240,d?.volume,d?.recent,d?.slow].map(x=>x??'')]
  })
  const text=[head,...data].map(a=>a.map(v=>'"'+v+'"').join(',')).join('\r\n')
  const link=document.createElement('a')
  link.download=`临收复盘-${s.venue}-${s.shift}-${s.period}-${value('plan',s.plan)}.csv`
  link.href=URL.createObjectURL(new Blob(['\ufeff',text],{type:'text/csv;charset=utf-8'}))
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000)
}
inputs()
$('focus').onchange=heatmap
$('overviewBtn').onclick=()=>openView(0)
$('casesBtn').onclick=$('playBtn').onclick=()=>{openView(1);window.scrollTo(0,0)}
$('overview').onclick=e=>{
  const go=e.target.closest('[data-go]')?.dataset.go
  if(!go)return
  const [k,v]=go.split('/')
  $(k).value=v;update();window.scrollTo(0,0)
}
$('search').oninput=search
$('prev').onclick=()=>{ui.page--;drawList()}
$('next').onclick=()=>{ui.page++;drawList()}
$('cases').onclick=e=>{const b=e.target.closest('[data-index]');if(b)jump(+b.dataset.index)}
$('random').onclick=()=>jump(Math.floor(Math.random()*ui.list.length))
$('csv').onclick=download
document.addEventListener('keydown',e=>{
  if(!ui.view||!ui.list.length||e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,select,summary'))return
  if(!['ArrowRight','ArrowLeft'].includes(e.key))return
  e.preventDefault();$(e.key==='ArrowLeft'?'back':'more').click()
})
update()
