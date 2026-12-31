// 桌面价格核验的两个等待视图。核验截至某一时钟后才出现的正式结果和六根价格。
import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'
globalThis.location={hash:''}
globalThis.sessionStorage={getItem:()=>''}
const {priceWindow,priceButton,priceState}=await import('../应用/Web/priceReview.js')
const {prepareBoard}=await import('../应用/Web/boardData.js')
const [board,source]=process.argv.slice(2)
const W=300000,M=60000
const lines=fs.readFileSync(path.join(source,'方案.csv'),'utf8').replace(/^\ufeff/,'').trim().split(/\r?\n/)
const head=lines.shift().split(',')
const tables=lines.map(line=>{
  const fields=line.split(',')
  return Object.fromEntries(head.map((k,i)=>[k,fields[i]]))
})
const windows=[
 ['长期','2021-01-01','2026-09-01'],['近期','2026-09-01','2026-12-26'],
 ['共同前期','2025-12-01','2026-09-01'],['12月','2026-12-01','2026-12-26'],
 ['2021年','2021-01-01','2022-01-01'],['2022年','2022-01-01','2023-01-01'],
 ['2023年','2023-01-01','2024-01-01'],['2024年','2024-01-01','2025-01-01'],
 ['2025年前段','2025-01-01','2025-08-18'],['9至11月','2026-09-01','2026-12-01'],
 ['9月','2026-09-01','2026-10-01'],['10月','2026-10-01','2026-11-01'],['11月','2026-11-01','2026-12-01']
]
let records=0,checks=0,groups=0
const main=['原快验','D1','等到分型']
const val=(x,y)=>assert.ok(Math.abs(Number(x)-Number(y))<1e-5,[x,y].join(' / '))
const index=a=>new Map(a.map(v=>[v.key,v]))
for(const venue of ['OKX','Binance']){
  const views=['BTC','ETH'].map(coin=>{
    const root=path.join(board,venue)
    const priceLog=JSON.parse(fs.readFileSync(path.join(root,coin+'.json')))
    const priceTiming=JSON.parse(fs.readFileSync(path.join(root,coin+'_timing.json')))
    assert.equal(priceTiming.version,'chan-timing-1.0')
    const v={width:W,tf:5,rows:[{openTime:0}],priceLog,priceTiming,
      outcomes:index(priceLog.outcomes),paths:index(priceLog.paths),
      waitOutcomes:index(priceTiming.outcomes),waitPaths:index(priceTiming.paths)}
    for(const r of priceTiming.notices){
      const a=r.at,due=a+48*W,k=v.waitOutcomes.get(r.key),p=v.waitPaths.get(r.key)
      assert.ok(r.key<0&&r.earlyAt<=a&&r.seen<=a)
      assert.equal(priceState(v,r,a-1),null)
      assert.equal(priceState(v,r,a).known,null)
      assert.equal(priceState(v,r,a+6*W-1).path,null)
      assert.equal(priceState(v,r,a+6*W).path,p??null)
      assert.equal(priceState(v,r,due-1).mature,false)
      assert.equal(priceState(v,r,due).mature,!!p)
      if(k){
        assert.equal(priceState(v,r,k.at-1).known,null)
        assert.equal(priceState(v,r,k.at).known,k)
      }
      const bad=priceState({...v,gaps:[{start:a+7*W,end:a+9*W}]},r,due)
      assert.ok(bad.gap&&!bad.mature)
      assert.ok(!priceState({...v,gaps:[{start:a+7*W,end:a+9*W}]},r,a+7*W).gap)
      records++
    }
    return v
  })
  for(const [period,left,right] of windows){
    const closed=Date.parse(right)
    const data=views.map(v=>({...v,rows:[{openTime:Date.parse(left)-W}],
      priceLog:{...v.priceLog,notices:v.priceLog.notices.filter(r=>r.at<closed)},
      priceTiming:{...v.priceTiming,notices:v.priceTiming.notices.filter(r=>r.at<closed)}}))
    const found=data.map(v=>priceWindow(v,{closed},'chart','0','0',null,true).waits)
    for(const [i,label] of main.entries()){
      const r=tables.find(d=>d.分期===period&&d.平台===venue&&d.方案===label)
      const pair=found.map(q=>q[i])
      const sum=f=>pair.reduce((n,q)=>n+f(q),0)
      val(sum(x=>x.mature.length),r.满期)
      val(sum(x=>x.hits.length),r.命中)
      val(sum(x=>x.favorable),r.顺向)
      val(sum(x=>x.cover),r.提前覆盖)
      val(sum(x=>x.strict),r.正式点)
      val(sum(x=>x.lost),r.丢失)
      val(sum(x=>x.gain),r.新增)
      val(sum(x=>x.forward),r.整套顺向)
      val(sum(x=>x.total),r.整套总数)
      val(sum(x=>x.ahead*x.strict*5)/Number(r.正式点),r.全体平均早分钟)
      for(const o of pair)for(const s of o.list)if(i>0){
        assert.equal(s.r.earlyAt,s.early.r.at)
        assert.equal(s.r.earlyVersion,s.early.r.version)
        assert.ok(!s.early.known||s.early.known.at<=closed)
        assert.ok(!s.early.path||s.early.path.at<=closed)
      }
      checks++
    }
    if(!['近期','共同前期','12月'].includes(period))continue
    for(const [id,v] of data.entries()){
      const buckets=[]
      for(const side of [-1,1])for(const kind of [1,2,3,4]){
        const sets=priceWindow(v,{closed},'chart',side,kind,null,true).waits
        for(const col of sets)assert.ok(col.list.every(({r})=>r.side===side&&(r.follow?4:r.kind)===kind))
        buckets.push(sets)
      }
      for(const [i,whole] of found[id].entries())for(const key of ['cover','gain','lost','forward','total','strict','favorable']){
        val(whole[key],buckets.reduce((n,q)=>n+q[i][key],0))
        groups++
      }
    }
  }
}

const base=20000*W,weekBars=2016
const fake=(count,closes)=>{
 const at=base+weekBars*W
 const view=prepareBoard({tf:5,overlay:{events:[],initialPending:[]},centers:[],changes:[],
   bars:[[at-W,10,11,9,10,5]],readings:[{count}],penCloses:closes,
   priceLog:{notices:[],outcomes:[],paths:[]}})
 return priceButton(view,view.rows[0])
}
assert.ok(fake(2017,[base]).includes('距上次确认笔 2016 根'))
assert.ok(!fake(2017,[base+W]).includes('至少一周'))
assert.ok(!fake(2017,[base,base+weekBars*W]).includes('至少一周'))
assert.ok(fake(2017,[]).includes('本段尚无确认笔'))
assert.ok(!fake(2016,[]).includes('至少一周'))
assert.ok(!fake(12,[base]).includes('至少一周'))
console.log('WAIT_PASS',{records,checks,groups,quiet:6})
