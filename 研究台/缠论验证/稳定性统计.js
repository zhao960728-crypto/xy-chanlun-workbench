// 展示单一平台、单一起点。原始信号的分组仅依赖发报当刻。窗口按 UTC 分钟左闭右开。
const Stability=(()=>{
  const markers=['分型初现','反向延伸','全部快验','正式确认']
  const segment=(r,x)=>x===2?r.branch!==2:r.branch===[1,0,-1,2][x]
  const family=k=>['','一','二','三','类二'][Math.abs(k)]
  const label=k=>family(k)+(k>0?'买':'卖')
  const group=(r,x)=>x==='全部'||x===(r.coin?'ETH':'BTC')||x===label(r.kind)||x===(Math.abs(r.kind)===4?'类二':family(r.kind)+'类')
  const ratio=(a,b)=>b?100*a/b:null
  const diff=(a,b)=>a==null||b==null?null:a-b
  const sum=(a,k)=>a.reduce((n,x)=>n+Number(k(x)),0)
  const fields={band:['上档','中档','下档','未分档'],votes:['0 票','1 票','2 票','3 票','未热'],
    volGroup:['放量','常量','缩量','未分档'],trendGroup:['顺向较强','拉锯','逆向较强','未分档'],
    regime:['下行','震荡','上行','未热'],branch:['反向延伸','分型初现','正式确认']}
  const familyList=['全部','一类','二类','类二','三类']
  function decode(payload){
    for(const slot of Object.keys(payload.streams)){
      payload.streams[slot]=payload.streams[slot].map(x=>Object.fromEntries(payload.fields.map((k,i)=>[k,x[i]])))
    }
    return payload
  }
  function select(records,scope){
    return records.filter(r=>group(r,scope.family)&&(scope.side===0||Math.sign(r.kind)===scope.side)&&
      (scope.coin===-1||r.coin===scope.coin)&&(scope.regime===9||r.regime===scope.regime))
  }
  function count(records,bounds,which){
    const [a,b]=bounds
    const pool=records.filter(r=>r.t>=a&&r.t<=b-240&&segment(r,which))
    const n=pool.length,y=sum(pool,r=>r.win),ok=sum(pool,r=>r.outcome>0),late=sum(pool,r=>r.late)
    return {n,y,p:ratio(y,n),confirmed:which===3?null:ratio(ok,n),ok,late:ratio(late,n)}
  }
  function series(records,ends,span){
    // 每个 116 天窗口单独留 240 分钟。窗口相互重叠，不能加总或当成独立观察。
    const result=ends.map(b=>({b,branch:[]}))
    for(const j of [0,1,2,3]){
      const pool=records.filter(r=>segment(r,j))
      let left=0,right=0,y=0
      for(const out of result){
        while(right<pool.length&&pool[right].t<=out.b-240)y+=pool[right++].win
        while(left<right&&pool[left].t<out.b-span)y-=pool[left++].win
        out.branch.push({n:right-left,y,p:ratio(y,right-left)})
      }
    }
    return result
  }
  function byAxis(records,bounds,branch,axis){
    return fields[axis].map((name,i)=>{
      const data=records.filter(r=>r[axis]===(axis==='regime'?i-1:i))
      return {name,...count(data,bounds,branch)}
    })
  }
  function stageGaps(records,period,stage){
    const [top,,low]=byAxis(records,period,stage,'band')
    return {top,low,gap:diff(top.p,low.p),late:diff(top.late,low.late)}
  }
  function policy(info,slot,period,subset,name){
    const k=[slot,period,subset,name].join('/')
    const row=info.summary[k]
    if(!row)throw Error(k+' 分组缺失')
    const [n,y,ok,m,covered,minutes,core,good,lost,e,l]=row
    const scores=[ratio(y,n),ratio(ok,n),ratio(covered,m),m?minutes/m:null,ratio(good,core)]
    return {name,n,y,ok,m,covered,minutes,core,good,lost,e,l,scores,values:row}
  }
  function comparison(info,slot,period,subset){
    const changes=info.plans.map(name=>policy(info,slot,period,subset,name))
    const q=changes[0]
    for(const x of changes){
      if(x.m!==q.m||x.core!==q.core)throw Error('正式点分母不一致')
      x.more=x.covered-q.covered;x.added=x.more+x.lost
      x.joint=x.good-q.good
      x.delta=x.scores.map((v,j)=>diff(v,q.scores[j]))
      x.ci=info.metrics.map((m,j)=>{
        if(subset!=='全部'||x.name==='Q')return null
        const band=info.errors[[slot,period,subset,x.name,m].join('/')]
        if(!band||Math.abs(band[0]-x.delta[j])>.000002)throw Error(x.name+' 区间与逐号不符')
        return band
      })
    }
    return changes
  }
  return {decode,count,series,select,byAxis,stageGaps,policy,comparison,fields,markers,familyList,segment,group,ratio,diff}
})()
if(typeof document==='undefined')globalThis.XYStable=Stability
