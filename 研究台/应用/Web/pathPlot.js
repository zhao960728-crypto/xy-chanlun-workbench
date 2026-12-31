import { $, local, px, time, pct } from './common.js'
import { gateIndex, spanName } from './lens.js'
import { priceRange } from './calibration.js'

const bound=(v,a,b)=>Math.max(a,Math.min(v,b))
const path=points=>points.map(([x,y],i)=>(i?'L':'M')+x.toFixed(2)+' '+y.toFixed(2)).join(' ')
const label=(x,y,content,cls='',anchor='start')=>`<text x="${x}" y="${y}" class="${cls}" text-anchor="${anchor}" dominant-baseline="middle">${content}</text>`
const line=(x1,y1,x2,y2,cls)=>`<line x1="${x1}" x2="${x2}" y1="${y1}" y2="${y2}" class="${cls}"/>`
const dot=(x,y,r,cls)=>`<circle cx="${x}" cy="${y}" r="${r}" class="${cls}"/>`

// 每列单独取分位。图的右半部只画历史分布、用户选中的历史样本及复盘时已有的实收。
export function mountProjection(d,signal){
  const el=$('pathPlot'),chart=$('pathSvg'),tip=$('pathTip')
  const {projection:p,pulse:{gates},current:r,follow:f}=d
  const n=p.horizon,stepMs=d.tf*60000,price=r.close
  const seen=f?.prices||[]
  const overlay=(id,name)=>$(id)?.getAttribute('aria-pressed')==='true'?d.calibration[name].bands:[]
  let filter=null,sample=null,geom,hover
  function draw(){
    const w=chart.clientWidth,h=chart.clientHeight
    if(!w || !h)return
    const small=w<540,left=small?5:12,right=w-(small?66:83),top=32,foot=h-30
    const cut=left+(right-left)*(small?.43:n>=12?.47:.54)
    const candles=d.candles.slice(-(small?16:w<800?28:38))
    const count=candles.length
    const sx=(cut-left)/Math.max(8,count),dx=(right-cut)/n
    const x=i=>cut+i*(i<0?sx:dx)
    const selected=sample!=null?[p.samples[sample]]:filter==='regime'?d.environment.comparable.indices.map(i=>p.samples[i]):
      filter!=null?p.samples.filter(s=>s.first===filter):[]
    const traces=selected.map(row=>{
      const values=[price]
      for(const step of row.steps){
        const next=price+step*d.atr
        if(!(next>0))break
        values.push(next)
      }
      return values
    })
    const recent=$('recentDisplay')?.getAttribute('aria-pressed')==='true'?d.recent.bands:[]
    const calibrated=overlay('pulseDisplay','selected'),base=overlay('localDisplay','local')
    const all=[price,...candles.flatMap(b=>[b.low,b.high]),...p.bands.flatMap(b=>[b.p10,b.p90]),
      ...calibrated.concat(base).flatMap(b=>[b.p10,b.p90]),
      ...seen.map(b=>b.close),...(gates?[gates.low,gates.high]:[]),...traces.flat(),...recent.flatMap(b=>[b.p10,b.p90])]
    const hi=Math.max(...all),lo=Math.min(...all),spread=Math.max(hi-lo,price*.0005)
    const max=hi+spread*.09,min=lo-spread*.09
    const y=v=>top+(max-v)/(max-min)*(foot-top)
    geom={x,y,cut,dx,sx,first:1-count,right,top,foot,candles,w}
    chart.setAttribute('viewBox',`0 0 ${w} ${h}`)
    const ink=[]
    const poly=(key,levels=p.bands)=>[[cut,y(price)],...levels.map(b=>[x(b.step),y(b[key])])]
    const area=(a,b,cls)=>`<path class="${cls}" d="${path([...poly(a),...poly(b).reverse()])}Z"/>`
    ink.push(`<defs><clipPath id="pathArea"><rect x="0" y="${top-4}" width="${right+4}" height="${foot-top+8}"/></clipPath></defs>`,
      `<rect class="future-field" x="${cut}" y="0" width="${w-cut}" height="${h}"/>`,
      label(left+4,14,small?'已收盘':'已收盘 · '+candles.length+' 根','tag'),
      label(right-3,14,(f?'复盘':'历史推演')+' · '+spanName(n*d.tf)+(small?'':' · 横轴单独缩放'),'tag forward','end'))
    const ticks=5,labels=[]
    for(let k=0;k<=ticks;k++){
      const yy=top+k*(foot-top)/ticks
      ink.push(line(0,yy,right,yy,'grid'))
      labels.push({y:yy,v:max-(max-min)*k/ticks})
    }
    const historyTicks=small?[1-count]:[1-count,Math.round((1-count)/2)]
    for(const k of historyTicks){
      if(k===0||x(k)>cut-72)continue
      ink.push(line(x(k),top,x(k),foot,'grid'),label(Math.max(4,x(k)),h-12,time(r.closed+k*stepMs).slice(d.tf>=60?0:6,d.tf>=60?5:11),'','start'))
    }
    for(let k=n;k>0;k-=Math.max(1,Math.ceil(54/dx))){
      if(x(k)-cut<(small?46:54))continue
      ink.push(line(x(k),top,x(k),foot,'grid'),label(x(k),h-12,'+'+k+' 根','','middle'))
    }
    ink.push('<g clip-path="url(#pathArea)">')
    if(p.bands.length){
      ink.push(area('p10','p90','outer-band'),area('p25','p75','inner-band'),
        `<path class="bound" d="${path(poly('p10'))}"/><path class="bound" d="${path(poly('p90'))}"/>`)
    }
    if(recent.length)for(const key of ['p10','p90'])
      ink.push(`<path class="recent-edge" d="${path(poly(key,recent))}"/>`)
    for(const [levels,cls] of [[calibrated,'pulse-edge'],[base,'local-edge']]){
      if(!levels.length)continue
      for(const key of ['p10','p90'])
        ink.push(`<path class="${cls}" d="${path(poly(key,levels))}"/>`)
    }
    const cw=bound(sx*.6,1.6,10)
    candles.forEach((b,i)=>{
      const cx=x(i+1-count),col=b.close>=b.open?'rising':'falling'
      ink.push(line(cx,y(b.high),cx,y(b.low),col),
        `<rect x="${cx-cw/2}" y="${y(Math.max(b.close,b.open))}" width="${cw}" height="${Math.max(1,Math.abs(y(b.close)-y(b.open)))}" class="${col}"/>`)
    })
    for(const [j,values] of traces.entries()){
      const side=selected[j].first
      ink.push(`<path class="trace-path ${side>0?'up':side<0?'down':'flat'}" style="opacity:${sample!=null?.96:Math.min(.5,3/traces.length)};stroke-width:${sample!=null?2:1}" d="${path(values.map((v,k)=>[x(k),y(v)]))}"/>`)
    }
    if(gates){
      for(const [v,cls,side] of [[gates.high,'gate-hi',1],[gates.low,'gate-lo',-1]]){
        const anchor=gateIndex(candles,count-1,gates,side)
        const start=anchor==null?left:x(anchor+1-count)
        ink.push(line(start,y(v),right,y(v),cls))
        if(anchor!=null)ink.push(dot(start,y(v),2.5,cls))
      }
    }
    ink.push(line(cut,top-6,cut,foot,'divider'),line(cut,y(price),right,y(price),'reference'))
    const last=p.bands.at(-1)
    const median=$('medianDisplay').getAttribute('aria-pressed')==='true'
    if(last&&median){
      ink.push(`<path class="q50" d="${path(poly('median'))}"/>`,dot(right,y(last.median),3,'median'))
    }
    if(seen.length){
      const points=[[cut,y(price)],...seen.map((b,k)=>[x(k+1),y(b.close)])]
      ink.push(`<path d="${path(points)}" class="actual"/>`)
      points.slice(1).forEach(([u,v])=>ink.push(dot(u,v,n>12?2.3:3.1,'seen')))
    }
    ink.push(dot(cut,y(price),4,'origin'),'</g>')
    if(!last && !calibrated.length && !f && right-cut>106)ink.push(label((cut+right)/2,top+19,'分布待样本','tag','middle'))
    const axes=[]
    if(gates)axes.push([gates.high,'upper'],[gates.low,'lower'])
    if(last&&median)axes.push([last.median,'median'])
    else if(last)axes.push([last.p10,'limit'],[last.p90,'limit'])
    if(seen.length)axes.push([seen.at(-1).close,'seen'])
    if(!axes.length)axes.push([price,'seen'])
    axes.sort((a,b)=>b[0]-a[0])
    const centers=axes.map(([v],i)=>Math.max(y(v),top+i*20))
    for(let j=1;j<centers.length;j++)centers[j]=Math.max(centers[j],centers[j-1]+20)
    for(let j=centers.length-1;j>=0;j--)centers[j]=Math.min(centers[j],j===centers.length-1?foot:centers[j+1]-20)
    axes.forEach(([v,cls],j)=>{
      ink.push(line(right+2,y(v),right+9,centers[j],'join '+cls),label(w-4,centers[j],px(v),'axis '+cls,'end'))
    })
    for(const item of labels){
      if(centers.every(c=>Math.abs(c-item.y)>17))ink.push(label(w-4,item.y,px(item.v),'','end'))
    }
    ink.push(label(cut,h-12,small?local(r.closed).slice(11):time(r.closed),'tag','middle'),
      '<g id="probe" visibility="hidden"></g>')
    chart.innerHTML=ink.join('')
    if(hover!=null)inspect(hover)
  }
  function inspect(index){
    if(!geom)return
    const {x,y,top,foot,w,candles,first}=geom
    hover=bound(index,first,n)
    const xx=x(hover),v=hover>0?p.bands[hover-1]:null,b=hover<=0?candles[hover-first]:null,a=seen[hover-1]
    const median=$('medianDisplay').getAttribute('aria-pressed')==='true'
    const ref=$('recentDisplay')?.getAttribute('aria-pressed')==='true'?d.recent?.bands[hover-1]:null
    const adjusted=overlay('pulseDisplay','selected')[hover-1],base=overlay('localDisplay','local')[hover-1]
    const single=hover>0&&sample!=null?price+p.samples[sample].steps[hover-1]*d.atr:null
    const value=b?.close??a?.close??(median?v?.median:null)
    const probe=$('probe')
    probe.setAttribute('visibility','visible')
    probe.innerHTML=line(xx,top,xx,foot,'probe')+(value!=null?dot(xx,y(value),4,'origin'):'')
    const date=local(r.closed+hover*stepMs)
    tip.innerHTML=`<b>${hover>0?'第 '+hover+' 根 · ':hover===0?'起点 · ':''}${date}</b>`+
      (b?`开 ${px(b.open)}　收 ${px(b.close)}<br>高 ${px(b.high)}　低 ${px(b.low)}`:
        (v?`P10–90　${px(v.p10)} – ${px(v.p90)}<br>P25–75　${px(v.p25)} – ${px(v.p75)}`+
        (median?`<br>中位　${px(v.median)}　${pct(v.median/price-1)}`:''):'历史分布暂不可用')+
        (ref?`<br>近期 P10–90　${px(ref.p10)} – ${px(ref.p90)}`:'')+
        (adjusted?`<br>校准 P10–90　${priceRange(adjusted)}`:'')+
        (base?`<br>仅本币 P10–90　${priceRange(base)}`:'')+
        (single!=null?`<br>样本映射　${px(single)}`:'')+
        (a?`<br>实收　${px(a.close)}　${pct(a.close/price-1)}`:''))
    tip.hidden=false
    tip.style.left=bound(xx<w*.53?xx+12:xx-tip.offsetWidth-12,4,w-tip.offsetWidth-4)+'px'
  }
  function hide(){
    hover=null
    tip.hidden=true
    $('probe')?.setAttribute('visibility','hidden')
  }
  chart.onpointermove=e=>{
    if(!geom)return
    const xx=e.clientX-chart.getBoundingClientRect().left-geom.cut
    inspect(Math.round(xx/(xx<0?geom.sx:geom.dx)))
  }
  chart.onpointerleave=el.onblur=hide
  el.onkeydown=e=>{
    if(e.key==='Escape'){e.stopPropagation();hide();return}
    if(!['ArrowLeft','ArrowRight'].includes(e.key))return
    e.stopPropagation();e.preventDefault()
    inspect((hover??0)+(e.key==='ArrowLeft'?-1:1))
  }
  const observer=new ResizeObserver(draw)
  observer.observe(chart)
  signal.addEventListener('abort',()=>observer.disconnect(),{once:true})
  draw()
  return (side,index=null)=>{filter=side;sample=index;hide();draw()}
}
