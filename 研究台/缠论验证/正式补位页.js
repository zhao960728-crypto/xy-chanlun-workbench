'use strict'
const $ = id => document.getElementById(id)
const blob = JSON.parse($('data').textContent)
const rows = source => source.slice(1).map(row=>Object.fromEntries(source[0].map((v,i)=>[v,row[i]])))
const all = rows(blob.top).concat(rows(blob.groups))
const cases = rows(blob.cases), flips = rows(blob.flips), bounds = rows(blob.bounds)
const modes = Array.from(new Set(all.map(x=>x.方案)))
const groups = Array.from(new Set(all.map(x=>x.分组)))
const periods = ['九月至末段','两段迁移合并','十二月','2021至八月长段',...Object.keys(blob.windows).filter(x=>!['九月至末段','两段迁移合并','十二月','2021至八月长段'].includes(x))]
const short = {'九月至末段':'2026 年 9 至 12 月','两段迁移合并':'2024 及 2025 年前段','十二月':'2026 年 12 月','2021至八月长段':'2021 年至 2026 年 8 月',
  '近年合并':'近年三段合并','九至十一月':'2026 年 9 至 11 月','原仓库预热段':'2025 年 8 至 11 月','仓库同期前段':'2025 年 12 月至次年 5 月','仓库同期中段':'2026 年 6 至 8 月'}
const methodHelp = {
  纯正式:'只在严格确认收盘提示。没有使用早报。', 精选优先:'用首次精选预判。未提前命中原极值的正式点按正式收盘计。',
  快验优先:'两种首次快验都使用。没有提前覆盖的正式点仍在确认收盘提示。',
  延伸优先:'只使用首次快验就满足反向延伸的记录。分型初现留到正式时。',
  分型优先:'只使用首次快验就出现反向分型的记录。延伸首报即使随后出现分型，仍留到正式时。',
  观察优先:'方向观察第一次达标时提示，可能迟于快验。连续底稿和短历史的结果可能不同。'
}
const fix = (x,d=2)=> x==='' || x==null || !Number.isFinite(+x) ? '—' : (+x).toFixed(d)
const pct = (n,t)=> +t>0 ? fix(+n*100/+t)+'%' : '—'
const sign = (v,d=2) => (v>0?'+':v<0?'−':'')+fix(Math.abs(+v),d)
const tint = n => n>0?'pos':n<0?'neg':''
const int = n => Number(n).toLocaleString('en-US')
const fmt = (a,b) => int(a)+' / '+int(b)
const period = ()=>$('period').value
const group = ()=>$('group').value
const inScope = a => a.平台===venue && a.分期===period()
const match = a => inScope(a) && a.分组===group()
const linkKey = (r,id)=>r.币种+'_'+id
const safe = text=>String(text).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
let venue='OKX', focusMethod='分型优先', list=[], page=0
const pageSize=8
const range = values=>values.map(x=>`<option value="${x}">${short[x]||x}</option>`).join('')
$('period').innerHTML=range(periods)
$('group').innerHTML=range(groups)
const tile=(label,val,note,cls='')=>`<div class="tile"><span>${label}</span><strong class="${cls}">${val}</strong><small>${note}</small></div>`
const measure=(text,v,kind)=>`<span class="track ${kind}"><i style="--v:${Math.max(0,Math.min(v,100))}%"></i><strong>${text}</strong></span>`
const inline=(label,value)=>`<span><em>${label}</em>${value}</span>`
function highlight() {
  const scope=all.filter(match)
  const row=scope.find(a=>a.方案===focusMethod)
  const compare=scope.find(a=>a.方案==='纯正式')
  const quick=scope.find(a=>a.方案==='快验优先')
  const attr=flips.find(a=>match(a)&&a.方案===focusMethod)
  const ci=bounds.find(a=>inScope(a)&&a.方案===focusMethod)
  const baseline=100*compare.六根顺向/compare.满期总数
  const ahead=100*quick.六根顺向/quick.满期总数
  const rate=100*row.六根顺向/row.满期总数
  const length=blob.windows[period()]
  $('scope').textContent=`${venue==='Binance'?'币安':'OKX'} · ${group()} · UTC ${length[0][0].slice(0,10)} 至 ${length.at(-1)[1].slice(0,10)} 前${length.length>1?'，按 '+length.length+' 段分别统计':''}　/　BTC/ETH 永续`
  $('stats').innerHTML=tile(focusMethod+' · 整组顺向',pct(row.六根顺向,row.满期总数),fmt(row.六根顺向,row.满期总数)+' 条满期提示','pos')
    +tile('早报原极值确认',pct(row.原极值确认,row.满期早报),+row.满期早报?fmt(row.原极值确认,row.满期早报)+' 条早报命中':'无满期早报')
    +tile('每个正式点平均早',fix(row.平均提前分钟)+' 分钟',fmt(row.提前覆盖,row.全部正式)+' 个提前覆盖','amber')
    +tile('提示延迟中位',(+row.提示延迟中位*5)+' 分钟','纯正式 '+(+row.正式延迟中位*5)+' 分钟 · 从极值收盘起')
  const box=$('modes')
  const max=Math.max(25,...scope.map(v=>Math.ceil(+v.平均提前分钟/5)*5))
  for(const [i,m] of modes.entries()){
    const r=scope.find(x=>x.方案===m)
    let b=box.children[i]
    if(!b){
      b=document.createElement('button')
      b.className='mode'
      b.dataset.mode=m
      b.addEventListener('click',()=>{focusMethod=m;highlight()})
      box.append(b)
    }
    b.setAttribute('aria-pressed',String(m===focusMethod))
    b.setAttribute('aria-label',m+'，顺向 '+pct(r.六根顺向,r.满期总数)+'，平均提前 '+fix(r.平均提前分钟)+' 分钟')
    b.innerHTML=`<b>${m}</b>`+inline('整组顺向',measure(pct(r.六根顺向,r.满期总数),100*r.六根顺向/r.满期总数,'rate'))
      +inline('均值 bp',`<span class="${tint(+r.均值bp)}">${sign(r.均值bp)}</span>`)
      +inline('平均早 / 分钟',measure(fix(r.平均提前分钟),100*r.平均提前分钟/max,'early'))
      +inline('提前覆盖',pct(r.提前覆盖,r.全部正式))+inline('早报确认率',pct(r.原极值确认,r.满期早报))
  }
  const delta=rate-baseline, gap=rate-ahead
  $('delta').innerHTML=`${methodHelp[focusMethod]} <b class="${tint(delta)}">相对纯正式 ${sign(delta)} 个百分点</b>，相对快验优先 ${sign(gap)} 个百分点。`
  const clues=[]
  if(+row.满期总数<30)clues.push('整组满期不足 30 条，结果易波动。')
  if(+row.满期早报>0&&+row.满期早报<30)clues.push('满期早报不足 30 条。')
  if(group()!=='全部') clues.push('分组仅列描述统计，选择“全部”可查看整周区间。')
  else if(+ci.周数<8) clues.push('仅有 '+ci.周数+' 个自然周，不列区间。')
  else {
    for(const [k,name] of [['对正式','纯正式'],['对快验优先','快验优先']]){
      if(!ci[k+'下限'])continue
      clues.push(`对${name}的差值 95% 区间为 ${sign(ci[k+'下限'])} 到 ${sign(ci[k+'上限'])} 个百分点。`)
    }
    clues.push(ci.周数+' 个 UTC 周，双币共同重抽 10,000 次。')
  }
  $('interval').textContent=clues.join(' ')
  $('why').textContent=focusMethod+' · '+int(row.六根顺向)+' 次顺向从哪里来'
  $('flow').innerHTML=[['纯正式顺向',int(attr.正式顺向),''],['提前后转顺','+'+int(attr.早报由逆转顺),'pos'],
    ['提前后不顺','−'+int(attr.早报由顺转逆),'neg'],['误报中顺向','+'+int(attr.误报顺向),''],['段末新增顺向','+'+int(attr.边界顺向),''],
    ['整组顺向',int(attr.最终顺向),'pos']].map(([k,v,c])=>`<div class="step"><span>${k}</span><b class="${c}">${v}</b></div>`).join('')
  const early=+row.满期早报?`早报 ${fmt(row.早报顺向,row.满期早报)} 顺向（${pct(row.早报顺向,row.满期早报)}），其中 ${row.误报} 条未确认原极值。`:''
  const late=+row.满期补位?`${focusMethod==='纯正式'?'正式点':'正式补位'} ${fmt(row.补位顺向,row.满期补位)} 顺向（${pct(row.补位顺向,row.满期补位)}）。`:''
  $('explain').textContent=early+late+`全部 ${int(row.全部正式)} 个正式点中，${int(row.早至少三根)} 个至少提前 15 分钟。`
  $('note').textContent=`只按实际发报时刻统计。${attr.共同改时} 个满期正式点改在早报时计价。段末有 ${attr.边界新增} 条早报已满期，对应正式点尚未满期或在段外。误报的价格仍可能顺向。`
  assembleCases(row,attr)
}
const tabs = ['全部提示','提前后转顺','提前后不顺','两次均顺向','两次均未顺','误报','正式补位','段末新增']
let active=[]
function assembleCases(row,attr){
  const data=cases.filter(c=>inScope(c) && (group()==='全部'||[c.币种,c.买卖,c.类别].includes(group())))
  const present=['两段迁移合并','九月至末段','十二月'].includes(period())
  $('casehelp').textContent=present?'按收盘由近到远，只列已满 48 根的提示。展开一行核对当时版本、两次参考价和第六根收盘。':'明细提供两段迁移合并、2026 年 9 至 12 月、12 月单段。切换至以上时段可查逐条对照。'
  $('subset').parentElement.hidden=!present
  document.querySelector('.casetop').hidden=!present
  $('pager').hidden=!present
  $('examples').replaceChildren()
  list=[];active=[]
  if(!present)return
  const links=new Map(), others=new Map()
  for(const c of data) {
    const field=c[focusMethod]
    if(c.原阶段==='正式'&&field==='当根正式')others.set(c.编号+'|'+c.跟随,c)
    if(field.startsWith('已早报#'))links.set(linkKey(c,field.split('#')[1]),c)
  }
  for (const c of data){
    if(c.已满48根!=='1'||!['首发','当根正式'].includes(c[focusMethod]))continue
    const later=links.get(linkKey(c,c.序号))
    const f=c.原阶段==='正式'?c:later
    const win=+c.顺向基点>0
    let state='正式补位'
    if(c.原阶段!=='正式'){
      if(c.处置!=='原极值确认')state='误报'
      else if(!f||f.已满48根!=='1')state='段末新增'
      else if(+f.顺向基点>0)state=win?'两次均顺向':'提前后不顺'
      else state=win?'提前后转顺':'两次均未顺'
    }
    const next=state==='误报'?others.get(c.编号+'|'+c.跟随):null
    list.push({c,f,state,win,extra:next&&next.收盘UTC>c.收盘UTC?next:null})
  }
  list.reverse()
  const n=label=>list.filter(x=>x.state===label).length
  if(list.length!==+row.满期总数||list.filter(x=>x.win).length!==+row.六根顺向||n('误报')!==+row.误报||
     n('提前后不顺')!==+attr.早报由顺转逆||n('提前后转顺')!==+attr.早报由逆转顺||n('段末新增')!==+attr.边界新增||
     n('正式补位')!==+row.满期补位) throw new Error('逐条与汇总不一致')
  $('subset').innerHTML=tabs.map((x,i)=>{
    const title = focusMethod==='纯正式' && x==='正式补位'?'正式点':x
    const count=i?n(x):list.length
    return `<option value="${x}" ${!count?'disabled':''}>${title} · ${int(count)}</option>`
  }).join('')
  showCases()
}
function showCases(){
  const f=$('subset').value
  active=f==='全部提示'?list:list.filter(x=>x.state===f)
  page=0
  drawCases()
}
function drawCases(){
  const describe=(prefix,v)=>{
    const price=v.已满48根==='1'?`次开 ${v.次开}　→　第六根收盘 ${v.第六根收盘}　·　${sign(v.顺向基点)} bp`:'段末未满 48 根'
    return `<div><b>${prefix} v${v.版号}</b>　${v.收盘UTC} UTC　收盘 ${v.收盘}　·　${price}</div>`
  }
  $('examples').innerHTML=active.slice(page*pageSize,(page+1)*pageSize).map(({c,f,state,extra})=>{
    const other=f&&c!==f, earned=other&&f.已满48根==='1'
    const badge=state==='正式补位'&&focusMethod==='纯正式'?'正式':state
    return `<details><summary class="caserow"><span>${c.币种} ${c.点型} · ${badge}</span>
      <span>${c.收盘UTC}</span><b class="${tint(+c.顺向基点)}">${sign(c.顺向基点)}</b>
      <span class="${f?'':'failed'}">${other?f.收盘UTC:f?'同一根':'早报'+c.处置}</span><span class="${earned?tint(+f.顺向基点):''}">${earned?sign(f.顺向基点):f===c?'见提示':'—'}</span></summary>
      <div class="inner">${describe(c.原阶段,c)}${other?describe('正式',f):''}
      <div>原极值 ${c.原极值}　·　开盘 ${c.极值开盘UTC} UTC${c.处置?'　·　'+c.处置UTC+' '+c.处置:''}</div>
      <small>${safe(c.编号)}　跟随 ${c.跟随}　序号 ${c.序号}${other?' / '+f.序号:''}</small>
      ${extra?`<div class="other"><b>同编号另一次正式补位 · #${extra.序号}</b><br>这条早报已经失效，后来的正式点另计。极值为 ${extra.原极值}，极值柱开盘 ${extra.极值开盘UTC} UTC。${describe('补位',extra)}</div>`:''}</div></details>`
  }).join('')
  $('index').textContent=`${active.length?1+page*pageSize:0}–${Math.min(active.length,(1+page)*pageSize)} / ${int(active.length)} 条`
  $('back').disabled=page===0
  $('next').disabled=(page+1)*pageSize>=active.length
}
function choose(name){
  venue=name
  $('okx').setAttribute('aria-pressed',String(name==='OKX'))
  $('bn').setAttribute('aria-pressed',String(name==='Binance'))
  highlight()
}
$('okx').onclick=()=>choose('OKX')
$('bn').onclick=()=>choose('Binance')
$('group').onchange=highlight
$('period').onchange=highlight
$('subset').onchange=showCases
$('back').onclick=()=>{if(page){page--;drawCases()}}
$('next').onclick=()=>{if((page+1)*pageSize<active.length){page++;drawCases()}}
function jump(){
  if(location.hash!=='#withdrawal')return
  $('period').value='九月至末段'
  $('group').value='全部'
  focusMethod='分型优先'
  choose('Binance')
  $('subset').value='误报'
  showCases()
  const focus=active.findIndex(x=>x.c.币种==='ETH'&&x.c.序号==='14021')
  if(focus!==-1){
    page=Math.floor(focus/pageSize)
    drawCases()
    const item=$('examples').children[focus%pageSize]
    item.open=true
    item.scrollIntoView({block:'center'})
  }
}
window.addEventListener('hashchange',jump)
if(location.hash==='#withdrawal')jump()
else highlight()
