const $=id=>document.getElementById(id)
const stages={selected:'精选预判',quick:'快验',watch:'方向观察',formal:'严格确认',aligned:'正式同向'}
const fixedStages={base52:'同期正式',same52:'同期 · 正式同向',annual52:'全年同向',both52:'双段同向'}
const branches={quickExt:'快验 · 反向延伸',quickTurn:'快验 · 分型初现'}
const allStages={...stages,...branches,...fixedStages}
const atStage=(r,layer)=>{
  switch(layer){
    case 'quickExt':return r.layers.includes('quick') && r.extension===true
    case 'quickTurn':return r.layers.includes('quick') && r.extension===false
    case 'base52':return !!r.split
    case 'same52':return !!r.split && r.layers.includes('aligned')
    case 'annual52':return r.split?.annual>0
    case 'both52':return !!r.split?.both
    default:return r.layers.includes(layer)
  }
}
const labels={'OKX历史':'OKX · 历史','币安历史':'币安 · 历史','OKX仓库':'OKX · 仓库','币安同期':'币安 · 同期','OKX早期':'OKX · 早期','OKX十二月':'OKX · 12 月','币安十二月':'币安 · 12 月'}
const initial={'OKX历史':'两段迁移合并','币安历史':'两段迁移合并','OKX仓库':'仓库已见末段','币安同期':'同期末段','OKX早期':'2020早期压力','OKX十二月':'12月补查','币安十二月':'12月补查'}
const light='#57e0c6',blue='#90bafa',text='#99aec4',amber='#edbc76',green='#49cfac',red='#ff898d',grid='#233343',W=300000
let replay=false,cases=[],series=[],active=null,frame=0,task=0,timer=null
const number=(n,d=2)=>n==null||!Number.isFinite(n)?'—':n.toFixed(d)
const signed=(n,d=2)=>Number.isFinite(n)?(n>0?'+':'')+n.toFixed(d):'—'
const money=n=>n.toLocaleString('en-US',{maximumFractionDigits:6,minimumFractionDigits:1})
const date=(t,bj=true)=>new Date(t+(bj?8*3600000:0)).toISOString().slice(0,16).replace('T',' ')
const ratio=(n,total)=>total?n*100/total:null
const pct=n=>n==null?'—':number(n)+'%'
const rate=r=>ratio(r.六根顺向数,r.提示)
const tone=n=>n>0?'up':n<0?'dn':'muted'
const share=(n,total)=>total?`<strong>${pct(ratio(n,total))}</strong> <small>${n} / ${total}</small>`:'—'
const setOptions=(el,values,prefer)=>{el.replaceChildren(...values.map(([value,caption])=>new Option(caption,value)));if(values.some(([k])=>k===prefer))el.value=prefer}
const ctx=()=>DB[$('source').value].meta[$('period').value]
const selected=()=>ctx().table[$('group').value]
const range=()=>ctx().ranges
const panel=(title,val,note,adj='')=>`<div class="panel kpi"><div class="label">${title}</div><div><strong>${val}</strong>${adj}</div><p>${note}</p></div>`
function phases(prefer){
  const s=$('source').value
  const def=prefer&&DB[s].meta[prefer]?prefer:initial[s]
  const dates=Object.keys(DB[s].meta).reverse()
  setOptions($('period'),dates.map(k=>[k,k==='两段迁移合并'?'2024–25 迁移合并':k]),def)
  redraw()
}
function redraw(){
  const current=$('group').value
  const order=['全部','BTC','ETH','买','卖','一类','二类','类二','三类','BTC买','BTC卖','ETH买','ETH卖']
  setOptions($('group'),order.map(g=>[g,g==='全部'?'全部样本':g]),current)
  const v=range(),from=date(v[0][0],false).slice(0,10),to=date(v.at(-1)[1],false)
  $('date').textContent=`${from} 至 ${to.endsWith('00:00')?to.slice(0,10)+' 前':to} UTC　·　BTC / ETH 永续 · 5m`
  if(replay)return load()
  summary()
}
function summary(){
  const v=ctx(),rows=selected(),g=rows.watch,q=rows.quick,s=rows.formal,a=rows.aligned
  const diff=g.提示&&q.提示?rate(g)-rate(q):null,base=s.提示
  const all=$('group').value==='全部'
  const ci=v.ci
  const adv=n=>n==null?'—':`${n} 根`
  $('kpis').innerHTML=[
    panel('方向观察 · 六根顺向',pct(rate(g)),`快验 ${pct(rate(q))}　共 ${q.提示} 条`,diff==null?'':`<span class="${tone(diff)}">${signed(diff)} 个百分点</span>`),
    panel('观察 · 原极值确认',pct(ratio(g.结构命中,g.提示)),`命中 ${g.结构命中} / ${g.提示} 条　含撤销`),
    panel('观察 · 命中提前中位',adv(g.命中早P50),`快验 ${adv(q.命中早P50)}　精选 ${adv(rows.selected.命中早P50)}`),
    panel('观察 · 正式点覆盖',pct(ratio(g.提前覆盖,g.严格点)),`覆盖 ${g.提前覆盖} / ${g.严格点} 个正式点`)
  ].join('')
  $('levels').innerHTML=Object.entries(stages).map(([flag,label])=>{
    const r=rows[flag],strict=['formal','aligned'].includes(flag)
    const reach=flag==='formal'?`<span class="dim">${r.严格点} 个正式点</span>`:flag==='aligned'?share(r.提示,base):share(r.提前覆盖,r.严格点)
    return `<tr class="${flag==='watch'?'active':flag==='aligned'?'secondary':''}">
      <td><b>${label}</b></td><td>${share(r.六根顺向数,r.提示)}</td><td class="${tone(r.均值bp)}">${signed(r.均值bp)}</td>
      <td>${strict?'—':share(r.结构命中,r.提示)}</td><td>${adv(r.命中早P50)}</td><td>${reach}</td>
      <td><button data-stage="${flag}" ${r.提示?'':'disabled'} aria-label="回放${label}">逐根看 ›</button></td></tr>`
  }).join('')
  $('levels').querySelectorAll('button').forEach(b=>b.onclick=()=>change(true,b.dataset.stage))
  $('branches').innerHTML=Object.entries(branches).map(([flag,label])=>{
    const r=rows[flag]
    return `<tr>
      <td><b>${label.slice(5)}</b></td><td>${share(r.六根顺向数,r.提示)}</td><td class="${tone(r.均值bp)}">${signed(r.均值bp)}</td>
      <td>${share(r.结构命中,r.提示)}</td><td>${adv(r.命中早P50)}</td><td>${share(r.提示,q.提示)}</td>
      <td><button data-stage="${flag}" ${r.提示?'':'disabled'} aria-label="回放${label}">逐根看 ›</button></td></tr>`
  }).join('')
  $('branches').querySelectorAll('button').forEach(b=>b.onclick=()=>change(true,b.dataset.stage))
  $('branchNote').textContent='反向延伸要求离开极值至少 2.5 ATR。分型初现要求反向分型满足分离等条件、离开至少 1.25 ATR。两者都可能撤销，后续状态不会改写首报。'+
    (rows.quickExt.提示<30||rows.quickTurn.提示<30?' 至少一组不足 30 条。':'')
  fixedSummary(rows)
  $('diagtitle').textContent=all?'提升有多稳？':'这个分组有多少证据？'
  const bound=(lo,hi)=>`${number(lo)} 至 ${number(hi)}`
  $('diagnosis').innerHTML=all?`<p>方向观察对快验的差值为 <b>${signed(diff)} 个百分点</b>，双币同周重抽的 95% 区间为 ${bound(ci.顺向差pp下限,ci.顺向差pp上限)} 个百分点。</p>
    <div class="nums"><div><small>观察顺向率区间</small><strong>${number(ci['观察顺向%下限'])}–${number(ci['观察顺向%上限'])}%</strong></div>
    <div><small>正式同向相对全部正式</small><strong>${signed(a.顺向差pp)} 个百分点</strong></div></div>
    <p>${ci.周数<=4?'仅四个周组，区间参考价值有限。':''}同版延后共 ${v.timing.同段同版数} 条，等候中位 ${+v.timing.等待P50} 根。发报更迟会改变价格起点。正式同向属于追加检验。</p>`:
    `<p>观察共 ${g.提示} 条，快验 ${q.提示} 条。分组比例不能代替全样本的周区间。</p>
    <div class="nums"><div><small>观察 · 先顺向达 1 ATR</small><strong>${pct(g['顺向先达%'])}</strong></div><div><small>先逆向达 1 ATR</small><strong>${pct(g['逆向先达%'])}</strong></div></div>
    <p>考察未来 12 根，同柱同时触碰按逆向计。${g.提示<30?'该组观察不足 30 条，结果容易波动。':'各分组可能重合，不能直接相加。'}</p>`
  $('links').innerHTML=['方向总表','按周区间','分币分型','原柱对照','同版时点配对','逐条方向观察','正式逐条'].map(k=>
    `<a href="统计/${$('source').value}/${k}.csv">${k} ↗</a>`).join('')+'<a href="打开方向核验-快验首报.csv">快验首报 ↗</a><a href="打开方向核验-固定52周.csv">固定周分组 ↗</a><a href="验证结论.md">完整结论 ↗</a>'
  horizons()
}
function fixedSummary(rows){
  const base=rows.base52
  $('fixed').innerHTML=Object.entries(fixedStages).map(([flag,label])=>{
    const r=rows[flag]
    const diff=r.提示?rate(r)-rate(base):null
    return `<tr class="${flag==='both52'?'active':''}">
      <td><b>${label}</b></td><td>${share(r.六根顺向数,r.提示)}</td><td class="${tone(r.均值bp)}">${signed(r.均值bp)}</td>
      <td class="${tone(diff)}">${r===base&&r.提示?'基准':signed(diff)}</td><td>${r.提示?r.距极值P50+' 根':'—'}</td>
      <td>${r===base?r.提示+' 个点':share(r.提示,base.提示)}</td>
      <td><button data-stage="${flag}" ${r.提示?'':'disabled'} aria-label="回放${label}">逐根看 ›</button></td></tr>`
  }).join('')
  $('fixed').querySelectorAll('button').forEach(b=>b.onclick=()=>change(true,b.dataset.stage))
  const missing=rows.formal.提示-base.提示
  $('fixedNote').textContent=base.提示?
    `以有 52 个完整标签周且已满 48 根的同期正式点为基准。全年同向合并拟合，双段同向要求前后两段各自同向。延迟取极值柱收盘到正式确认的中位根数。${missing?'另有 '+missing+' 个满期正式点未积满 52 周。':''}${rows.both52.提示<30?'双段组不足 30 条。':''}${rows.both52.均值bp<0?'双段组均值为负。':''}`:
    '本段尚无满足预热和跟踪条件的正式点。未预热的时段不计为失败。'
}
function canvas(id){
  const el=$(id),w=el.clientWidth,h=el.clientHeight,d=devicePixelRatio||1
  el.width=Math.round(w*d);el.height=Math.round(h*d)
  const c=el.getContext('2d');c.scale(d,d)
  c.font='12px "Segoe UI","Microsoft YaHei UI",sans-serif';c.lineJoin='round';c.textBaseline='middle'
  const line=(x1,y1,x2,y2,color,dash=[],lw=1)=>{
    c.strokeStyle=color;c.lineWidth=lw;c.setLineDash(dash);c.beginPath();c.moveTo(x1,y1);c.lineTo(x2,y2);c.stroke();c.setLineDash([])
  }
  const label=(value,x,y,color=text,align='left')=>{c.fillStyle=color;c.textAlign=align;c.fillText(value,x,y)}
  return {el,w,h,c,line,label}
}
function horizons(){
  if(replay)return
  const {w,h,c,line,label}=canvas('horizons'),rows=selected(),t=[1,3,6,12,24]
  const seq=flag=>t.map(n=>rows[flag][n+'根顺向%'])
  const u=seq('quick'),v=seq('watch'),values=[...u,...v].filter(x=>x!=null)
  const extent=Math.min(50,Math.max(10,Math.ceil((Math.max(0,...values.map(z=>Math.abs(z-50)))+2)/5)*5))
  const x=i=>53+i*(w-89)/4,y=k=>18+(h-55)*(50+extent-k)/(2*extent)
  for(const n of [50-extent,50,50+extent]){
    line(45,y(n),w-18,y(n),n===50?'#4a5b6b':grid,n===50?[3,4]:[])
    label(n+'%',36,y(n),text,'right')
  }
  t.forEach((z,i)=>label(z+' 根',x(i),h-15,text,'center'))
  for(const [a,col] of [[u,blue],[v,light]]){
    a.forEach((val,i)=>{
      if(val==null)return
      if(i&&a[i-1]!=null)line(x(i-1),y(a[i-1]),x(i),y(val),col,[],1.8)
      c.fillStyle=col;c.beginPath();c.arc(x(i),y(val),3.5,0,Math.PI*2);c.fill()
      const other=a===u?v[i]:u[i]
      const above=other==null||val>other||(val===other&&a===v)
      label(number(val,1),x(i),Math.min(h-29,Math.max(8,y(val)+(above?-13:13))),col,'center')
    })
  }
}
function change(to,stage){
  stop();replay=to;window.scrollTo(0,0)
  if(!to){++task;active=null;cases=[];near=[]}
  if(stage)$('layer').value=stage
  $('heading').textContent=to?'从发报收盘逐根看':'买卖点之后，价格走对了吗？'
  $('sumtab').classList.toggle('on',!to);$('playtab').classList.toggle('on',to)
  $('replay').hidden=!to;$('summary').hidden=to
  return redraw()
}
async function unpack(text){
  if(typeof DecompressionStream==='undefined')throw new Error('请用支持本地解压的新版 Edge 或 Chrome 打开')
  const bytes=Uint8Array.from(atob(text),c=>c.charCodeAt(0))
  const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))
  return JSON.parse(await new Response(stream).text())
}
let cache='',loaded=[],near=[]
const inScope=(r,v)=>v.ranges.some(([a,b])=>a<=r.at&&r.at<=b-48*W)
async function load(){
  stop();active=null;cases=[];near=[];$('chronicle').hidden=true
  const t=++task,s=$('source').value,group=$('group').value,v=ctx(),layer=$('layer').value
  $('loading').textContent='正在读取本地收盘记录…'
  $('scene').hidden=true;$('evidence').textContent='';$('case').replaceChildren()
  for(const id of ['prev','next','random','case'])$(id).disabled=true
  try{
    const token=s+v.records.join(',')
    if(cache!==token){
      const arr=[]
      for(const id of v.records)arr.push(...await unpack(DB[s].data[id]))
      if(t!==task)return
      cache=token;loaded=arr
    }
    cases=loaded.filter(r=>atStage(r,layer)&&inScope(r,v)&&
      ['全部',r.market,r.group,r.side>0?'买':'卖',r.market+(r.side>0?'买':'卖')].includes(group))
    if(cases.length!==selected()[layer].提示)throw new Error('样本与分期表不一致')
    $('loading').textContent=cases.length?`本组 ${cases.length} 条满期记录　·　北京时间　·　方向在第 6 根揭晓，结构按实际处置时间揭晓。可用左右键逐根移动。`:'这一组暂无满期发报，请调整样本或阶段。'
    if(!cases.length)return
    setOptions($('case'),cases.map((r,i)=>[String(i),`${i+1}.　${date(r.at)}　${r.market} ${r.name}`]),'0')
    for(const id of ['prev','next','random','case'])$(id).disabled=false
    $('scene').hidden=false;pick(0)
  }catch(e){if(t===task){$('loading').textContent='读取失败　'+e.message;console.error(e)}}
}
function pick(n){
  stop()
  if(!cases.length)return
  const i=(n+cases.length)%cases.length
  $('case').value=String(i)
  active=cases[i]
  const r=active
  const v=ctx()
  near=loaded.filter(p=>p.id===r.id&&p.follow===r.follow&&Math.abs(p.at-r.at)<=48*W&&inScope(p,v))
  series=[]
  let value=0
  for(let j=0;j<r.bars.length;j+=4){
    const b=[]
    for(let k=0;k<4;k++){value+=r.bars[j+k];b.push(value/1e6)}
    series.push(b)
  }
  $('ticker').innerHTML=`${r.market}　<span class="${r.side>0?'up':'dn'}">${r.name}</span>　<span class="tag">${allStages[$('layer').value]}</span>`
  $('evidence').innerHTML=`<p class="mono">${r.id}　v${r.version}　跟随层级 ${r.follow}</p>
    <p>极值柱开盘 ${date(r.extreme)}　·　结构价 ${money(r.price)}　·　该版首次可见 ${date(r.seen)}</p>
    ${r.origin?`<p>原快验 ${date(r.origin)} v${r.originVersion}　·　${r.extension?'反向延伸':'分型初现'}　·　标准柱余量 ${number(r.clearance,4)} ATR</p>`:''}
    ${r.score==null?'':`<p>有符号分数 ${signed(r.score,6)}，不表示概率。训练截至 ${date(r.trained)}，共 ${r.samples} 个样本。</p>`}
    ${r.split?`<p>固定 52 周分数 ${signed(r.split.annual,6)}　·　前 26 周 ${signed(r.split.earlier,6)}　·　后 26 周 ${signed(r.split.later,6)}　·　${r.split.both?'双段同向':'未同时同向'}。每段 52,416 个标签。</p>`:''}
    <p>同柱同版同时达标的层次为 ${r.layers.map(x=>stages[x]).join('、')}。红绿蜡烛显示价格涨跌，顺向判断另按买卖方向换算。预判可撤销。</p>`
  step(0)
}
const checkpoint=(title,value,sub,cls='')=>`<div class="check"><span class="dim">${title}</span><b class="${cls}">${value}</b><p>${sub}</p></div>`
function step(n){
  if(!active)return
  const r=active
  frame=Math.min(48,Math.max(n,0))
  if(frame===48)stop()
  const mark=r.at+frame*W,formal=r.layers.includes('formal')
  $('asof').textContent=date(mark)+' 收盘'
  $('step').textContent=`${frame} / 48 根`
  $('cursor').value=frame
  $('back').disabled=frame===0;$('forward').disabled=frame===48
  const resolved=r.resolved&&mark>=r.resolved
  const status=formal?'已正式确认':resolved?r.result:frame===48?'48 根未确认':'待确认'
  const seen=resolved?(r.resolved-r.at)/W:null,hit=resolved&&r.result==='原极值确认'
  const note=formal?((r.layers.includes('aligned')?'原分数同向':'原分数未同向')+(r.split?(r.split.both?' · 双段同向':' · 未同时同向'):'')):
    resolved?date(r.resolved)+'　'+(hit?'提前 '+seen+' 根':r.reason):'按本版原极值持续跟踪'
  const entry=frame>0?series[21][0]:null
  const current=series[20+frame][3],move=frame>=6?(series[26][3]/entry-1)*r.side*1e4:null
  const lead=r.origin?(r.at-r.origin)/W:null
  const reason=formal?'只在确认当根读分数':lead==null?'精选在首次满足时提示':lead?(r.originVersion===r.version?'同版':'换版')+'晚于快验 '+lead+' 根':'快验首发当根'
  $('checks').innerHTML='<h2>截至当前收盘</h2>'+
    checkpoint('发报时间',date(r.at),reason)+
    checkpoint('结构状态',status,note,formal?'blue':hit?'up':resolved?'dn':'gold')+
    checkpoint('次开参考价',entry?money(entry):'等待下根',entry?'当前收盘 '+money(current):'发报收盘 '+money(current))+
    checkpoint('六根价格方向',move==null?'尚未揭晓':(move>0?'顺向':move<0?'逆向':'走平')+' '+signed(move)+' bp',
       move==null?'还需 '+(6-frame)+' 根完整收盘':'第六根收盘 '+money(series[26][3])+' · 未扣费',tone(move))+
    checkpoint('统计状态',frame===48?'已满 48 根':'继续跟踪','结构处置和价格结果分开计时')
  timeline(mark)
  paint()
}
function timeline(t){
  const here=$('chronicle')
  const observed=near.filter(p=>p.at<=t)
  here.hidden=!observed.length
  here.innerHTML=`<div class="line"><h2>同编号发报记录</h2><small>截至当前收盘 · 点击可回到对应收盘</small></div>
    <div class="control">${observed.map((p,i)=>`<button data-related="${i}" class="${p===active?'on':''}">
      ${date(p.at).slice(5)}　${p.layers.map(x=>stages[x]).concat(p.split?.both?['双段同向']:[]).join(' / ')}<small>v${p.version} · ${money(p.price)}</small>
    </button>`).join('')}</div>
    <p class="reason">只列该段收录且此时可见的发报，范围为当前发报前后 48 根。换版后单独计时，极值时间或价格变更不会补记原版确认。</p>`
  here.querySelectorAll('button').forEach(el=>el.onclick=()=>{
    const item=observed[+el.dataset.related]
    const layer=item.split?.both?'both52':item.layers.at(-1)
    $('layer').value=layer
    const pending=load(),before=task
    pending.then(()=>{if(task!==before)return;const k=cases.indexOf(item);if(k>=0)pick(k)})
  })
}
function paint(hover=-1){
  if(!replay||!active||$('scene').hidden)return
  const {w,h,c,line,label}=canvas('candles')
  const visible=series.slice(0,21+frame)
  const left=10,right=w-(w<450?70:84),top=33,bottom=h-32
  const count=Math.max(visible.length,29),dx=(right-left)/count
  const x=j=>left+(j+.5)*dx
  const lo=Math.min(...visible.map(b=>b[2])),hi=Math.max(...visible.map(b=>b[1])),pad=Math.max((hi-lo)*.08,hi*.00002)
  const y=p=>bottom-(p-lo+pad)/(hi-lo+2*pad)*(bottom-top)
  const r=active
  for(let j=0;j<=4;j++){
    const price=lo+(hi-lo)*j/4
    line(left,y(price),right,y(price),grid)
    label(price.toLocaleString('en-US',{maximumFractionDigits:price>=10000?1:2}),right+7,y(price))
  }
  const mark=(i,caption,color,level=0)=>{
    const pos=x(i)
    line(pos,top-3,pos,bottom,color,[3,5])
    label(caption,Math.max(26,Math.min(right-14,pos)),level?bottom+15:13,color,'center')
  }
  if(r.origin&&r.origin!==r.at&&(r.at-r.origin)/W<=20)mark(20-(r.at-r.origin)/W,'快验',blue,1)
  mark(20,'发报',amber)
  if(frame>=6)mark(26,'六根',light,1)
  if(r.resolved && r.resolved<=r.at+frame*W){
    const j=20+(r.resolved-r.at)/W,bad=r.result!=='原极值确认'
    const color=bad?red:blue
    if(Math.abs(x(j)-x(20))>38)mark(j,bad?'失效':'确认',color)
    else{
      line(x(j),top-5,x(j),bottom,color,[4,6])
      label(bad?'失效':'确认',Math.min(x(20)+46,right-5),12,color,'center')
    }
  }
  if(frame>0)line(x(21)-dx/2,y(visible[21][0]),right,y(visible[21][0]),'#879baf',[5,5])
  for(const [j,[o,hi,lo,cl]] of visible.entries()){
    const color=cl>=o?green:red,size=Math.max(1.2,Math.min(15,dx*.64))
    line(x(j),y(hi),x(j),y(lo),color)
    c.fillStyle=color;c.fillRect(x(j)-size/2,Math.min(y(o),y(cl)),size,Math.max(1.2,Math.abs(y(o)-y(cl))))
  }
  const stamp=j=>date(r.at+(j-20)*W).slice(11)
  const k0=r.origin?20-(r.at-r.origin)/W:-99
  for(const j of [0,10,20,32,44,56,68]){
    if(j>=visible.length || (frame>=6&&Math.abs(x(j)-x(26))<50) || (k0<20&&k0>=0&&Math.abs(x(j)-x(k0))<50))continue
    label(stamp(j),j===0?left:x(j),bottom+15,text,j===0?'left':'center')
  }
  const j=hover>=0?Math.min(visible.length-1,Math.max(0,Math.floor((hover-left)/dx))):visible.length-1
  const [o,m,n,p]=visible[j]
  if(hover>=0){
    line(x(j),top,x(j),bottom,'#b9cbdc',[2,4])
    line(left,y(p),right,y(p),'#93a6b7',[2,5])
  }
  $('ohlc').textContent=`${date(r.at+(j-20)*W).slice(5)}　开 ${money(o)}　高 ${money(m)}　低 ${money(n)}　收 ${money(p)}`
}
function stop(){
  if(timer)clearInterval(timer)
  timer=null;$('run').textContent='播放'
}
function play(){
  if(timer){stop();return}
  if(frame===48)step(0)
  $('run').textContent='暂停'
  timer=setInterval(()=>step(frame+1),Number($('speed').value))
}
function moveTo(n){stop();step(n)}
$('sumtab').onclick=()=>change(false);$('playtab').onclick=()=>change(true)
$('december').onclick=()=>{$('source').value=$('source').value.startsWith('币安')?'币安十二月':'OKX十二月';$('group').value='全部';phases()}
$('latest').onclick=()=>{$('source').value='OKX仓库';$('group').value='全部';phases()}
$('source').onchange=()=>phases($('period').value)
$('group').onchange=$('period').onchange=redraw
$('layer').onchange=load;$('case').onchange=()=>pick(Number($('case').value))
$('prev').onclick=()=>pick(Number($('case').value)-1);$('next').onclick=()=>pick(Number($('case').value)+1)
$('random').onclick=()=>pick(Math.floor(Math.random()*cases.length))
$('reset').onclick=()=>moveTo(0);$('six').onclick=()=>moveTo(6);$('end').onclick=()=>moveTo(48)
$('forward').onclick=()=>moveTo(frame+1);$('back').onclick=()=>moveTo(frame-1)
$('run').onclick=play;$('speed').onchange=()=>{if(timer){stop();play()}}
$('cursor').oninput=()=>moveTo(Number($('cursor').value))
$('candles').onpointermove=e=>paint(e.offsetX);$('candles').onpointerleave=()=>paint()
document.addEventListener('keydown',e=>{
  if(!replay||!active||['SELECT','INPUT'].includes(e.target.tagName))return
  if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();moveTo(frame+(e.key==='ArrowLeft'?-1:1))}
})
window.addEventListener('resize',()=>replay?paint():horizons())
const examples={
  a:['OKX仓库','仓库已见末段','watch',1798038900000,'BTC-USDT-SWAP/5m/L0/1797978000000/3B'],
  b:['OKX仓库','仓库已见末段','aligned',1797865200000,'BTC-USDT-SWAP/5m/L0/1797852600000/3S'],
  c:['币安十二月','12月补查','watch',1796826600000,'BTC-USDT-SWAP/5m/L0/1796815200000/1S'],
  d:['OKX历史','2025迁移','watch',1751379900000,'ETH-USDT-SWAP/5m/L0/1751364300000/1B']
}
async function openExample(key){
  if(!Object.hasOwn(examples,key))return
  const [source,period,level,at,id]=examples[key]
  stop();replay=false
  $('source').value=source;$('group').value='全部';$('layer').value=level
  phases(period)
  const pending=change(true,level)
  const before=task
  await pending
  if(before!==task)return
  const i=cases.findIndex(r=>r.at===at&&r.id===id)
  if(i>=0)pick(i)
  else $('loading').textContent='该区间未找到示例，请在列表中选择记录。'
}
document.querySelectorAll('[data-example]').forEach(e=>e.onclick=()=>openExample(e.dataset.example))
setOptions($('source'),Object.entries(labels),'OKX历史')
setOptions($('layer'),Object.entries(allStages),'watch')
phases()
if(location.hash)openExample(location.hash.slice(1))
