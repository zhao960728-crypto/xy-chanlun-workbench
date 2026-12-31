// 用独立的逐桶价格和评分时界重新检查桌面快验分支和固定周统计、筛选与边界可见性。
import fs from 'node:fs'
import path from 'node:path'
import {createInterface} from 'node:readline'
import assert from 'node:assert/strict'
globalThis.location={hash:''}
globalThis.sessionStorage={getItem:()=>''}
const {priceWindow,priceState,focusPrice}=await import('../应用/Web/priceReview.js')
const W=300000, DAY=86400000, WEEK=7*DAY
const root=process.argv[2]
if(!root)throw Error('请指定复算方向的工作目录')
const all=fs.readdirSync(root).filter(s=>s.startsWith('app-')).sort()
assert.ok(all.length>0)
let quickChecks=0,firstCases=0
let windows=0, combinations=0, decisions=0, paid=0, prices=0, phase=0, gapTests=0
function states(raw) {
 const sorted=raw.slice().sort((a,b)=>a-b)
 return sorted.length?(sorted[Math.floor((sorted.length-1)/2)]+sorted[Math.floor(sorted.length/2)])/2:'—'
}
for(const folder of all)for(const coin of ['BTC','ETH']){
 const source=path.join(root,folder.slice(4))
 const d=JSON.parse(fs.readFileSync(path.join(root,folder,coin+'.json')))
 const view={width:W,priceLog:d,rows:[{openTime:d.first-W}],gaps:[],
   outcomes:new Map(d.outcomes.map(r=>[r.key,r])),paths:new Map(d.paths.map(r=>[r.key,r]))}
 assert.equal(d.splitVersion,'chan-split-1.0')
 const c=[],o=[]
 for await (const line of createInterface({input:fs.createReadStream(path.join(source,coin+'_bars.csv')),crlfDelay:Infinity})){
   if(!line || line.startsWith('open_ms') || line.startsWith('\ufeffopen_ms')) continue
   const b=line.split(',')
   assert.equal(+b[0],d.first+(c.length-1)*W)
   o.push(+b[1]);c.push(+b[4])
 }
 const end=d.first+(c.length-1)*W
 const eligible=[],quick=[],formal=[]
 const identity=(r,at)=>[r.id,r.follow,r.extreme,r.price,at].join('/')
 const trueRecords=new Set(d.notices.filter(r=>r.formal && r.ready).map(r=>identity(r,r.at)))
 const results=new Map()
 for(const r of d.notices){
   const i=(r.at-d.first)/W
   assert.equal(r.close,c[i])
   if(i+6<c.length){
     const p=view.paths.get(r.key)
     assert.equal(p.at,r.at+6*W)
     assert.equal(p.entry,o[i+1]);assert.equal(p.finish,c[i+6])
     const move=(c[i+6]-o[i+1])/o[i+1]*r.side
     assert.ok(Math.abs(move-p.move)<1.e-12)
     prices++
     results.set(r.key,move)
   } else assert(!view.paths.has(r.key))
   if(r.quick && r.ready){
     assert.equal(r.origin,r.at)
     assert.equal(typeof r.extension,'boolean')
     const branch=r.extension?'quickExt':'quickTurn'
     assert.equal(focusPrice([r]),r.watch?'watch':branch)
     const event=view.outcomes.get(r.key)
     const at=event?.status==='原极值确认'?event.at:null
     if(at!=null){
       assert.ok(at>r.at && at<=r.at+48*W)
       assert.ok(trueRecords.has(identity(r,at)))
     }
     quick.push({...r,due:at}); firstCases++
   }
   if(r.formal&&r.ready)formal.push(r)
   if(!r.formal){assert.equal(r.split,null);continue}
   decisions++
   assert.equal(r.seen,r.at)
   const labelBegin=d.first+(300+6)*W
   const monday=Math.floor((r.at+3*DAY)/WEEK)*WEEK-3*DAY
   const has52=monday-52*WEEK>=labelBegin
   assert.equal(r.split!=null,has52)
   if(!has52)continue
   assert.equal(r.trained,monday-W)
   assert.equal(r.aligned,r.score>0)
   assert.equal(r.split.both,Math.min(r.split.earlier,r.split.later)>0)
   eligible.push(r)
   assert.equal(priceState(view,r,r.at-W),null)
   for(const k of [0,5,6,47,48]){
     if(r.at+k*W>end)continue
     const sample=priceState(view,r,r.at+k*W)
     assert.equal(!!sample.path,k>=6);assert.equal(sample.mature,k>=48)
     assert.equal(sample.hit,false)
     phase++
   }
 }
 paid+=eligible.length
 const tests=new Set([d.first,end])
 for(const r of [eligible[0],eligible.at(-1),eligible.find(x=>x.split.both),eligible.find(x=>x.split.both&&!x.aligned),eligible.find(x=>x.split.both&&x.split.annual<=0)]){
   if(!r) continue
   for(const n of [-1,0,5,6,47,48]) if(r.at+n*W<=end)tests.add(r.at+n*W)
 }
 for(let t=end-54*DAY;t>d.first;t-=181*DAY)tests.add(t)
 const checks=[
  ['base52',r=>true],['same52',r=>r.score>0],
  ['annual52',r=>r.split.annual>0],['both52',r=>r.split.earlier>0 && r.split.later>0]
 ]
 for(const closed of tests){
   const more=closed===end || closed===eligible[0]?.at || closed===eligible.at(-1)?.at
   const first=closed-W*Math.min(799,(closed-d.first)/W)-W
   view.rows[0].openTime=first
   for(const range of ['chart','30','90']){
     const start=range==='chart'?first:closed-Number(range)*DAY
     const active=quick.filter(r=>r.at>start&&r.at<=closed)
     const visible=formal.filter(r=>r.at>start&&r.at<=closed)
     const recent=eligible.filter(r=>r.at>start&&r.at<=closed)
     for(const side of more?[0,-1,1]:[0])for(const kind of more?[0,1,2,3,4]:[0]){
       const actual=priceWindow(view,{closed},range,String(side),String(kind))
       assert.equal(actual.from,start)
       const ref=recent.filter(r=>(!side || side===r.side)&&(!kind || (r.follow===0?r.kind:4)===kind))
       const match=r=>(!side || side===r.side)&&(!kind || (r.follow===0?r.kind:4)===kind)
       const targets=new Set(visible.filter(match).map(r=>identity(r,r.at)))
       const branchKeys=['quickAll','quickExt','quickTurn']
       const pool=active.filter(match)
       for(const [idx,key] of branchKeys.entries()){
         const out=actual.branches[idx]
         const rows=idx===0?pool:pool.filter(r=>r.extension===(idx===1))
         const m=rows.filter(r=>r.at+48*W<=closed)
         const favorable=m.filter(r=>results.get(r.key)>0).length
         const ahead=m.filter(r=>r.due!=null).map(r=>(r.due-r.at)/W)
         const cover=rows.filter(r=>r.due!=null&&targets.has(identity(r,r.due))).map(r=>(r.due-r.at)/W)
         assert.equal(out.flag,key)
         assert.deepEqual(rows.map(r=>r.key),out.list.map(s=>s.r.key))
         assert.deepEqual(m.map(r=>r.key),out.mature.map(s=>s.r.key))
         assert.equal(out.favorable,favorable)
         assert.equal(out.strict,targets.size);assert.equal(out.hits.length,ahead.length)
         assert.equal(out.lead,states(ahead))
         assert.equal(out.cover,cover.length)
         assert.equal(out.ahead,targets.size?cover.reduce((x,y)=>x+y,0)/targets.size:null)
         if(m.length)assert.ok(Math.abs(out.mean-m.reduce((x,r)=>x+1.e4*results.get(r.key),0)/m.length)<1e-8)
         else assert.equal(out.mean,null)
         quickChecks++
       }
       for(const k of ['list','mature','hits']){
         assert.equal(actual.branches[1][k].length+actual.branches[2][k].length,actual.rows[1][k].length)
       }
       windows++
       for(const [idx,[flag,take]] of checks.entries()){
         const out=actual.split[idx]
         const rows=ref.filter(take),m=rows.filter(r=>r.at+48*W<=closed)
         const expected=m.map(r=>results.get(r.key))
         assert.equal(out.flag,flag);assert.equal(out.strict,ref.length);assert.equal(out.cover,rows.length)
         assert.deepEqual(out.list.map(x=>x.r.key),rows.map(r=>r.key))
         assert.deepEqual(out.mature.map(x=>x.r.key),m.map(r=>r.key))
         assert.equal(out.favorable,expected.filter(v=>v>0).length)
         assert.equal(out.delay,states(rows.map(r=>(r.at-r.extreme)/W-1)))
         if(m.length)assert.ok(Math.abs(out.mean-expected.reduce((x,y)=>x+y*1.e4,0)/m.length)<1.e-8)
         else assert.equal(out.mean,null)
         combinations++
       }
     }
   }
 }
 if(eligible.length>1){
   const r=eligible[0], due=r.at+48*W
   for(const n of [0,5,6,47,48,49]){
     const t=r.at+n*W
     view.gaps=[{start:t,end:t+W}]
     const s=priceState(view,r,due+W)
     assert.equal(s.gap,n<48)
     assert.equal(s.mature,n>=48)
     gapTests++
   }
 }
 console.log(folder,coin,c.length,eligible.length,tests.size)
}
console.log({windows,combinations,decisions,paid,prices,phase,gapTests,quickChecks,firstCases})
console.log('BRANCH_AND_FIXED_52_DESKTOP_WINDOWS_OK')
