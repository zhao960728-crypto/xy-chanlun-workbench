// 将 W1 逐条时钟接入真实页面计算函数，与 L2 的每个原起点分格独立对账。
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import assert from 'node:assert/strict'
globalThis.location={hash:''}
globalThis.sessionStorage={getItem:()=>''}
const {jointLeads,priceState}=await import('../应用/Web/priceReview.js')
const job=process.argv[2]
const M=60000,W=5*M,margin=48*W,thresholds=[5,10,15,20,30]
const full='全部',plans=['原快验','D1','R1','收盘越界','等到分型']
const phase={
  '长期':[['2021-01-01','2026-09-01']],'近期':[['2026-09-01','2026-12-26']],
  '迁移合并':[['2024-01-01','2025-01-01'],['2025-01-01','2025-08-18']],
  '共同前期':[['2025-12-01','2026-09-01']],'12月':[['2026-12-01','2026-12-26']],
  '2025年前段':[['2025-01-01','2025-08-18']],'9至11月':[['2026-09-01','2026-12-01']]
}
for(let y=2021;y<=2024;y++)phase[y+'年']=[[y+'-01-01',(y+1)+'-01-01']]
for(let m=9;m<=11;m++)phase[m+'月']=[['2026-'+String(m).padStart(2,'0')+'-01','2026-'+(m+1)+'-01']]
function* records(file){
  let buf=fs.readFileSync(file)
  if(file.endsWith('.gz'))buf=zlib.gunzipSync(buf)
  const rows=buf.toString('utf8').replace(/^\ufeff/,'').trimEnd().split(/\r?\n/)
  const head=rows.shift().split(',')
  for(const line of rows){
    const a=line.split(',')
    assert.equal(a.length,head.length)
    yield Object.fromEntries(head.map((k,i)=>[k,a[i]]))
  }
}
const key=(...a)=>a.join('|')
const table=new Map()
for(const r of records(path.join(job,'l2','提前且顺向分格.csv'))){
  if(r.偏移分钟==='0')table.set(key(r.平台,r.分期,r.点型,r.行情,r.方案),r)
}
assert.equal(table.size,5040)
function regime(c,i){
  if(i<73)return '未预热'
  let s=0
  for(let j=i-72;j<i;j++)s+=(c[j]-c[j-1])**2
  const v=s?(c[i-1]-c[i-73])/Math.sqrt(s):0
  return v>=1?'上行':v<=-1?'下行':'震荡'
}
let groups=0,official=0,issued=0
for(const v of ['OKX','Binance']){
  const src=path.join(job,v==='OKX'?'x1/phase/OKX/0':'phase/Binance/0')
  const files=path.join(job,'w1'+v[0])
  const strict=[],entries=[],paths=new Map(),outcomes=new Map()
  let first
  for(const coin of ['BTC','ETH']){
    const raw=fs.readFileSync(path.join(src,coin+'_bars.csv'),'utf8').trimEnd().split(/\r?\n/).slice(1)
    const close=raw.map(row=>+row.split(',')[4]),open=raw.map(row=>+row.split(',')[1])
    first=+raw[0].split(',')[0]+W
    for(const r of records(path.join(src,coin+'_formal.csv'))){
      const i=(+r.at-first)/W
      assert.equal(close[i],+r.close)
      const point=(+r.follow?'类二':['','一','二','三'][r.kind])+(+r.side===1?'买':'卖')
      const k=key(coin,r.id,r.follow,r.at)
      strict.push({key:k,at:+r.at,extreme:+r.extreme,price:+r.price,follow:+r.follow,id:r.id,ready:true,formal:true,point,state:regime(close,i)})
      if(i+6<close.length)paths.set(k,{at:+r.at+6*W,move:+r.side*(close[i+6]-open[i+1])})
      official++
    }
    const notices=new Map()
    for(const r of records(path.join(files,'0-'+coin+'-发报.csv.gz'))){
      if(!r.发报毫秒)continue
      const k=key(coin,r.编号,r.跟随,r.方案)
      assert(!notices.has(k))
      notices.set(k,{key:k,at:+r.发报毫秒,extreme:+r.极值毫秒,price:+r.极值价,id:r.编号,follow:+r.跟随,ready:true,plan:r.方案})
    }
    for(const r of records(path.join(files,'0-'+coin+'-计价.csv.gz'))){
      const k=key(coin,r.编号,r.跟随,r.方案),n=notices.get(k)
      assert.equal(n.at,+r.发报毫秒)
      if(r.处置毫秒)outcomes.set(k,{at:+r.处置毫秒,status:r.处置})
      if(r.终点)paths.set(k,{at:n.at+6*W,move:+r.方向bp})
      entries.push(n)
      notices.delete(k)
      issued++
    }
    assert.equal(notices.size,0)
  }
  const view={width:W,tf:5,priceLog:{first},paths,outcomes,waitOutcomes:outcomes,waitPaths:paths}
  for(const [term,ranges] of Object.entries(phase)){
    const bins=new Map()
    for(const [a,b] of ranges){
      // 桌面使用左开右闭，测试前移一毫秒与研究的左闭右开对齐。
      const from=Date.parse(a)-1,closed=Date.parse(b)-1
      const inside=r=>r.at>from && r.at<=closed,atCut=r=>priceState(view,r,closed)
      const events=entries.filter(inside).map(atCut)
      const lookup=new Map(plans.map(p=>[p,events.filter(e=>e.r.plan===p)]))
      const points=strict.filter(inside).map(atCut)
      for(const pt of [full,'一买','一卖','二买','二卖','类二买','类二卖','三买','三卖']){
        for(const state of [full,'上行','震荡','下行']){
          const official=points.filter(({r})=>(pt===full||r.point===pt)&&(state===full||r.state===state))
          for(const p of plans){
            const name=key(v,term,pt,state,p)
            const data=jointLeads(view,{closed},from,official,lookup.get(p))
            const prev=bins.get(name)??Array(11).fill(0)
            bins.set(name,[data.total,...data.covered,...data.forward].map((n,i)=>prev[i]+n))
          }
        }
      }
    }
    for(const [label,result] of bins){
      const r=table.get(label)
      const target=[+r.共同正式,...thresholds.map(m=>+r['早'+m+'分']),...thresholds.map(m=>+r['早'+m+'分且顺向'])]
      assert.deepEqual(result,target,label)
      table.delete(label)
      groups++
    }
  }
}
assert.equal(table.size,0)
// 边界、平价、同号不同极值、复本和缺口，均为构造检查，不混入市场样本。
const at=margin*4,closed=at+margin,empty=Array(5).fill(0)
const f={id:'unit',follow:0,at,price:100,extreme:at-margin,ready:true,formal:true}
const e={r:{...f,at:at-10*M,formal:false},hit:true,mature:true,known:{at},path:{move:.01}}
const total=[1,1,0,0,0],zero={total:0,covered:empty,forward:empty}
const verify=(list=[e],gaps=[],cut=closed,from=0)=>jointLeads({gaps,width:W,priceLog:{first:W}},{closed:cut},from,[{r:f,mature:true}],list)
assert.deepEqual(verify(),{total:1,covered:total,forward:total})
assert.deepEqual(verify([e,e]),verify())
assert.deepEqual(verify([{...e,path:{move:0}}]),{total:1,covered:total,forward:empty})
assert.deepEqual(verify([{...e,r:{...e.r,price:99}}]),{total:1,covered:empty,forward:empty})
assert.deepEqual(verify([e],[],closed-1),zero)
assert.deepEqual(verify([e],[],closed,at-margin),zero)
assert.deepEqual(verify([e],[{start:at-margin-1,end:at-margin}]),verify())
assert.deepEqual(verify([e],[{start:at-margin,end:at-margin+M}]),zero)
assert.deepEqual(verify([e],[{start:closed-1,end:closed+M}]),zero)
assert.deepEqual(verify([e],[{start:closed,end:closed+M}]),verify())
console.log('JOINT_BOARD_PASS',groups,groups*11,official,issued,'boundary',10)
