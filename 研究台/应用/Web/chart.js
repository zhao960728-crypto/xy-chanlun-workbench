import { $, px, num, local, time, tf, coin, download, tone, esc, signalList, showEvents, toast } from './common.js'

let view, g, colors, options, hover, drag, jump, scale
const pad=15, clamp=(n,min,max)=>Math.max(min,Math.min(max,n))
const ink=(key)=>colors[key]||key
const alpha=(c,opacity)=>ink(c)+Math.round(opacity*255).toString(16).padStart(2,'0')
function text(s,x,y,c='muted',size=11,align='left',weight=400){
  g.fillStyle=ink(c);g.font=`${weight} ${size}px "Segoe UI","Microsoft YaHei UI",sans-serif`
  g.textAlign=align;g.textBaseline='middle';g.fillText(s,x,y)
  return g.measureText(s).width
}
function rect(x,y,w,h,c){g.fillStyle=ink(c);g.fillRect(x,y,w,h)}
function line(x,y,x1,y1,c='grid',width=1,dash=[]){
  g.strokeStyle=ink(c);g.lineWidth=width;g.setLineDash(dash)
  g.beginPath();g.moveTo(x,y);g.lineTo(x1,y1);g.stroke();g.setLineDash([])
}
function label(s,x,y,c='p2',fg='text',width=68){
  rect(x,y-10,width,20,c);text(s,x+width/2,y,fg,11.5,'center',600)
}
function captions(parts,y,max){
  let x=pad
  for (const [s,col] of parts){
    if(x+String(s).length*6.3>max) break
    x+=text(s,x,y,col,11.5,'left',500)+13
  }
}
function spaced(min,max,n){
  const unit=10**Math.floor(Math.log10(Math.max(.00001,(max-min)/n)))
  const step=unit*([1,2,2.5,5,10].find(k=>unit*k>=(max-min)/n)||10)
  const result=[]
  for(let v=Math.ceil(min/step)*step;v<=max;v+=step)result.push(v)
  return result
}
function priceGrid(lo,hi,top,bottom,w,right){
  const y=p=>top+(hi-p)/(hi-lo)*(bottom-top)
  for(const v of spaced(lo,hi,Math.max(3,(bottom-top)/44))){
    line(0,y(v),right,y(v));text(px(v),w-10,y(v),'muted',11,'right')
  }
  return y
}

export function draw(){
  const canvas=$('kline')
  if(!view||!canvas.clientWidth||$('board').hidden)return
  const w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio||1
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
    canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr)
  }
  g=canvas.getContext('2d')
  g.setTransform(dpr,0,0,dpr,0,0)
  const style=getComputedStyle(document.documentElement)
  colors=Object.fromEntries(['panel','p2','text','mid','grid','muted','accent','up','down','gold','blue','violet','line'].map(k=>[k,style.getPropertyValue('--'+k).trim()]))
  rect(0,0,w,h,'panel')
  const bars=view.bars,n=bars.length,last=bars[n-1],right=w-(w<540?66:83)
  const step=(right-18)/Math.max(n+3,12),candle=Math.max(.65,Math.min(17,step*.72))
  const x=i=>9+(i+.5)*step
  const index=t=>Math.round((t-bars[0][0])/(view.tf*60000))
  const times=new Map(bars.map((b,i)=>[b[0],i]))
  const at=t=>x(times.get(t)??(t<bars[0][0]?Math.max(-500,index(t)):n))
  const stackTop=47,base=Math.round((h-22)*.667),vEnd=Math.round((h-22)*.81),bottom=h-24
  const hi=Math.max(...bars.map(x=>x[2])),lo=Math.min(...bars.map(x=>x[3]))
  const range=Math.max(hi-lo,hi*.0005)
  const max=hi+range*.12,min=lo-range*.1
  const y=priceGrid(min,max,stackTop,base-4,w,right)
  const gridStep=Math.max(1,Math.ceil(95/step))
  let prevDay=''
  for(let i=Math.floor(gridStep/2);i<n;i+=gridStep){
    const stamp=local(bars[i][0])
    const day=stamp.slice(5,10)
    const label=day!==prevDay || view.tf>=1440?day:stamp.slice(11)
    prevDay=day
    if(x(i)<19||x(i)>right-10)continue
    line(x(i),stackTop,x(i),bottom)
    text(label,x(i),h-11,'muted',11,'center')
  }
  line(right,0,right,bottom,'line')
  for (const p of [base,vEnd,bottom]) line(0,p,w,p,'line')
  function series(col,axis,color,width=1.4){
    let begun=false,prev
    g.strokeStyle=ink(color);g.lineWidth=width;g.beginPath()
    bars.forEach((b,i)=>{
      if(b[col]==null){begun=false;return}
      if(prev!=null&&b[0]-prev!==view.tf*60000)begun=false
      if(begun)g.lineTo(x(i),axis(b[col]));else g.moveTo(x(i),axis(b[col]))
      begun=true;prev=b[0]
    })
    g.stroke()
  }
  g.save();g.beginPath();g.rect(0,stackTop-3,right,base-stackTop+2);g.clip()
  if(options.chan)for(const z of view.overlay.zones){
    const left=Math.max(0,at(z.start)),end=Math.min(right,at(z.end))
    const u=y(z.band.high),d=y(z.band.low)
    rect(left,u,end-left,d-u,alpha('blue',.075))
    for(const a of [u,d])line(left,a,end,a,alpha('blue',.64),1,[4,3])
    line(left,u,left,d,alpha('blue',.45));line(end,u,end,d,alpha('blue',.45))
    if(end-left>75 && d-u>18)text('中枢',left+5,u+10,alpha('blue',.8),10)
  }
  if(options.boll)for(const k of [9,10,11])series(k,y,alpha('blue',k===10?.54:.82),1.05)
  bars.forEach(([t,o,high,low,c],i)=>{
    const col=c>=o?'up':'down'
    const xx=Math.round(x(i))+.5
    line(xx,y(high),xx,y(low),col,1)
    rect(xx-candle/2,y(Math.max(o,c)),candle,Math.max(1,Math.abs(y(c)-y(o))),col)
    if(i && bars[i-1][0]+view.tf*60000!==t)line(xx-step/2,stackTop,xx-step/2,base,'gold',1.5,[3,4])
  })
  if(options.ema){series(6,y,'gold');series(7,y,'blue');series(8,y,'violet')}
  if(options.chan){
    for (const [marks,color,width] of [[view.overlay.pens,alpha('text',.62),1.2],[view.overlay.segments,alpha('blue',.83),2]]){
      for(let i=1;i<marks.length;i++){
        const a=marks[i-1],b=marks[i]
        if(a.chain===b.chain)line(at(a.time),y(a.price),at(b.time),y(b.price),color,width)
      }
    }
  }
  const spots=[]
  if(options.points)for(const p of view.overlay.pins){
    const i=times.get(p.at-view.tf*60000)
    if(i==null)continue
    const xx=clamp(x(i),26,right-26),cy=y(bars[i][p.side>0?3:2])
    const yy=clamp(cy+22*p.side,stackTop+8,base-12),col=p.side>0?'up':'down'
    if(spots.some(z=>Math.abs(z[0]-xx)<35&&Math.abs(z[1]-yy)<20))continue
    spots.push([xx,yy])
    line(xx,cy,xx,yy,col)
    rect(xx-20,yy-9,40,18,'panel');rect(xx-20,yy-9,40,18,alpha(col,.21))
    text(p.name,xx,yy,col,10.5,'center',600)
  }
  for(const [which,v,side] of [[2,hi,-1],[3,lo,1]]){
    const p=x(bars.findIndex(b=>b[which]===v))
    const d=p>right*.68?-1:1,yy=y(v)+side*12
    if(yy<stackTop||yy>base-5||spots.some(z=>Math.abs(z[0]-p)<90&&Math.abs(z[1]-yy)<15))continue
    line(p,y(v),p,yy,'muted');line(p,yy,p+10*d,yy,'muted')
    text(px(v),p+14*d,yy,'mid',10.5,d===1?'left':'right')
  }
  g.restore()
  const lastCol=last[4]>=last[1]?'up':'down',ly=y(last[4])
  line(0,ly,right,ly,alpha(lastCol,.7),1,[3,4])
  label(px(last[4]),right,ly,lastCol,document.documentElement.classList.contains('light')?'#ffffff':'#0c151c',w-right)

  const vMax=Math.max(1,...bars.map(b=>b[5]))
  const vy=v=>vEnd-3-(vEnd-base-25)*v/vMax
  const volfmt=v=>v>=1000000?num(v/1000000,2)+'M':v>=1000?num(v/1000,2)+'K':num(v,1)
  text(volfmt(vMax),w-10,base+23,'muted',11,'right')
  bars.forEach((b,i)=>rect(x(i)-candle*.5,vy(b[5]),candle,Math.max(1,vEnd-3-vy(b[5])),alpha(b[4]>=b[1]?'up':'down',.64)))
  const macd=options.osc==='macd'
  const cap=macd?Math.max(.00001,...bars.flatMap(b=>b.slice(12,15).map(Math.abs))):100
  const oy=v=>bottom-5-(bottom-vEnd-28)*(macd?(v/cap+1)*.5:v/100)
  if(macd){
    line(0,oy(0),right,oy(0),'grid')
    bars.forEach((b,i)=>rect(x(i)-candle*.47,oy(0),candle*.94,oy(b[14])-oy(0),alpha(b[14]>=0?'up':'down',.7)))
    series(12,oy,'gold');series(13,oy,'blue')
    for(const v of [cap,0,-cap])text(num(v,2),w-10,oy(v),'muted',10.5,'right')
  } else {
    rect(0,oy(70),right,oy(30)-oy(70),alpha('violet',.09))
    for(const v of [70,30]) {line(0,oy(v),right,oy(v),'muted',.7,[3,4]);text(v,w-10,oy(v),'muted',11,'right')}
    series(15,oy,'violet',1.6)
  }
  const pointed=hover&&hover.x<right&&!drag
  const i=pointed?clamp(Math.round((hover.x-9)/step-.5),0,n-1):n-1
  const b=bars[i],col=b[4]>=b[1]?'up':'down'
  captions([[time(b[0]),'mid'],['开 '+px(b[1]),col],['高 '+px(b[2]),col],['低 '+px(b[3]),col],['收 '+px(b[4]),col],
    [((b[4]/b[1]-1)*100).toFixed(2)+'%',col]],16,w-6)
  const details=[]
  if(options.ema) for(const [k,p,c] of [[6,20,'gold'],[7,50,'blue'],[8,200,'violet']])details.push(['EMA'+p+'  '+px(b[k]),c])
  if(options.boll)details.push(['BOLL  '+[9,10,11].map(k=>px(b[k])).join(' / '),'blue'])
  if(!details.length)details.push([tf(view.tf)+' · 收盘行情','mid'])
  captions(details,35,w-18)
  captions([['VOL  '+volfmt(b[5])+' '+coin(view.quote.id),'mid'],['量比  '+num(b[20]),col]],base+14,right)
  captions(macd?[['MACD (12,26,9)','mid'],['DIF  '+num(b[12]),'gold'],['DEA  '+num(b[13]),'blue'],['柱  '+num(b[14]),b[14]>=0?'up':'down']]:[['RSI (14)  '+num(b[15]),'violet']],vEnd+14,right)
  if(pointed){
    const xx=x(i),yy=hover.y
    line(xx,stackTop,xx,bottom,'muted',1,[4,4])
    label(local(b[0]),clamp(xx-63,1,right-126),h-12,'p2','text',126)
    if(yy>stackTop&&yy<base){
      line(0,yy,right,yy,'muted',1,[4,4])
      label(px(max-(max-min)*(yy-stackTop)/(base-stackTop-4)),right,yy,'p2','text',w-right)
    }
  }
  scale={step,right,at:i}
}

export function setupChart(state,onJump,onZoom){
  options=state;jump=onJump
  const el=$('kline')
  new ResizeObserver(()=>draw()).observe($('canvaswrap'))
  el.onpointermove=e=>{
    if(!view)return
    hover={x:e.offsetX,y:e.offsetY}
    if(drag){
      drag.steps=Math.round((e.clientX-drag.x)/scale.step)
      $('float').hidden=Math.abs(drag.steps)<1
      $('float').style.cssText='top:55px;left:14px'
      $('float').textContent=local(view.at-drag.steps*60000*view.tf)
    }
    draw()
  }
  el.onpointerleave=()=>{hover=null;draw()}
  el.onpointerdown=e=>{
    if(!view||e.button!==0)return
    drag={x:e.clientX,steps:0};el.setPointerCapture(e.pointerId)
  }
  el.onpointerup=()=>{
    const steps=drag?.steps
    drag=null;$('float').hidden=true
    if(steps)jump(view.at-steps*view.tf*60000)
  }
  el.onpointercancel=()=>{drag=null;$('float').hidden=true}
  el.ondblclick=e=>{
    if(!view)return
    const i=clamp(Math.round((e.offsetX-9)/scale.step-.5),0,view.bars.length-1)
    jump(view.bars[i][0]+view.tf*60000)
  }
  el.onwheel=e=>{e.preventDefault();onZoom(e.deltaY>0?-1:1)}
  document.querySelectorAll('[data-zoom]').forEach(b=>b.onclick=()=>onZoom(+b.dataset.zoom))
  document.querySelectorAll('[data-osc]').forEach(b=>b.onclick=()=>{
    options.osc=b.dataset.osc
    document.querySelectorAll('[data-osc]').forEach(x=>x.classList.toggle('active',x===b))
    draw()
  })
  document.querySelectorAll('[data-layer]').forEach(b=>b.onclick=()=>{
    const k=b.dataset.layer
    options[k]=!options[k];b.classList.toggle('active',options[k]);draw()
  })
  $('wide').onclick=()=>$('board').classList.toggle('wide')
  $('shot').onclick=()=>{
    if(!view)return
    hover=null;draw()
    const img=document.createElement('canvas'),d=window.devicePixelRatio||1
    img.width=el.width;img.height=el.height+Math.round(46*d)
    const pen=img.getContext('2d')
    pen.fillStyle=colors.panel;pen.fillRect(0,0,img.width,img.height)
    pen.fillStyle=colors.text;pen.font=`600 ${15*d}px Microsoft YaHei UI`
    pen.fillText(`${view.quote.id} · ${tf(view.tf)} · ${local(view.closed)} 收盘（北京）`,pad*d,28*d)
    pen.drawImage(el,0,Math.round(46*d))
    img.toBlob(b=>b?download(`${view.quote.id}-${view.tf}m-${view.closed}.png`,b):toast('图表保存失败'))
  }
}
export function showBoard(data){
  view=data;hover=null
  const b=data.bars.at(-1),t=data.trend,z=data.overlay.center
  const metric=(name,value,label,max,color)=>`<div><label>${name}<span>${value==null?'预热':label}</span></label><strong>${num(value)}</strong><span class="meter"><i style="width:${clamp(100*value/max,0,100)}%;background:var(--${color})"></i></span></div>`
  const row=(name,value,color='')=>`<div class="row"><span>${name}</span><span class="read ${color}">${value}</span></div>`
  const zone=z?`<div class="zonebar" style="--place:${clamp(20+60*(b[4]-z.low)/(z.high-z.low||1),0,100)}%"></div>
    <div class="row"><small>下沿 <b class="read">${px(z.low)}</b></small><small>上沿 <b class="read">${px(z.high)}</b></small></div>`:'<p class="muted" style="margin-top:10px">暂无已确认中枢</p>'
  $('sidebar').innerHTML=`<div class="stack"><section class="block"><div class="row"><h3>指标速览 · ${tf(data.tf)}</h3>
    <button class="flag ${tone(t.side)}" data-goto="trend" title="查看走势分析">${data.timely?t.name:'收盘缺失'}${t.side?(' '+(t.side>0?'↗':'↘')):''}</button></div>
    <div class="indicators">
    ${metric('RSI 14',b[15],b[15]>=70?'超买':b[15]<=30?'超卖':'中性区',100,'violet')}
    ${metric('ADX 14',b[16],b[16]>=20?'有方向':'弱趋势',60,'blue')}
    ${metric('ATR 14',b[19],b[19]!=null?num(100*b[19]/b[4])+'%':'',b[4]*.015,'gold')}
    ${metric('量比 20',b[20],b[20]>=1.5?'放量':b[20]<.8?'缩量':'常态',3,'up')}
    </div>
    ${row('MACD 柱',num(b[14]),tone(b[14]))}
    ${row('+DI / −DI',`<span class="pos">${num(b[17])}</span>　/　<span class="neg">${num(b[18])}</span>`)}
    ${row('EMA20 / 50',px(b[6])+'　/　'+px(b[7]))}
    </section><section class="block"><div class="row"><h3>${z&&!z.active?'前一中枢':'笔级中枢'}</h3><small>${esc(z?.phase)}</small></div>${zone}</section>
    <section class="block"><div class="row"><h3>信号动态</h3><button class="link" id="events">查看全部 ›</button></div>
    ${signalList(data.overlay.events.slice(0,5))}</section></div>`
  $('events').onclick=()=>showEvents(data.overlay.events)
  $('closed').textContent=(data.timely?'':'缺口 · ')+tf(data.tf)+'收盘 '+time(data.closed)
  draw()
}
