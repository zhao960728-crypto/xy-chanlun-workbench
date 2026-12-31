import { px, num, time, local, tf, coin } from './common.js'
import { marksAt } from './boardData.js'
import { gateIndex } from './lens.js'
import { pulseOn } from './calibration.js'

const clamp=(n,min,max)=>Math.max(min,Math.min(max,n))
const vol=v=>v==null?'—':v>=1e6?num(v/1e6,2)+'M':v>=1e3?num(v/1e3,2)+'K':num(v,1)
const pct=v=>v==null?'—':num(v,3)+'%'
const upDown=b=>b.close>=b.open?'up':'down'
const emaKeys=[['ema20','gold'],['ema50','blue'],['ema200','violet']]
const isWarm=(key,b)=>key.startsWith('ema')?b.count>=Number(key.slice(3)):
  !['hist','dif','dea'].includes(key) || b.count>=34

function spaced(min,max,n){
  if(!Number.isFinite(min)||!Number.isFinite(max)||n<=0||max<=min)return []
  const unit=10**Math.floor(Math.log10(Math.max(.00001,(max-min)/n)))
  const step=unit*([1,2,2.5,5,10].find(k=>unit*k>=(max-min)/n)||10)
  if(step<=0||!Number.isFinite(step))return []
  const result=[]
  for(let v=Math.ceil(min/step)*step,count=0;v<=max&&count<200;v+=step,count++)result.push(v)
  return result
}

// 主体缓存为独立画布。移动十字线时仅合成结构、标注与读数，不重复绘制所有 K 线。
export function buildPlot(canvas,view,options){
  const w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio||1
  const {rows,overlay,width}=view
  if(!rows?.length || w<=0 || h<=0)return null
  const backdrop=document.createElement('canvas')
  canvas.width=backdrop.width=Math.round(w*dpr)
  canvas.height=backdrop.height=Math.round(h*dpr)
  let g=backdrop.getContext('2d')
  g.scale(dpr,dpr)
  const style=getComputedStyle(document.documentElement)
  const colors=Object.fromEntries(['panel','p2','text','mid','grid','muted','accent','up','down','gold','blue','violet','line','pulse'].map(k=>[k,style.getPropertyValue('--'+k).trim()]))
  const ink=k=>colors[k]||k
  const alpha=(c,opacity)=>ink(c)+Math.round(opacity*255).toString(16).padStart(2,'0')
  const font=(size,weight)=>`${weight} ${size}px "Segoe UI","Microsoft YaHei UI",sans-serif`
  const light=document.documentElement.classList.contains('light')
  const contrast=light?'#ffffff':'#09151c'
  function text(s,x,y,c='muted',size=11,align='left',weight=400){
    g.fillStyle=ink(c);g.font=font(size,weight)
    g.textAlign=align;g.textBaseline='middle';g.fillText(s,x,y)
  }
  function rect(x,y,w,h,c){g.fillStyle=ink(c);g.fillRect(x,y,w,h)}
  function line(x,y,x1,y1,c='grid',width=1,dash=[]){
    g.strokeStyle=ink(c);g.lineWidth=width;g.setLineDash(dash)
    g.beginPath();g.moveTo(x,y);g.lineTo(x1,y1);g.stroke();g.setLineDash([])
  }
  function label(s,x,y,c='p2',fg='text',width=w-right){
    rect(x,y-10,width,20,c);text(s,x+width/2,y,fg,11,'center',600)
  }
  function captions(parts,y,limit=right){
    const size=w<550?10.5:11.5
    let left=pad
    g.font=font(size,500)
    for (const [s,col] of parts){
      const width=g.measureText(s).width
      if(left+width>limit)break
      text(s,left,y,col,size,'left',500)
      left+=width+(w<550?8:14)
    }
  }
  function clip(a,b){g.save();g.beginPath();g.rect(0,a,right,b-a);g.clip()}
  const n=rows.length,right=w-(w<540?65:83),pad=w<550?8:14
  const fan=options.fan&&view.preview?.bands.length?view.preview:null
  const adjusted=fan&&pulseOn(view.calibration,options)&&view.calibration.at===view.closed&&view.calibration.horizon===fan.horizon?
    view.calibration.selected.bands:[]
  const historyRight=fan?right-clamp(right*.17,78,235):right
  const step=(historyRight-18)/Math.max(n+(fan?1:3),12),candle=Math.max(.65,Math.min(17,step*.72))
  const x=i=>9+(i+.5)*step
  const index=xx=>clamp(Math.floor((xx-9)/step),0,n-1)
  const times=new Map(rows.map((b,i)=>[b.openTime,i]))
  const at=t=>x(times.get(t)??(t<rows[0].openTime?Math.max(-500,Math.round((t-rows[0].openTime)/width)):n))
  const modes=[options.osc,options.compare].filter(Boolean)
  const top=w<480?62:49,bottom=h-24
  const compact=h<440
  const oscHeight=Math.max(compact?60:72,Math.round((bottom-top)*(modes.length>1?.17:.205)))
  const vEnd=bottom-oscHeight*modes.length,base=vEnd-Math.max(compact?44:56,Math.round((bottom-top)*.143))
  const hi=Math.max(...rows.map(b=>b.high)),lo=Math.min(...rows.map(b=>b.low))
  const spread=Math.max(hi-lo,hi*.0005)
  let floor=lo,ceiling=hi
  const keys=[]
  if(options.boll)keys.push('upper','lower')
  if(options.channel)keys.push('high20','low20')
  const averages=emaKeys.filter(([key])=>options.ema && options[key])
  keys.push(...averages.map(([k])=>k))
  for(const b of rows)for(const k of keys){
    if(b[k]==null || !isWarm(k,b))continue
    // 长均线远离短窗时保留正文读数，避免压扁 K 线。
    if(b[k]>hi+spread*.55 || b[k]<lo-spread*.55)continue
    floor=Math.min(floor,b[k]);ceiling=Math.max(ceiling,b[k])
  }
  if(fan)for(const b of fan.bands.concat(adjusted)){
    floor=Math.min(floor,b.p10);ceiling=Math.max(ceiling,b.p90)
  }
  const max=ceiling+spread*.13,min=floor-spread*.12
  const axes=[]
  function axis(start,end,low,high,format){
    const y=value=>start+(high-value)/(high-low)*(end-start)
    axes.push({start,end,read:yy=>format(high-(high-low)*(yy-start)/(end-start))})
    return y
  }
  const y=axis(top,base-4,min,max,px)
  rect(0,0,w,h,'panel')
  const grid=spaced(min,max,Math.max(2,(base-top)/46))
  for(const v of grid)line(0,y(v),right,y(v))
  const gridStep=Math.max(1,Math.ceil(91/step))
  let prevDay=''
  for(let i=Math.floor(gridStep/2);i<n;i+=gridStep){
    const stamp=local(rows[i].closed),day=stamp.slice(5,10)
    const tick=day!==prevDay || view.tf>=1440?day:stamp.slice(11)
    prevDay=day
    if(x(i)<19 || x(i)>right-18)continue
    line(x(i),top,x(i),bottom)
    text(tick,x(i),h-11,'muted',11,'center')
  }
  line(right,0,right,bottom,'line')
  for (const p of [base,vEnd,bottom])line(0,p,w,p,'line')
  function series(key,toY,color,weight=1.35,dash=[],stair=false){
    let begun=false
    g.strokeStyle=ink(color);g.lineWidth=weight;g.setLineDash(dash);g.beginPath()
    rows.forEach((b,i)=>{
      if(b[key]==null || !isWarm(key,b)){begun=false;return}
      if(b.gap)begun=false
      if(begun){
        if(stair)g.lineTo(x(i),toY(rows[i-1][key]))
        g.lineTo(x(i),toY(b[key]))
      }else g.moveTo(x(i),toY(b[key]))
      begun=true
    })
    g.stroke();g.setLineDash([])
  }
  clip(top-2,base)
  if(options.channel)for(const k of ['high20','low20'])series(k,y,alpha('gold',.9),1,[5,3],true)
  if(options.boll)for(const k of ['upper','mid','lower'])series(k,y,alpha('blue',k==='mid'?.6:.88),1.1,k==='mid'?[3,3]:[])
  rows.forEach((b,i)=>{
    const xx=Math.round(x(i))+.5,col=upDown(b)
    line(xx,y(b.high),xx,y(b.low),col)
    rect(xx-candle/2,y(Math.max(b.open,b.close)),candle,Math.max(1,Math.abs(y(b.close)-y(b.open))),col)
  })
  for(const [key,color] of averages)series(key,y,color)
  g.restore()
  const vMax=Math.max(...rows.map(b=>Math.max(b.volume,options.volumeMean?b.meanVolume20??0:0)))
  const vy=axis(base+24,vEnd-3,0,vMax||1,vol)
  text(vol(vMax),w-9,base+24,'muted',11,'right')
  clip(base+20,vEnd)
  rows.forEach((b,i)=>{
    if(b.volume>0)rect(x(i)-candle*.5,vy(b.volume),candle,Math.max(1,vEnd-3-vy(b.volume)),alpha(upDown(b),.63))
  })
  if(options.volumeMean)series('meanVolume20',vy,'gold',1.2)
  g.restore()

  function oscillator(kind,start,end){
    const cap=(key,sign=1)=>Math.max(0,...rows.map(b=>isWarm(key,b)?sign*(b[key]??0):0))
    let low=0,high=100,levels=[],guides=[],plots=[],format=v=>num(v,2)
    if(kind==='macd'){
      const range=Math.max(...['dif','dea','hist'].map(k=>Math.max(cap(k),cap(k,-1))))
      high=range||1
      low=-high;levels=!range?[0]:compact?[low,high]:[low,0,high];guides=[0];plots=[['dif','gold'],['dea','blue']]
      format=v=>num(v,range>0 && range<.1?4:2)
    }else if(kind==='rsi'){
      levels=guides=[30,70];plots=[['rsi','violet']]
    }else if(kind==='kdj'){
      high=Math.max(100,cap('j'));low=Math.min(0,-cap('j',-1))
      levels=guides=[20,80];plots=[['k','gold'],['d','blue'],['j','violet']]
    }else if(kind==='dmi'){
      high=Math.max(40,Math.ceil(Math.max(cap('plus'),cap('minus'),cap('adx'))/10)*10)
      levels=[20,high];guides=[20];plots=[['plus','up'],['minus','down'],['adx','blue']]
    }else{
      const key=kind==='atr'?'atrPercent':'bandwidth'
      high=Math.max(.001,cap(key)*1.06)
      levels=[0,high];guides=[high/2];format=pct;plots=[[key,kind==='atr'?'gold':'blue']]
    }
    line(0,start,w,start,'line')
    const oy=axis(start+24,end-7,low,high,format)
    clip(start+20,end)
    if(kind==='rsi'||kind==='kdj')rect(0,oy(guides[1]),right,oy(guides[0])-oy(guides[1]),alpha('violet',.075))
    for(const v of guides)line(0,oy(v),right,oy(v),alpha('muted',.65),.8,v===0?[]:[3,4])
    if(kind==='macd')rows.forEach((b,i)=>{
      if(b.count>=34)rect(x(i)-candle*.47,oy(0),candle*.94,oy(b.hist)-oy(0),alpha(b.hist>=0?'up':'down',.72))
    })
    for(const [key,col] of plots)series(key,oy,col,1.45)
    g.restore()
    for(const v of levels)text(kind==='macd'||kind==='atr'||kind==='bbw'?format(v):v,w-9,oy(v),'muted',10.5,'right')
  }
  modes.forEach((mode,j)=>oscillator(mode,vEnd+j*oscHeight,vEnd+(j+1)*oscHeight))
  rows.forEach((b,i)=>{if(b.gap)line(x(i)-step/2,top,x(i)-step/2,bottom,'gold',1.3,[4,4])})

  function legend(kind,b,yy){
    const part=(label,value,color='mid')=>[label+'  '+num(value),color]
    const minimum={macd:34,kdj:9,rsi:15,dmi:15,atr:15,bbw:20}[kind]
    if(b.count<minimum){
      captions([[`${kind==='macd'?'MACD (12,26,9)':kind==='bbw'?'布林带宽':kind.toUpperCase()}　预热 ${b.count} / ${minimum} 根`,'muted']],yy)
      return
    }
    if(kind==='macd')captions(
      [[w<520?'MACD':'MACD (12,26,9)','mid'],part('DIF',b.dif,'gold'),part('DEA',b.dea,'blue'),part('柱',b.hist,b.hist>=0?'up':'down')],yy,w-pad)
    if(kind==='rsi')captions([part('RSI (14)',b.rsi,'violet'),['30 / 70','muted']],yy)
    if(kind==='kdj')captions([['KDJ (9,3,3)','mid'],part('K',b.k,'gold'),part('D',b.d,'blue'),part('J',b.j,'violet')],yy,w-pad)
    if(kind==='dmi')captions([['DMI (14)','mid'],part('+DI',b.plus,'up'),part('−DI',b.minus,'down'),part('ADX',b.adx,'blue')],yy,w-pad)
    if(kind==='atr')captions([['ATR% (14)  '+pct(b.atrPercent),'gold'],part('ATR',b.atr)],yy)
    if(kind==='bbw')captions([['BOLL 带宽 (20,2)  '+pct(b.bandwidth),'blue'],['中轨  '+px(b.mid),'mid']],yy)
  }

  function structures(b){
    if(!options.chan)return
    if(options.zones)for(const z of overlay.zones){
      if(z.confirmedAt>b.closed)continue
      const ended=z.endKnown!=null && z.endKnown<=b.closed
      const left=Math.max(0,at(z.start)),end=Math.min(right,ended?at(z.end):at(b.openTime)+step*.5)
      if(end<=left)continue
      const u=y(z.band.high),d=y(z.band.low),formed=clamp(at(z.confirmedAt-width),left,end)
      rect(left,u,formed-left,d-u,alpha('blue',.035))
      rect(formed,u,end-formed,d-u,alpha('blue',.105))
      for(const a of [u,d]){
        line(left,a,formed,a,alpha('blue',.55),1,[3,4])
        line(formed,a,end,a,alpha('blue',.73),1)
      }
      line(left,u,left,d,alpha('blue',.45));line(end,u,end,d,alpha('blue',.45))
      if(formed>left+2)line(formed,u,formed,d,alpha('blue',.55),1,[2,2])
      if(end-left>70 && d-u>20)text('中枢',left+5,u+10,alpha('blue',.9),10)
    }
    for(const [key,color,size] of [['pens',alpha('text',.62),1.2],['segments',alpha('blue',.88),2]]){
      if(!options[key])continue
      const marks=overlay[key]
      for(let j=1;j<marks.length && marks[j].confirmedAt<=b.closed;j++){
        const a=marks[j-1],p=marks[j]
        if(a.chain===p.chain)line(at(a.time),y(a.price),at(p.time),y(p.price),color,size)
      }
    }
  }
  // 同柱、同阶段、同方向只用一张标签。不同阶段仍按各自的可见收盘定位。
  const marks=[],counts=[]
  g.font=font(10.5,600)
  rows.forEach((b,i)=>{
    const points=marksAt(b,options)
    if(!points.length){counts[i]=marks.length;return}
    const group=new Map()
    for(const r of points){
      const stage=r.stage||(r.preview?r.phase==='修订'?'修':'预':'')
      const key=stage+r.side
      if(!group.has(key))group.set(key,{stage,side:r.side,names:new Set()})
      const formal=options.priceWatch && !r.preview &&
        (b.priceSignals??[]).find(p=>p.formal && p.id===r.id && p.version===r.version)
      group.get(key).names.add((formal?.split?.both?'双':formal?.aligned?'同':'')+r.name.slice(0,-1))
    }
    const strict=points.some(r=>!r.preview)
    for(const {stage,side,names} of group.values()){
      const title=stage+[...names].join('+')+(side>0?'买':'卖')
      const half=Math.max(18,Math.ceil(g.measureText(title).width/2)+5)
      const rank=!stage?0:stage==='观'?0.5:stage==='快'?1:stage==='选'?2:3
      marks.push({i,xx:x(i),cy:y(b.close),edge:y(side>0?b.low:b.high),
        stage,side,title,half,rank,col:side>0?'up':'down',outer:strict&&!!stage})
    }
    counts[i]=marks.length
  })

  // 仅用光标左侧和本柱的标记避让。优先当前柱、正式确认及最近提示，横移的标签用引线回到原价。
  function place(visible){
    const labels=[],latest=visible.at(-1)?.i
    const priority=m=>m.rank===0?0:m.i===latest?1:m.rank===3?3:2
    visible.sort((a,b)=>priority(a)-priority(b) || b.i-a.i || a.rank-b.rank)
    next:for(const m of visible){
      const {xx,edge,side,half}=m
      const center=clamp(xx,half+2,right-half-2)
      const shift=2*half+12,sign=xx>right/2?-1:1
      const lanes=[center,center+sign*shift,center-sign*shift]
        .filter(cx=>cx>=half+1 && cx<=right-half-1)
        .map(cx=>{
          // 先尝试标签范围内已出现的 K 线外沿，窄屏空间不足时退回本柱外沿。
          let rim=edge
          const end=Math.min(latest,index(cx+half+candle/2))
          for(let j=index(cx-half-candle/2);j<=end;j++)
            rim=side>0?Math.max(rim,y(rows[j].low)):Math.min(rim,y(rows[j].high))
          return {cx,rim}
        })
      function accept(cx,target){
        const yy=clamp(target,top+11,base-11)
        if(labels.some(a=>Math.abs(a.cx-cx)<a.m.half+half+3 && Math.abs(a.yy-yy)<21))return false
        if(visible.some(p=>Math.abs(p.xx-cx)<half+8 && Math.abs(p.cy-yy)<17))return false
        labels.push({m,cx,yy})
        return true
      }
      for(const clear of [true,false])for(const d of [18,40,62,84])
        for(const {cx,rim} of lanes)if(accept(cx,(clear?rim:edge)+d*side))continue next
      // 极值贴近图边时，优先向侧面展开正式与最新提示，仍保留原收盘锚点。
      if(!m.stage || m.i===latest){
        for(const d of [0,22,-22,44,-44])
          for(const {cx} of lanes)if(accept(cx,m.cy+d*side))continue next
      }
    }
    return labels
  }

  let placed=-1,visible,labels
  function pins(until){
    if(placed!==counts[until]){
      placed=counts[until]
      visible=marks.slice(0,placed)
      labels=place(visible)
      // 先画空心提示，最后画严格实心点。同柱反向候选保留在外环，不会盖住确认。
      visible.sort((a,b)=>b.rank-a.rank || a.i-b.i)
    }
    for(const {m,cx,yy} of labels)line(m.xx,m.cy,cx,yy,m.col,1,m.stage?[3,3]:[])
    for(const {m:{stage,title,half,col},cx,yy} of labels){
      rect(cx-half,yy-9,2*half,18,'panel')
      if(stage){
        g.strokeStyle=ink(col);g.lineWidth=1;g.setLineDash([3,2])
        g.strokeRect(cx-half+.5,yy-8.5,2*half-1,17);g.setLineDash([])
      }else rect(cx-half,yy-9,2*half,18,alpha(col,.21))
      text(title,cx,yy,col,10.5,'center',600)
    }
    for(const {xx,cy,stage,side,col,outer} of visible){
      g.beginPath()
      if(stage==='观'){
        const r=outer?8:5
        g.rect(xx-r,cy-r,2*r,2*r)
      }else if(stage==='快'){
        const r=outer?8:5
        g.moveTo(xx,cy-r);g.lineTo(xx+r,cy);g.lineTo(xx,cy+r);g.lineTo(xx-r,cy);g.closePath()
      }else if(stage==='选'){
        const r=outer?9:5
        g.moveTo(xx,cy-r*side);g.lineTo(xx+r,cy+r*.8*side);g.lineTo(xx-r,cy+r*.8*side);g.closePath()
      }else g.arc(xx,cy,outer?6.5:3.4,0,Math.PI*2)
      g.fillStyle=ink(stage?'panel':col);g.fill()
      g.strokeStyle=ink(stage?col:'panel');g.lineWidth=1.6;g.stroke()
    }
    return labels
  }
  const highs=[],lows=[]
  rows.forEach((b,i)=>{
    highs[i]=i && rows[highs[i-1]].high>=b.high?highs[i-1]:i
    lows[i]=i && rows[lows[i-1]].low<=b.low?lows[i-1]:i
  })
  function extrema(i,spots){
    for(const [j,key,side] of [[highs[i],'high',-1],[lows[i],'low',1]]){
      const v=rows[j][key],p=x(j),d=p>right*.66?-1:1,yy=y(v)+side*12
      if(yy<top+5 || yy>base-5 || Math.abs(y(rows[i].close)-yy)<8 || spots.some(z=>Math.abs(z.cx-p)<z.m.half+70 && Math.abs(z.yy-yy)<15))continue
      line(p,y(v),p,yy,'muted');line(p,yy,p+10*d,yy,'muted')
      text(px(v),p+14*d,yy,'mid',10.5,d===1?'left':'right')
    }
  }
  function readings(b){
    const col=upDown(b),small=w<480
    const stamp=['收盘 '+time(b.closed),'mid'],move=[((b.close/b.open-1)*100).toFixed(2)+'%',col]
    const ohlc=[['开',b.open],['高',b.high],['低',b.low],['收',b.close]].map(([k,v])=>[k+(small?'':' ')+px(v),col])
    if(small){
      captions([stamp,move],13,w-pad)
      captions(ohlc,31,w-pad)
    }else captions([stamp,...ohlc,move],15,w-pad)
    const details=averages.map(([k,c])=>[k.toUpperCase()+'  '+(isWarm(k,b)?px(b[k]):'预热'),c])
    if(options.boll)details.push(['BOLL  '+[b.upper,b.mid,b.lower].map(px).join(' / '),'blue'])
    if(options.channel)details.push(['前20  '+px(b.low20)+' – '+px(b.high20),'gold'])
    captions(details.length?details:[[tf(view.tf)+' · 已收盘','mid']],top-14,w-pad)
    const volume=[['VOL  '+vol(b.volume)+' '+coin(view.quote.id),'mid'],['量比  '+num(b.ratio),col]]
    if(options.volumeMean)volume.push(['前20均量  '+vol(b.meanVolume20),'gold'])
    captions(volume,base+13,w-pad)
    modes.forEach((mode,j)=>legend(mode,b,vEnd+j*oscHeight+13))
  }
  g=canvas.getContext('2d')
  g.setTransform(dpr,0,0,dpr,0,0)
  function guides(i,ly,cursor){
    const gates=rows[i].pulse?.gates
    const placed=[ly]
    if(cursor?.y!=null)placed.push(cursor.y)
    if(!options.gates || !gates)return placed
    for(const [v,col,side] of [[gates.high,'blue',1],[gates.low,'gold',-1]]){
      const anchor=gateIndex(rows,i,gates,side)
      const from=anchor==null?x(0):x(anchor)
      const yy=y(v)
      if(yy<top+5 || yy>base-5)continue
      const end=cursor && i<n-1?x(i)+step/2:right
      line(from,yy,end,yy,alpha(col,.9),1.2,[5,4])
      if(anchor!=null){g.beginPath();g.arc(from,yy,2.6,0,Math.PI*2);g.fillStyle=ink(col);g.fill()}
      if(end===right && placed.every(p=>Math.abs(p-yy)>19)){
        label(px(v),right,yy,'p2',col)
        placed.push(yy)
      }
    }
    return placed
  }
  function projection(i){
    if(!fan)return
    const left=historyRight,size=right-left
    const first=i===n-1
    rect(left,top,size,base-top,alpha('blue',first?.062:.025))
    line(left,top,left,base,alpha('muted',.7),1,[3,4])
    text(first?'推演 · '+fan.horizon+' 根':'双击柱回放',left+size/2,top+12,first?'blue':'muted',11,'center',550)
    if(!first)return
    if(size>=98 && Math.min(...fan.bands.map(b=>y(b.p90)))>top+46)
      text(adjusted.length?'青线 · 校准区间':'历史 P10–90',left+size/2,top+30,adjusted.length?'pulse':'muted',10.5,'center')
    const start=x(i),end=right-4
    const path=(key,reverse=false,bands=fan.bands)=>{
      const points=[[start,y(rows[i].close)],...bands.map(b=>[start+(end-start)*b.step/fan.horizon,y(b[key])])]
      return reverse?points.reverse():points
    }
    for(const [a,b,opacity] of [['p10','p90',.15],['p25','p75',.26]]){
      g.beginPath()
      for(const [u,v] of path(a).concat(path(b,true)))g.lineTo(u,v)
      g.closePath();g.fillStyle=alpha('blue',opacity);g.fill()
    }
    for(const key of options.median?['p10','median','p90']:['p10','p90']){
      g.beginPath()
      g.strokeStyle=key==='median'?ink('violet'):alpha('blue',.7)
      g.lineWidth=key==='median'?1.6:1
      g.setLineDash(key==='median'?[4,3]:[])
      for(const [u,v] of path(key))g.lineTo(u,v)
      g.stroke();g.setLineDash([])
    }
    if(adjusted.length)for(const key of ['p10','p90']){
      g.beginPath()
      g.strokeStyle=ink('pulse')
      g.lineWidth=1.65
      for(const [u,v] of path(key,false,adjusted))g.lineTo(u,v)
      g.stroke()
    }
    if(options.median){
      const yy=y(fan.bands.at(-1).median)
      g.beginPath();g.arc(end,yy,2.7,0,Math.PI*2);g.fillStyle=ink('violet');g.fill()
    }
    if(size>=104 && y(fan.bands.at(-1).p10)<base-40){
      text(options.median?'中位 '+px(fan.bands.at(-1).median):fan.count+' 个相似窗口',left+size/2,base-14,options.median?'violet':'mid',11,'center',550)
    }
  }
  function paint(i,cursor){
    const b=rows[i],xx=x(i),ly=y(b.close),col=upDown(b)
    g.drawImage(backdrop,0,0,w,h)
    if(cursor && i<n-1)rect(xx+step/2,top,right-xx-step/2,bottom-top,alpha('panel',.48))
    clip(top-3,base)
    structures(b)
    projection(i)
    g.restore()
    const marksY=guides(i,ly,cursor)
    clip(top-3,base)
    line(0,ly,right,ly,alpha(col,.7),1,[3,4])
    extrema(i,pins(i))
    g.restore()
    for(const v of grid)if(marksY.every(p=>Math.abs(y(v)-p)>17))
      text(px(v),w-9,y(v),'muted',11,'right')
    label(px(b.close),right,ly,col,contrast)
    readings(b)
    if(!cursor)return
    const color=cursor.locked?'gold':'muted'
    line(xx,top,xx,bottom,color,1,[4,4])
    label(local(b.closed),clamp(xx-63,1,right-126),h-12,cursor.locked?'gold':'p2',cursor.locked?contrast:'text',126)
    const yy=cursor.y
    const axis=axes.find(a=>a.start<=yy && yy<=a.end)
    if(axis){
      line(0,yy,right,yy,color,1,[4,4])
      if(Math.abs(yy-ly)>16)label(axis.read(yy),right,yy,'p2','text')
    }
  }
  return {step,right,historyRight,index,paint,colors}
}
