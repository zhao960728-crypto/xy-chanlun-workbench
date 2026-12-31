// 同一信号的早报与原 Q 各自独立，所有比较都从实际发报收盘起算。
const CloseData=(()=>{
  const kind=['全部点型','一类','二类','三类','跟随类二']
  const type=r=>kind[Math.abs(r.k)].replace(/^([一二三])类$/,'$1')+(r.k>0?'买':'卖')
  const coin=r=>r.c?'ETH':'BTC'
  const id=r=>coin(r)+'-USDT-SWAP/5m/L0/'+r.leg*60000+'/'+(Math.abs(r.k)===4?'2S':Math.abs(r.k))+(r.k>0?'B':'S')
  const key=r=>[r.c,r.t,r.k,r.leg,r.follow].join('-')
  const target=r=>[r.c,r.k,r.leg,r.follow,r.extreme,r.price,r.t+r.lead].join('/')
  const win=(r,i=5)=>((i<28?r.sign0:r.sign1)>>(i%28))&1
  const ratio=(n,d)=>d?100*n/d:null
  const delta=(x,y)=>x==null||y==null?null:x-y
  const sum=(a,f)=>a.reduce((v,r)=>v+Number(f(r)),0)
  const gates=[1,2,3,4,5,10,15,20,30]
  function parse(json,index){
    const [data,examples]=JSON.parse(json)
    const rows=data.map(r=>Object.fromEntries(index.fields.map((k,j)=>[k,r[j]])))
    return {rows,examples}
  }
  function eligible(r,s){
    return (s.c<0||r.c===s.c)&&(!s.kind||Math.abs(r.k)===s.kind)&&(!s.side||Math.sign(r.k)===s.side)
  }
  function collect(data,s,light=false){
    const [a,b]=s.bounds,extra=[],q=[],test=[],formal=[]
    for(const r of data.rows){
      if(r.t<a||r.t>=b||!eligible(r,s))continue
      if(r.mode&8){formal.push(r);continue}
      if(r.mode&1)q.push(r)
      if(r.mode&s.plan){
        test.push(r)
        if(r.used)extra.push(r)
      }
    }
    const m=formal.length,core=sum(formal,r=>r.t>=a+240&&r.t<b-240)
    function metrics(items){
      const ready=items.filter(r=>r.t<=b-240)
      const n=ready.length,good=sum(ready,r=>win(r)),ok=sum(ready,r=>r.status===1)
      const early=items.filter(r=>r.status===1&&r.t+r.lead<b)
      const common=early.filter(r=>r.t+r.lead>=a+240&&r.t+r.lead<b-240)
      const totals=light?null:gates.map(k=>[k,sum(early,r=>r.lead>=k),sum(common,r=>r.lead>=k),sum(common,r=>r.lead>=k&&win(r))])
      return {items,n,ready,good,ok,early,totals,p:ratio(good,n),confirm:ratio(ok,n),cover:ratio(early.length,m),
        lead:m?sum(early,r=>r.lead)/m:null,late:ratio(sum(ready,r=>win(r,29)),n),later:ratio(sum(ready,r=>win(r,54)),n),
        joint:sum(common,r=>r.lead>=10&&win(r))}
    }
    const old=metrics(q),trial=metrics(test),added=metrics(extra)
    const result={old,trial,added,m,core,price:delta(trial.p,old.p),confirm:delta(trial.confirm,old.confirm),
      cover:delta(trial.cover,old.cover),ahead:delta(trial.lead,old.lead),joint:trial.joint-old.joint}
    if(!light){
      const a=new Set(old.early.map(target)),b=new Set(trial.early.map(target))
      if(a.size!==old.early.length||b.size!==trial.early.length)throw Error('重复覆盖')
      result.gained=sum(trial.early,r=>!a.has(target(r)))
      result.lost=sum(old.early,r=>!b.has(target(r)))
      result.formal=formal
    }
    return result
  }
  function grid(seq){
    if(!seq.length)return Array(55).fill(null)
    return Array.from({length:55},(_,i)=>ratio(sum(seq,r=>win(r,i)),seq.length))
  }
  return {kind,type,coin,id,key,target,win,ratio,delta,sum,gates,parse,collect,grid}
})()
if(typeof document==='undefined')globalThis.XYClose=CloseData
