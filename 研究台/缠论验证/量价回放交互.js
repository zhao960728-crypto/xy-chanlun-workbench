const $=key=>document.getElementById(key)
const F=(q,k=2)=>!Number.isFinite(q)?'—':q.toLocaleString('zh-CN',{minimumFractionDigits:k,maximumFractionDigits:k})
const signed=(q,k=2)=>!Number.isFinite(q)?'—':(q>0?'+':'')+F(Math.abs(q)<.5*10**-k?0:q,k)
const N=x=>F(x,0)
const rate=(g,n)=>n?F(g/n*100)+'%':'—'
const fraction=(g,n)=>N(g)+' / '+N(n)
const pp=g=>Number.isFinite(g)?signed(g)+' 个百分点':'—'
const tone=x=>!Number.isFinite(x)?'':x>0?'up':x<0?'down':''
const time=t=>Number.isFinite(t)?new Date(t*60000).toISOString().slice(0,16).replace('T',' '):'—'
const day=t=>time(t).slice(0,10)
const field=(n,d=100000,k=2)=>n==null?'—':F(n/d,k)
const btn=(label,action)=>`<button class="link" data-go="${action}">${label}</button>`
const opts=(data,active)=>data.map(([value,title])=>`<option value="${value}" ${String(active)===String(value)?'selected':''}>${title}</option>`).join('')
const items={
  venue:['交易所',[['OKX','OKX'],['Binance','币安']]],
  coin:['币种',[[-1,'BTC + ETH'],[0,'BTC'],[1,'ETH']]],
  period:['历史分期',[['前推','前推 · 2023 起'],['近期','近期 · 116 天'],['长期','长期 · 2021 起'],['自选','自选时段'],['起步','起步 · 2021–22'],...[2021,2022,2023,2024,2025,2026].map(x=>[x,x===2026?'2026 · 至 8 月':String(x)])]],
  shift:['五分起点',[0,1,2,3,4].map(n=>[n,n?'偏移 '+n+' 分':'整五分钟'])],
  stage:['信号阶段',[['quick','全部快验'],['turn','分型初现'],['ext','反向延伸'],['formal','正式确认']]],
  kind:['点型',Replay.families.map((s,i)=>[i,s])],
  side:['方向',[[0,'双向'],[1,'买点'],[-1,'卖点']]],
  regime:['前 6 小时',[['all','全部行情'],[1,'上行'],[0,'震荡'],[-1,'下行'],[2,'未预热']]],
  axis:['观察项',[['band','同类位置'],['votes','多周期共振'],['volGroup','当柱量比'],['trendGroup','六柱强弱'],['market','普通行情档'],['positive','上档再分正负']]]
}
const textOf=(field,value)=>items[field][1].find(([id])=>String(id)===String(value))?.[1]??'—'
const rules={
  positive:'只在同类上档内将方向值大于零的单列。该子组可能很小，不能将子组顺向率当成全部提示的结果。',
  band:'同一币种、同类、同阶段的历史方向读数按三等分界线划档，上档也可能低于 50%。',
  votes:'15 分钟、1 小时、4 小时各看最近四根完整柱的净变动。与信号一致计一票，票多未必更好。',
  volGroup:'当柱量除以前 20 柱均量。达到 1.5 倍为放量，低于 0.75 倍为缩量。量为零的基准不判档。',
  trendGroup:'六柱有向净变动除以六次变动绝对值之和。达到 +0.35 或降至 −0.35 划入对应强档。',
  market:'用此前普通五分钟行情作方向参照。买卖方向已换算，各档数量可能相差很大。'
}
const CACHE=new Map()
const state={screen:'overview',token:0,band:-1,page:0,step:0,custom:INDEX.intervals.近期.slice()}
function pickDates(a,b){
  if(!Number.isFinite(a+b)||a<INDEX.start||a>=b||b>INDEX.end){
    $('dateHint').textContent='开始日应早于结束日，范围在 2021-01-01 至 2026-12-26 之间。原结果保持不变。'
    $('dateHint').className='warn'
    return
  }
  state.custom=[a,b]
  $('period').value='自选'
  refresh()
}
async function read(slot,what){
  const text=$(slot+'-'+what).textContent
  const binary=atob(text)
  const bytes=new Uint8Array(binary.length)
  for(let i=0;i<bytes.length;i++)bytes[i]=binary.charCodeAt(i)
  const reader=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))
  const raw=new Uint8Array(await new Response(reader).arrayBuffer())
  if(globalThis.crypto?.subtle){
    const hash=await crypto.subtle.digest('SHA-256',raw)
    const code=[...new Uint8Array(hash)].map(i=>i.toString(16).padStart(2,'0')).join('')
    if(code!==INDEX.slots[slot][what])throw Error('数据校验失败')
  }
  return Replay[what==='meta'?'metadata':'bars'](raw,slot,INDEX)
}
function cache(key,part){
  const slot=key+part
  if(!CACHE.has(slot))CACHE.set(slot,read(key,part))
  return CACHE.get(slot)
}
function setup(){
  $('filters').innerHTML=Object.entries(items).map(([id,[title,values]])=>`<label>${title}<select id="${id}">${opts(values,values[0][0])}</select></label>`).join('')+'<button id="reset">重置</button>'
  $('reset').onclick=()=>{setup();state.screen='overview';refresh()}
  $('filters').onchange=refresh
}
function failure(error){
  $('status').hidden=false
  $('status').textContent='本页需要支持本地解压的现代浏览器，请用 Edge 或 Chrome 打开。'+error.message
  console.error(error)
}
function selection(){
  const params=Object.fromEntries(Object.keys(items).map(k=>[k,$(k).value]))
  for(const k of ['coin','shift','kind','side'])params[k]=Number(params[k])
  const [a,b]=params.period==='自选'?state.custom:INDEX.intervals[params.period]
  return {...params,a,b}
}
function change(key,v){
  $(key).value=String(v)
  refresh()
}
async function refresh(){
  const token=++state.token
  const s=selection(),slot=s.venue+s.shift
  $('custom').hidden=s.period!=='自选'
  if(s.period==='自选'){
    $('startDate').value=day(s.a);$('endDate').value=day(s.b)
    $('dateHint').className=''
    $('dateHint').textContent='当前区间 '+Math.round((s.b-s.a)/1440)+' 天，末端另留 240 分钟。'
    $('previousWindow').disabled=2*s.a-s.b<INDEX.start
  }
  document.body.dataset.ready='loading'
  $('status').hidden=false
  $('status').textContent='正在核对历史时点和价格…'
  $('overview').hidden=$('replay').hidden=true
  try{
    const [prices,...all]=await Promise.all([cache(slot,'bars'),...[0,1,2,3,4].map(j=>cache(s.venue+j,'meta'))])
    if(token!==state.token)return
    const rows=all[s.shift]
    const result=Replay.aggregate(rows,s)
    Object.assign(state,{s,all,rows,prices,result,band:-1,step:0,page:0})
    $('scope').innerHTML=`<span><b>${day(s.a)} — ${day(s.b)}</b>（不含结束日） · UTC · ${textOf('venue',s.venue)} · ${textOf('coin',s.coin)} · ${textOf('stage',s.stage)} · ${N(result.base.n)} 条满期</span><span>末端留足 240 分钟　|　历史研究 · 未计费用和滑点</span>`
    $('band').innerHTML=opts([[-1,'全部档位'],...Replay.groups[s.axis].map((n,i)=>[i,n])],-1)
    $('outcome').innerHTML=opts([['all','全部满期'],['up','事后 · 顺向'],['down','事后 · 未顺'],...(result.primary?[]:[['miss','事后 · 未确认'],['early','事后 · 早 10 分且顺']])],'all')
    $('find').value=''
    overview()
    $('status').hidden=true
    switchView(state.screen)
    document.body.dataset.ready='true'
  }catch(e){failure(e)}
}
function switchView(name){
  state.screen=name
  document.querySelectorAll('nav button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.view===name))
  if(!state.result||!$('status').hidden)return
  $('overview').hidden=name!=='overview';$('replay').hidden=name!=='replay'
  if(name==='replay')filterRows()
}
function table(headers,rows){
  return `<div class="scroll"><table><thead><tr>${headers.map(h=>`<th>${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(([act,on,...vals])=>`<tr class="${on?'active':''}" data-go="${act}">${vals.map((v,i)=>`<td>${i?v:btn(v,act)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
const meter=(g,n)=>n?`<span class="value">${rate(g,n)}</span><span class="meter"><i style="width:${100*g/n}%"></i></span>`:'—'
const card=(label,value,desc)=>`<div class="card stat"><span>${label}</span><b>${value}</b><small>${desc}</small></div>`
const gapCell=g=>`<b class="${tone(g)}">${signed(g)}</b>`
function summary(r){
  return [N(r.base.n),meter(r.base.good,r.base.n),gapCell(r.gap),gapCell(r.comp.gap)]
}
function overview(){
  const {s,rows,all,result:r}=state
  const {base:d,primary,comp,split}=r,hi=split[0],lo=split.at(-2)
  const first=card('30 分钟顺向率',rate(d.good,d.n),fraction(d.good,d.n)+' · '+(primary?'正式':'快验')+'满期')
  $('stats').innerHTML=first+(primary?
    card('正式点总数',N(d.count),N(d.count-d.n)+' 条尚未满期')+
    card('段内已有快验覆盖',rate(d.cov,d.count),fraction(d.cov,d.count)+' 个正式点')+
    card('极值收盘至确认',d.count?F(d.lag)+' 分钟':'—','本组正式点平均滞后'):
    card('原极值确认率',rate(d.hit,d.n),fraction(d.hit,d.n)+' · 结构命中')+
    card('提前覆盖贡献',rate(d.cov,r.den),fraction(d.cov,r.den)+' · 全体均早 '+F(d.ahead)+' 分')+
    card('早 10 分且顺',rate(d.early,r.core),fraction(d.early,r.core)+' · 共同正式'))
  $('groupTitle').textContent=textOf('axis',s.axis)+' · 30 分钟'
  const ext=s.stage==='quick'
  const head=['分组','满期','顺向率','平均基点',...(ext?['分型']:[]),primary?'已被覆盖':'确认率']
  $('bandTable').innerHTML=table(head,[d,...split].map((g,i)=>['group/'+(i-1),!i,g.name,N(g.n),meter(g.good,g.n),signed(g.mean),
    ...(ext?[N(g.turn)]:[]),primary?rate(g.cov,g.count):rate(g.hit,g.n)]))
  $('compare').innerHTML=`<div><small>${hi.name} 减 ${lo.name}</small><strong class="${tone(r.gap)}">${pp(r.gap)}</strong><small>两端满期 ${N(hi.n)} / ${N(lo.n)}</small></div>
    <div><small>同条件差 · ${comp.groups} 组</small><strong class="${tone(comp.gap)}">${pp(comp.gap)}</strong><small>可比 ${fraction(comp.up,hi.n)} 和 ${fraction(comp.down,lo.n)}</small></div>`
  const thin=comp.up<30 || comp.down<30 || comp.up<.7*hi.n || comp.down<.7*lo.n
  $('warning').textContent=rules[s.axis]+(ext?'“分型”为满期中分型初现的条数。':'')+(thin?'可比样本偏少或条件不齐。':'')+(s.kind===4&&!primary?'跟随类二的相对强弱跨所不稳定。':'')
  drawCurve()
  const columns=['满期','顺向率','两端差','同条件差']
  const compare=(key,v)=>Replay.aggregate(key==='shift'?all[v]:rows,key==='period'?{...s,a:INDEX.intervals[v][0],b:INDEX.intervals[v][1]}:{...s,[key]:v})
  $('timing').hidden=primary
  $('pace').innerHTML=primary?'':table(['首报分支','满期','5 分内确认','10 分内确认','30 分内确认','240 分内确认','5 分内顺向','较慢确认顺向','未中顺向'],
    items.stage[1].slice(0,3).map(([v,label])=>{
      const d=compare('stage',v).base
      const {count,success,sizes}=Replay.tempo(d)
      return ['stage/'+v,s.stage===v,label,N(d.n),
        ...count.map(g=>d.n?N(g)+'<br><small>'+rate(g,d.n)+'</small>':'—'),
        ...success.map((g,i)=>sizes[i]?rate(g,sizes[i])+'<br><small>'+fraction(g,sizes[i])+'</small>':'—')]
    }))
  const matrix=(key,list)=>list.map(([v,label])=>{
    const r=compare(key,v)
    return [key+'/'+v,String(s[key])===String(v),label,...summary(r)]
  })
  const typeRows=[0,1,2,4,3].map(v=>{
    const sub=compare('kind',v)
    const side=d=>Replay.aggregate(rows,{...s,kind:v,side:d}).base
    const buy=side(1),sell=side(-1)
    return ['kind/'+v,s.kind===v,Replay.families[v],...summary(sub),rate(buy.good,buy.n),rate(sell.good,sell.n)]
  })
  $('families').innerHTML=table(['点型',...columns,'买点','卖点'],typeRows)+'<p class="note">买、卖列分别统计双侧。其余列沿用所选方向。差值单位为百分点。</p>'
  $('shifts').innerHTML=table(['起点',...columns],matrix('shift',items.shift[1]))+'<p class="note">每个起点均独立聚合五分钟柱并重算结构。检查方向是否一致，不能把五行相加。</p>'
  $('years').innerHTML=table(['期间',...columns],matrix('period',[['前推','前推全段'],...[2021,2022,2023,2024,2025,2026].map(y=>[y,y===2026?'2026 年 1–8 月':y+' 年']),['近期','近期 116 天']]))+'<p class="note">分段末尾分别留 240 分钟，各年不能直接相加。前推至 2026 年 9 月前，历史已用于研究。</p>'
  $('regimes').innerHTML=table(['行情',...columns],matrix('regime',items.regime[1]))+
    `<p class="note">发报前 72 根五分钟变化的净变动除以平方和的平方根。达到 1 为上行，低至 −1 为下行，其余为震荡。排除发报柱。</p>
    <div class="pair"><div><small>迟两分起算 · 仍看 30 分</small><strong>${rate(d.late,d.lateN)}</strong><small>${fraction(d.late,d.lateN)}</small></div>
    <div><small>当前起价 · 平均方向基点</small><strong>${signed(d.mean)}</strong><small>平价按未顺统计</small></div></div>`
  const span=116*1440
  const windows=Array.from({length:12},(_,i)=>{
    const b=INDEX.end-i*span,a=b-span,sub=Replay.aggregate(rows,{...s,a,b})
    return [`window/${a}`,a===s.a&&b===s.b,day(a)+' — '+day(b),...summary(sub),
      fraction(sub.split[0].good,sub.split[0].n),fraction(sub.split.at(-2).good,sub.split.at(-2).n),
      primary?F(sub.base.lag):rate(sub.base.cov,sub.den)]
  })
  $('windows').innerHTML=table(['区间 · 结束日不含',...columns,hi.name+'顺向',lo.name+'顺向',primary?'平均滞后分':'提前覆盖贡献'],windows)
}
function drawCurve(){
  const {result:r,prices:p}=state
  if(!r.base.n){
    $('pathBody').innerHTML='<div class="empty">当前组合没有满期样本。可更换点型、阶段或时间范围。</div>'
    $('curveTip').textContent='';return
  }
  const tracks=[r.split[0],r.base,r.split.at(-2)].filter(g=>g.n)
  const colors=['#077467','#355dba','#b45324']
  const series=tracks.map(g=>({name:g.name,n:g.n,seq:Replay.curve(g,p),c:colors[g===r.base?1:g===r.split[0]?0:2]}))
  const values=series.flatMap(s=>s.seq.map(x=>100*x/s.n))
  const limits=[Math.max(0,Math.floor((Math.min(45,...values)-1)/5)*5),Math.min(100,Math.ceil((Math.max(55,...values)+1)/5)*5)]
  const delta=limits[1]-limits[0]
  const x=j=>48+46*j,y=v=>213-(v-limits[0])*188/delta
  let paths=`<rect x="${x(5)-15}" y="15" width="30" height="201" rx="4" fill="#ebf1f9"/>`
  const stride=delta<=30?5:delta<=60?10:20
  for(let n=0;n<=100;n+=stride){
    if(n<limits[0]||n>limits[1])continue
    paths+=`<path stroke="${n===50?'#99aab6':'#e5ecef'}" stroke-dasharray="${n===50?'4 4':'0'}" d="M44 ${y(n)} H566"/><text x="36" y="${y(n)+4}" text-anchor="end">${n}%</text>`
  }
  for(let j=0;j<12;j++)paths+=`<text x="${x(j)}" y="237" text-anchor="middle" class="${j===5?'bold':''}">${5*j+5}</text>`
  for(const s of series){
    const pts=s.seq.map((n,i)=>[x(i),y(n*100/s.n)])
    paths+=`<polyline points="${pts.map(t=>t.join(',')).join(' ')}" fill="none" stroke="${s.c}" stroke-width="2.6" stroke-linejoin="round"/>`
    paths+=pts.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="${i===5?4.4:2.7}" fill="white" stroke="${s.c}" stroke-width="2.1"/>`).join('')
  }
  for(let j=0;j<12;j++)paths+=`<rect fill="transparent" tabindex="0" data-curve="${j}" x="${x(j)-21}" y="12" width="42" height="228"><title>${j*5+5} 分钟</title></rect>`
  $('pathBody').innerHTML=`<div class="legend" style="margin-top:10px">${series.map(s=>`<span><i style="--c:${s.c}"></i>${s.name} · ${N(s.n)} 条</span>`).join('')}</div><svg class="chart" role="img" aria-label="逐根顺向率，横轴为分钟" viewBox="0 0 580 246">${paths}</svg>`
  const label=i=>$('curveTip').innerHTML=`<b>第 ${i+1} 根 · ${5*i+5} 分钟</b>　`+series.map(s=>s.name+' '+rate(s.seq[i],s.n)).join('　')
  $('pathBody').querySelectorAll('[data-curve]').forEach(el=>el.onpointerenter=el.onfocus=el.onclick=()=>label(+el.dataset.curve))
  label(5)
}
const shortStatus=(r,elapsed)=>r.branch===2?'正式确认':r.outcome!==0 && Math.abs(r.outcome)<=elapsed?
  (r.outcome>0?'原极值确认':r.changed?'极值变更':'撤销')+' · +'+Math.abs(r.outcome)+' 分':elapsed>=240?'48 根内未确认':'尚待确认'
const nameOf=r=>Replay.typename(r)+' v'+r.version
const limit=24
function filterRows(){
  const selected=Number($('band').value)
  const base=(selected===-1?state.result.base:state.result.split[selected]).mature
  const kind=$('outcome').value,needle=$('find').value.trim().toLowerCase()
  const {a,b}=state.s
  const list=base.filter(r=>{
    if(kind==='up'&&!Replay.isUp(r) || kind==='down'&&Replay.isUp(r) || kind==='miss'&&Replay.isHit(r))return false
    if(kind==='early'&&!(r.outcome>=10&&Replay.isUp(r)&&Replay.when(r)>=a+240&&Replay.when(r)<b-240))return false
    return !needle || [time(r.t),nameOf(r),Replay.id(r),r.no].join(' ').toLowerCase().includes(needle)
  }).reverse()
  Object.assign(state,{list,pos:0,page:0,step:0,band:selected})
  $('sampleNote').textContent=(kind==='all'?'只列满期记录，初始不展示后续结果。':'当前按事后结局筛选，不能当成发报时的已知条件。')+'时间为 UTC。查看原极值、当时分档和逐根路径，导出包含事后结果。'
  $('sampleNote').className='note'+(kind==='all'?'':' warn')
  $('download').disabled=$('sample').disabled=!list.length
  drawList()
  if(list.length)readCase()
  else $('reading').innerHTML='<div class="empty">没有符合当前条件的记录。请放宽筛选条件。</div>'
}
function drawList(){
  const {list,page,pos}=state
  const a=page*limit
  $('count').textContent=list.length?`${N(a+1)}–${N(Math.min(a+limit,list.length))} / ${N(list.length)}`:'0 条'
  $('prev').disabled=page===0
  $('next').disabled=(page+1)*limit>=list.length
  $('cases').innerHTML=list.slice(a,a+limit).map((r,i)=>{
    const band=Replay.groups[state.s.axis][Replay.field(r,state.s.axis)]
    return `<button data-case="${a+i}" aria-current="${a+i===pos}"><div class="row"><b>${Replay.coin(r)} · ${nameOf(r)}</b><span class="badge">${band}</span></div>
    <small><time>${time(r.t)}</time> · ${Replay.branches[r.branch]}</small></button>`
  }).join('')
  $('cases').scrollTop=0
}
function jumpCase(pos){
  if(pos<0||pos>=state.list.length)return
  state.pos=pos;state.step=0
  const page=Math.floor(pos/limit)
  if(state.page!==page){state.page=page;drawList()}
  for(const el of $('cases').querySelectorAll('button')){
    const active=Number(el.dataset.case)===pos
    el.setAttribute('aria-current',active)
    if(active){
      const pageTop=el.getBoundingClientRect().top-$('cases').getBoundingClientRect().top
      if(pageTop<0||pageTop+el.offsetHeight>$('cases').clientHeight)$('cases').scrollTop+=pageTop-24
    }
  }
  readCase()
  if(innerWidth<=960)$('reading').scrollIntoView({block:'start'})
}
function readCase(){
  const {list,pos}=state,r=list[pos]
  const ratio=r.vol==null?'—':field(r.vol)+'×'
  const tile=(title,v,info)=>`<div><small>${title}</small><b>${v}</b><small>${info}</small></div>`
  const move=(mins,key,text)=>{
    const z=r[key],v=z==null?'—':z===0?'走平':(z*Replay.direction(r)>0?'↑ ':'↓ ')+(z>0?'同向':'反向')
    const at=Math.floor((r.t-state.s.shift)/mins)*mins+state.s.shift
    return tile(text,v,z==null?'未预热':time(at).slice(5)+' 收')
  }
  const h=r.n==null?'普通行情训练样本不足。':r.n<60?'同类历史仅 '+r.n+' 条，满 60 条才分档。':
    `当季分界回看此前 ${N(r.n)} 条同类，当前档顺向 ${fraction(r.good,r.size)}（${rate(r.good,r.size)}）。历史比例仅供对照。`
  $('reading').innerHTML=`<div class="row"><div><h2>${Replay.coin(r)} · ${nameOf(r)}　<small>${Replay.branches[r.branch]}　${time(r.t)} UTC</small></h2>
    <div class="mono muted">${Replay.id(r)}　跟随层 ${r.follow}　记录 ${r.no}</div></div>
    <div class="actions"><button id="newer" ${pos===0?'disabled':''}>较新</button><button id="older" ${pos===list.length-1?'disabled':''}>较早</button></div></div>
    <div id="meter">${move(15,'m15','15 分钟')}${move(60,'m60','1 小时')}${move(240,'m240','4 小时')}
      ${tile('当柱量比',ratio,'相对前 20 根')}${tile('六柱效率',field(r.eff),textOf('regime',r.regime)+' · 前 6 小时')}
      ${tile('同类位置',Replay.bands[r.band],r.votes>3?'未预热':'共振 '+r.votes+' / 3')}</div>
    <div class="kmeta">极值柱开盘 ${time(r.t-r.age)} · ${F(r.price/100)}　发报收盘 ${F(r.close/100)}　极值收盘后 ${r.age-5} 分钟</div>
    <div id="chartArea"></div>
    <div id="stepper">
      <button id="origin">发报时</button><button id="back">− 1 根</button><button class="accent" id="forth">+ 1 根</button>
      <input type="range" min="0" max="12" step="1" value="0" aria-label="展开后续五分钟柱" id="slider">
      <button id="six">第 6 根</button><button id="mature">满 48 根</button>
    </div>
    <div id="current" aria-live="polite"></div>
    <p id="clockNote" class="note"></p>
    <div class="callout">${h}</div>
    <details><summary>发报当刻的量价依据</summary><p>方向读数 ${field(r.score,1e8,5)} · 普通行情${Replay.bands[r.market]} · 同类档界 ${field(r.lo,1e8,5)} / ${field(r.hi,1e8,5)}。方向读数不表示预测概率。</p>
    <p>已完整收盘的 15 分、1 小时、4 小时有向强度分别为 ${field(r.m15)}、${field(r.m60)}、${field(r.m240)}。36 柱效率 ${field(r.slow)}。最近 6 柱相对前 36 柱均量为 ${r.recent==null?'—':field(r.recent)+' 倍'}。</p>
    <p>可用训练柱 ${N(r.samples)} 根 · 最后训练样本 ${time(r.through)} · 最后同类历史 ${time(r.last)}。切点每季度更新，至少隔开一天加 240 分钟。</p></details>`
  $('newer').onclick=()=>jumpCase(pos-1)
  $('older').onclick=()=>jumpCase(pos+1)
  $('origin').onclick=()=>step(0)
  $('back').onclick=()=>step(state.step===48?12:state.step-1)
  $('forth').onclick=()=>step(state.step+1)
  $('slider').oninput=()=>step(+$('slider').value)
  $('six').onclick=()=>step(6)
  $('mature').onclick=()=>step(48)
  step(0)
}
function step(n){
  const r=state.list[state.pos],p=state.prices
  n=n===48?48:Math.max(0,Math.min(12,n))
  state.step=n;$('slider').value=Math.min(12,n)
  $('forth').disabled=n>=12;$('back').disabled=n<=0
  const t=r.t+5*n
  const finish=n>=6?`<span class="${Replay.isUp(r)?'up':'down'}">${Replay.isUp(r)?'顺向':'未顺'} ${signed(Replay.bp(r))} bp</span>`:'未满 6 根'
  $('current').innerHTML=`<div><small>回放截止 · UTC</small><b>${time(t)}</b></div><div><small>结构状态</small><b>${shortStatus(r,n*5)}</b></div><div><small>次开 → 第六收　${n?F(r.entry/100):'—'} → ${n>=6?F(r.finish/100):'—'}</small><b>${finish}</b></div>`
  $('clockNote').textContent=n===48?'已到 240 分钟处置窗末端。图中只画发报后 12 根，处置状态按第 48 根更新。':
    (n?'已展开后续 '+n+' 根 · '+n*5+' 分钟。':'当前仅显示发报收盘时已知的信息。')+'第 6 根可见价格结果，满 48 根后进入总体统计。'
  candle(r,p,Math.min(n,12))
}
function candle(r,p,n){
  const a=r.origin-r.pre,end=r.origin+n
  const low=Math.min(...p.l.subarray(a,end+1))/100,high=Math.max(...p.h.subarray(a,end+1))/100
  const peak=Math.max(1,...p.v.subarray(a,end+1))
  const pad=Math.max(.02,(high-low)*.12),top=high+pad,bottom=low-pad
  const y=v=>17+184*(top-v)/(top-bottom),x=j=>84+(j+11)*28,edge=x(0)+14
  const shade=n<12?x(n)+14:742
  let body=`<rect x="70" y="13" width="672" height="260" rx="4" fill="#f8fafb"/>
    <rect x="${shade}" y="13" width="${742-shade}" height="260" fill="#eef2f4"/>`
  for(let i=0;i<=4;i++){
    const v=bottom+(top-bottom)*i/4
    body+=`<text x="64" y="${y(v)+4}" text-anchor="end">${F(v,r.close>1000000?1:2)}</text>
      <path stroke="#e0e8ed" d="M70 ${y(v)}H742"/>`
  }
  for(let j=-r.pre;j<=n;j++){
    const i=r.origin+j,o=p.o[i]/100,c=p.c[i]/100,h=p.h[i]/100,l=p.l[i]/100,cx=x(j)
    const color=c===o?'#728592':c>o?'#0b8675':'#c56148'
    const v=52*p.v[i]/peak
    body+=`<g><title>${time(r.t+j*5)} UTC 收盘　开 ${F(o)}　高 ${F(h)}　低 ${F(l)}　收 ${F(c)}　量 ${F(p.v[i]/100)}</title>
      <path stroke="${color}" stroke-width="1.6" d="M${cx} ${y(h)}V${y(l)}"/>
      <rect x="${cx-7}" y="${Math.min(y(o),y(c))}" width="14" height="${Math.max(1.2,Math.abs(y(c)-y(o)))}" rx="1.5" fill="${color}"/>
      <rect x="${cx-7}" y="${271-v}" width="14" height="${v}" fill="${color}" opacity=".55"/></g>`
  }
  body+=`<text x="64" y="239" text-anchor="end">成交量</text><path stroke="#355dba" stroke-width="1.4" stroke-dasharray="4 3" d="M${edge} 10V273"/>
    <rect x="${edge-53}" y="0" width="106" height="20" rx="4" fill="#e2eafa"/><text class="bold" x="${edge}" y="14" text-anchor="middle">${time(r.t).slice(11)} 发报</text>`
  if(n<9)body+=`<text x="${(shade+742)/2}" y="114" text-anchor="middle">尚未展开</text>`
  if(n>0)body+=`<path stroke="#436b85" stroke-width="1.2" stroke-dasharray="3 4" d="M${edge} ${y(r.entry/100)}H${shade}"/>`
  if(n>=6)body+=`<circle cx="${x(6)}" cy="${y(r.finish/100)}" r="4.2" fill="#fff" stroke="#355dba" stroke-width="2.5"/>`
  for(const j of [-10,-6,-2,2,6,10])body+=`<text x="${x(j)}" y="291" text-anchor="middle">${j<0?time(r.t+j*5).slice(11):'+'+j*5+' 分'}</text>`
  $('chartArea').innerHTML=`<svg class="chart" viewBox="0 0 756 300" role="img" aria-label="发报前后逐根五分钟价格与成交量，已展开 ${n} 根">${body}</svg>
    <div class="row muted"><span>最近可见图柱 · ${time(r.t+n*5)}　收 ${F(p.c[end]/100)}</span><span>${n?('虚线为次开'+(n>=6?' · 蓝圈为第六收':'')):'竖线为发报收盘'}</span></div>`
}
function download(){
  const s=state.s
  const title=['交易所','偏移分钟','币种','记录','阶段','点型','编号','跟随层','版本','发报UTC','发报毫秒','极值柱开盘UTC','极值价','发报收盘','前六小时','同类档','普通行情档','观察项','当前组','当柱量比','六柱效率','15分强度','1小时强度','4小时强度','同向数','方向读数','同类数','同档数','同档顺向','处置','确认提前分钟','次开','第六收','顺向','方向基点','迟两分等长',...Array.from({length:12},(_,i)=>'第'+(i+1)+'根收盘')]
  const val=(x,k=100000)=>x==null?'':x/k
  const data=state.list.map(r=>[s.venue,s.shift,Replay.coin(r),r.no,Replay.branches[r.branch],Replay.typename(r),Replay.id(r),r.follow,r.version,time(r.t),r.t*60000,time(r.t-r.age),r.price/100,r.close/100,
    textOf('regime',r.regime),Replay.bands[r.band],Replay.bands[r.market],textOf('axis',s.axis),Replay.groups[s.axis][Replay.field(r,s.axis)],
    val(r.vol),val(r.eff),val(r.m15),val(r.m60),val(r.m240),r.votes===4?null:r.votes,val(r.score,1e8),r.n,r.size,r.good,shortStatus(r,240),Math.max(r.outcome,0),
    r.entry/100,r.finish/100,Number(Replay.isUp(r)),Replay.bp(r).toFixed(8),r.late,...Array.from({length:12},(_,i)=>state.prices.c[r.origin+i+1]/100)])
  const lines=[title,...data].map(seq=>seq.map(x=>'"'+String(x??'').replaceAll('"','""')+'"').join(','))
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob(['\ufeff',lines.join('\r\n'),'\r\n'],{type:'text/csv;charset=utf-8'}))
  a.download=`量价回放-${s.venue}-${s.shift}-${s.period}-${textOf('stage',s.stage)}.csv`
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),8000)
}
function toReplay(band){
  $('band').value=String(band)
  $('find').value=''
  $('outcome').value='all'
  switchView('replay')
  window.scrollTo(0,0)
}
function activate(){
  setup()
  document.querySelectorAll('nav button').forEach(el=>el.onclick=()=>switchView(el.dataset.view))
  $('go').onclick=()=>toReplay(-1)
  $('applyDates').onclick=()=>pickDates($('startDate').valueAsNumber/60000,$('endDate').valueAsNumber/60000)
  $('previousWindow').onclick=()=>pickDates(2*state.s.a-state.s.b,state.s.a)
  $('overview').onclick=e=>{
    const act=e.target.closest('[data-go]')?.dataset.go
    if(!act)return
    const [key,v]=act.split('/')
    if(key==='group')toReplay(v)
    else{
      if(key==='window')pickDates(+v,Number(v)+116*1440)
      else change(key,v)
      window.scrollTo(0,0)
    }
  }
  $('band').onchange=$('outcome').onchange=$('find').oninput=filterRows
  $('sample').onclick=()=>jumpCase(Math.floor(Math.random()*state.list.length))
  $('download').onclick=download
  $('prev').onclick=()=>{state.page--;drawList()}
  $('next').onclick=()=>{state.page++;drawList()}
  $('cases').onclick=e=>{
    const b=e.target.closest('[data-case]')
    if(b)jumpCase(+b.dataset.case)
  }
  document.addEventListener('keydown',e=>{
    if(state.screen!=='replay'||!state.list?.length||e.altKey||e.metaKey||e.ctrlKey||e.target.closest('input,select,summary'))return
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
      e.preventDefault()
      if(e.key==='ArrowLeft')$('back').click()
      else $('forth').click()
    }
  })
  refresh()
}
activate()
