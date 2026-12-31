// node 行情分组验收.mjs <五分钟输入与2.11.2账本> <主工作目录> <主表目录>
// 真实收盘和候选独算，不取桌面统计结果反算背景。
import {createInterface} from 'node:readline'
import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'
globalThis.location={hash:''}
globalThis.sessionStorage={getItem:()=>''}
const {priceWindow}=await import('../应用/Web/priceReview.js')
const [prior,job,research,board='board-2120']=process.argv.slice(2)
const W=300000,DAY=86400000
const lines=file=>createInterface({input:fs.createReadStream(file),crlfDelay:Infinity})
const windows=[
  ['长期','2021-01-01','2026-09-01'],['近期','2026-09-01','2026-12-26'],
  ['共同前期','2025-12-01','2026-09-01'],['12月','2026-12-01','2026-12-26']
]
const table=new Map()
let columns
for await(const row of lines(path.join(research,'主表.csv'))){
  if(!columns){columns=row.replace(/^\ufeff/,'').split(',');continue}
  const fields=row.split(',')
  assert.equal(fields.length,columns.length)
  table.set(fields.slice(0,5).join('/'),Object.fromEntries(columns.map((k,i)=>[k,fields[i]])))
}
let cases=0,turns=0,changed=0,checks=0,windowsTested=0,rawBars=0,quick=0
const phases=['全部','上行','下行','震荡']
const groups=['全部','买点','卖点','一类','二类','类二','三类','一买','一卖','二买','二卖','类二买','类二卖','三买','三卖']
const stages=[['quickAll','全部快验'],['quickTurn','分型快验'],['quickExt','延伸快验']]
const num=(v,x)=>assert.ok(Math.abs(Number(v??0)-Number(x||0))<1e-5,[v,x].join('/'))
const median=a=>a.length?(a.sort((x,y)=>x-y), (a[(a.length-1)>>1]+a[a.length>>1])/2):null
const first=(id,f,v)=>[id,f,v].join('|')
for(const market of ['OKX','Binance']){
  const views=[]
  for(const coin of ['BTC','ETH']){
    const src=path.join(job,board,market)
    const data=fs.readFileSync(path.join(src,coin+'.json'))
    assert.ok(data.equals(fs.readFileSync(path.join(prior,'app-long-'+market,coin+'.json'))))
    const log=JSON.parse(data)
    const ctx=JSON.parse(fs.readFileSync(path.join(src,coin+'_context.json')))
    assert.equal(ctx.version,'chan-regime-1.0')
    assert.equal(ctx.rows.length,log.notices.length)
    const closes=[]
    for await(const line of lines(path.join(prior,'long-'+market,coin+'_bars.csv'))){
      if(!line||line.includes('open_ms'))continue
      const d=line.split(',')
      assert.equal(+d[0],log.first+(closes.length-1)*W)
      closes.push(+d[4])
    }
    rawBars+=closes.length
    const opposites=new Map()
    for await(const line of lines(path.join(job,'stream',market,coin+'.csv'))){
      const d=line.split(',')
      if(d[13]!=='1'||d[16]!=='1')continue
      const id=first(d[3],d[6],d[7])
      if(!opposites.has(id))opposites.set(id,+d[2])
    }
    for(const [i,r] of log.notices.entries()){
      cases++
      const b=ctx.rows[i]
      assert.equal(b.key,r.key)
      assert.equal(b.at,r.at)
      const index=(r.at-log.first)/W
      assert.equal(closes[index],r.close)
      if(index<73){
        assert.equal(b.regime,'未预热')
        assert.equal(b.z,null)
      }else{
        const chunk=closes.slice(index-73,index)
        const scale=Math.sqrt(chunk.slice(1).reduce((sum,p,k)=>sum+(p-chunk[k])**2,0))
        const z=scale?(chunk.at(-1)-chunk[0])/scale:0
        assert.equal(b.through,r.at-W)
        assert.equal(b.regime,z>=1?'上行':z<=-1?'下行':'震荡')
        assert.ok(Math.abs(b.z-z)<1e-11)
      }
      if(r.quick)quick++
      if(r.quick && r.extension===false){
        turns++
        const t=opposites.get(first(r.id,r.follow,r.version))
        assert.ok(t>=r.seen&&t<=r.at)
        assert.equal(b.priorTurn,t===r.at?null:t)
        if(t!==r.at)changed++
      }else assert.equal(b.priorTurn,null)
    }
    views.push({width:W,priceLog:log,rows:[{openTime:0}],gaps:[],backgrounds:new Map(ctx.rows.map(b=>[b.key,b])),
      outcomes:new Map(log.outcomes.map(r=>[r.key,r])),paths:new Map(log.paths.map(r=>[r.key,r]))})
  }
  for(const [period,a,b] of windows){
    const from=Date.parse(a),closed=Date.parse(b)
    for(const v of views)v.rows[0].openTime=from-W
    // 研究窗口 [from,closed)，在末根结束时只结算到期价格和状态，不纳入右端新发报。
    const scoped=views.map(v=>({...v,priceLog:{...v.priceLog,notices:v.priceLog.notices.filter(x=>x.at<closed)}}))
    for(const name of groups){
      const side=name.includes('买')?'1':name.includes('卖')?'-1':'0'
      const kind=name.startsWith('类二')?'4':name.startsWith('一')?'1':name.startsWith('二')?'2':name.startsWith('三')?'3':'0'
      for(const [flag,stage] of stages){
        const pair=scoped.map(v=>priceWindow(v,{closed},'chart',side,kind,flag))
        windowsTested+=2
        for(const x of pair){
          assert.equal(x.warm,0)
          const summary=x.branches.find(s=>s.flag===flag)
          const all=x.regimes[0]
          assert.deepEqual(summary.list,all.list)
          assert.equal(all.cover,summary.cover)
          assert.equal(all.strict,summary.strict)
          const sub=x.regimes.slice(1)
          for(const col of ['cover','strict','contribution','favorable'])assert.equal(all[col],sub.reduce((a,r)=>a+r[col],0))
          assert.equal(sub.at(-1).list.length,0)
        }
        for(const [index,phase] of phases.entries()){
          const key=[market,period,name,phase,stage].join('/')
          const count=table.get(key)
          const rs=pair.map(p=>p.regimes[index])
          const sum=k=>rs.reduce((n,r)=>n+r[k],0)
          const m=rs.flatMap(r=>r.mature)
          const hits=m.filter(s=>s.hit)
          const strict=sum('strict')
          num(m.length,count.满期)
          num(sum('favorable'),count.顺向)
          num(hits.length,count.命中)
          num(median(hits.map(h=>h.lead)),count.命中提前中位)
          num(m.length?m.reduce((a,v)=>a+v.path.move*10000,0)/m.length:0,count.均值bp)
          num(strict,count.正式点)
          num(sum('cover'),count.已提前)
          num(sum('contribution'),count.该行情早报命中正式数)
          num(sum('fromOther'),count.由其他行情早报提前数)
          num(strict?rs.reduce((a,v)=>a+v.ahead*v.strict,0)*5/strict:null,count.全体平均早分钟)
          checks++
        }
      }
    }
  }
}
console.log('REGIME_VERIFIED',JSON.stringify({rawBars,cases,quick,turns,changed,windowsTested,checks}))
