// 与桌面分开实现的历史统计。t 以 UTC 分钟计，价格以百分之一美元计。
// 分段 [a,b)，原极值确认、提前覆盖、价格三者各自保持既定分母。
const Replay=(()=>{
  const missing=-2147483648
  const families=['全部点型','一类','二类','三类','跟随类二']
  const branches=['反向延伸','分型初现','正式确认']
  const bands=['上档','中档','下档','未分档']
  const groups={band:bands,market:bands,positive:['上档且正值','上档非正','中档','下档','未分档'],votes:['3 周期同向','2 周期同向','1 周期同向','0 周期同向','未分档'],
    volGroup:['放量','常量','缩量','未分档'],trendGroup:['顺向较强','拉锯','逆向较强','未分档']}
  const direction=r=>r.kind>0?1:-1
  const family=r=>Math.abs(r.kind)
  const typename=r=>['','一','二','三','跟随类二'][family(r)]+(r.kind>0?'买':'卖')
  const field=(r,k)=>k==='positive'?(r.band===0?(r.score>0?0:1):r.band+1):k==='votes'?(r.votes===4?4:3-r.votes):r[k]
  const coin=r=>r.coin?'ETH':'BTC'
  const isHit=r=>r.outcome>0
  const isUp=r=>(r.finish-r.entry)*direction(r)>0
  const bp=r=>(r.finish-r.entry)*direction(r)/r.entry*10000
  const when=r=>r.t+r.outcome
  const id=r=>coin(r)+'-USDT-SWAP/5m/L0/'+(r.leg*60000)+'/'+(family(r)===4?'2S':family(r))+(r.kind>0?'B':'S')
  const link=(r,t)=>[r.coin,r.kind,r.leg,r.follow,r.t-r.age,r.price,t].join('/')
  const sum=(a,f)=>a.reduce((x,r)=>x+f(r),0)
  function ints(bytes,n,fields){
    if(bytes.length!==4*fields*n)throw Error('回放表长度不符')
    const columns=[]
    for(let k=0;k<fields;k++){
      const v=new Int32Array(n)
      const start=k*4*n
      for(let j=0;j<4;j++)for(let i=0;i<n;i++)v[i]|=bytes[start+j*n+i]<<(j*8)
      columns.push(v)
    }
    return columns
  }
  function metadata(bytes,k,index){
    const n=index.slots[k].count
    const seq=ints(bytes,n,index.keys.length)
    const rows=Array.from({length:n},()=>({}))
    index.keys.forEach((key,j)=>{
      const column=seq[j]
      for(let i=0;i<n;i++)rows[i][key]=column[i]===missing?null:column[i]
    })
    for(const r of rows)r.year=new Date(r.t*60000).getUTCFullYear()
    return rows
  }
  function bars(bytes,k,index){
    const n=index.slots[k].candles
    const [o,h,l,c,v]=ints(bytes,n,5)
    for(let i=0;i<n;i++){
      if(i)o[i]+=c[i-1]
      h[i]+=o[i];l[i]+=o[i];c[i]+=o[i]
    }
    return {o,h,l,c,v}
  }
  function aggregate(rows,selection){
    const {a,b,coin,kind,side,stage,regime,axis}=selection
    const source=[],official=new Set(),linked=new Set()
    const primary=stage==='formal'
    let core=0
    for(const r of rows){
      if(r.t<a || r.t>=b || coin>=0 && r.coin!==coin || kind && family(r)!==kind || side && direction(r)!==side)continue
      if(r.branch===2){
        official.add(link(r,r.t))
        if(r.t>=a+240 && r.t<b-240)core++
      }
      if(r.branch!==2 && isHit(r) && when(r)<b)linked.add(link(r,when(r)))
      if(regime!=='all' && r.regime!==Number(regime))continue
      if(primary?r.branch!==2:r.branch===2 || stage==='turn'&&r.branch!==1 || stage==='ext'&&r.branch!==0)continue
      source.push(r)
    }
    function describe(items,name){
      const mature=items.filter(r=>r.t<=b-240)
      const n=mature.length
      const covered=primary?items.filter(r=>linked.has(link(r,r.t))):items.filter(r=>isHit(r) && when(r)<b && official.has(link(r,when(r))))
      const joint=primary?[]:covered.filter(r=>r.outcome>=10&&when(r)>=a+240&&when(r)<b-240&&isUp(r))
      const late=mature.filter(r=>r.late!=null)
      return {name,mature,n,good:sum(mature,isUp),mean:n?sum(mature,bp)/n:null,late:sum(late,r=>r.late),lateN:late.length,
        turn:sum(mature,r=>r.branch===1),hit:sum(mature,isHit),count:items.length,cov:covered.length,early:joint.length,
        ahead:official.size?sum(covered,r=>r.outcome)/official.size:null,
        lag:items.length?sum(items,r=>r.age-5)/items.length:null}
    }
    const split=groups[axis].map((name,i)=>describe(source.filter(r=>field(r,axis)===i),name))
    const top=split[0],bottom=split.at(-2)
    const cells=new Map()
    for(const [i,d] of [top,bottom].entries()){
      for(const r of d.mature){
        const group=[r.kind,r.branch,r.coin,r.year].join('-')
        if(!cells.has(group))cells.set(group,[0,0,0,0])
        const x=cells.get(group)
        x[i]++;x[i+2]+=Number(isUp(r))
      }
    }
    const comp={groups:0,up:0,down:0,gap:null}
    let all=0,weighted=0
    for(const [n,m,g,j] of cells.values()){
      if(!n||!m)continue
      comp.groups++;comp.up+=n;comp.down+=m
      const w=n*m/(n+m)
      all+=w;weighted+=(g/n-j/m)*w
    }
    if(all)comp.gap=weighted/all*100
    return {primary,den:official.size,core,comp,base:describe(source,'全部'),split,
      gap:top.n&&bottom.n?(top.good/top.n-bottom.good/bottom.n)*100:null}
  }
  // 仅供回顾已满 48 根的快验。确认时长是结果，不能用于发报时的分档。
  function tempo(d){
    const count=[0,0,0,0],success=[0,0,0]
    for(const r of d.mature){
      if(r.branch===2)throw Error('正式点不能计入快验确认分布')
      const m=r.outcome
      if(m>0){
        count[0]+=Number(m<=5);count[1]+=Number(m<=10);count[2]+=Number(m<=30);count[3]++
      }
      success[m>0?Number(m>5):2]+=Number(isUp(r))
    }
    const sizes=[count[0],count[3]-count[0],d.n-count[3]]
    return {count,success,sizes}
  }
  function curve(d,p){
    const values=Array(12).fill(0)
    for(const r of d.mature){
      if(r.stop<12||p.o[r.origin+1]!==r.entry||p.c[r.origin+6]!==r.finish)throw Error('历史定价不一致')
      for(let j=0;j<12;j++)values[j]+=Number((p.c[r.origin+j+1]-r.entry)*direction(r)>0)
    }
    return values
  }
  return {ints,metadata,bars,families,branches,bands,groups,field,coin,typename,aggregate,tempo,curve,bp,isHit,isUp,id,when,direction,family}
})()
if(typeof document==='undefined')globalThis.XYReplay=Replay
