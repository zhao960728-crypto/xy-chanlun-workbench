// 在真实页面分组函数上重播全量长期分钟导出的桌面数据。独立以研究表作断言。
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
globalThis.location={hash:''}
globalThis.sessionStorage={getItem:()=>''}
const {priceState}=await import('../应用/Web/priceReview.js')
const {flowClass,flowTable,flowCsv,comparableFlow}=await import('../应用/Web/flowReview.js')
const job=process.argv[2],M=60000,W=M*5,DAY=1440*M
const key=(...a)=>a.join('|')
function* csv(file){
  let contents=fs.readFileSync(path.resolve(job,file))
  if(file.endsWith('.gz'))contents=zlib.gunzipSync(contents)
  const lines=contents.toString('utf8').replace(/^\uFEFF/,'').trimEnd().split(/\r?\n/)
  const head=lines.shift().split(',')
  for(const line of lines){
    const a=line.split(',')
    assert.equal(a.length,head.length)
    yield Object.fromEntries(head.map((k,i)=>[k,a[i]]))
  }
}
const intervals={
  长期:['2021-01-01','2026-09-01'],前推:['2023-01-01','2026-09-01'],近期:['2026-09-01','2026-12-26'],
  起步:['2021-01-01','2023-01-01']
}
for(let y=2021;y<=2026;y++)intervals[y]=[y+'-01-01',y===2026?'2026-09-01':(y+1)+'-01-01']
const kinds={'一类':1,'二类':2,'类二':4,'三类':3}
const label={上档:'高',中档:'中',下档:'低',未分档:'无'}
const targets=new Map()
const matches=new Map()
if(process.argv[3])for(const r of csv(path.resolve(process.argv[3]))){
  if(r.分层==='主分层' && ['长期','前推','近期'].includes(r.分期))
    matches.set(key(r.平台,r.偏移,r.分期,r.阶段,r.点类),r)
}
const matched=matches.size
for(const r of csv('relatives/分档对照.csv')){
  if(r.模型!=='D3'||['BTC','ETH','上行','下行','震荡','正式确认'].includes(r.分组))continue
  const id=key(r.平台,r.偏移,r.分期,r.阶段,r.分组,r.档)
  assert.ok(!targets.has(id))
  targets.set(id,r)
}
function fromRaw(venue,offset){
  const view={width:W,outcomes:new Map(),paths:new Map(),flowReadings:new Map(),rows:[{}],gaps:[]}
  const events=[]
  for(const coin of ['BTC','ETH']){
    const base=`samples/${venue}-${offset}-${coin}-`
    const data=new Map()
    for(const e of csv(base+'计价.csv.gz'))if(['原快验','正式'].includes(e.方案))data.set(e.记录,e)
    const flows=new Map()
    for(const d of csv(`flowfull/完整/${venue}/${offset}-${coin}.csv.gz`)){
      const id=key(d.at,d.id,d.follow,d.version,d.formal)
      assert.ok(!flows.has(id))
      flows.set(id,d)
    }
    for(const f of csv(base+'特征.csv.gz')){
      const e=data.get(f.记录)
      const formal=f.阶段==='正式',i=events.length
      const id=key(f.时刻,f.编号,f.跟随,f.版本,+formal)
      const d=flows.get(id)
      assert.ok(d && e && e.发报===f.时刻 && Number(d.price)===Number(f.极值价))
      const r={at:+f.时刻,key:i,formal,quick:!formal,id:f.编号,follow:+f.跟随,version:+f.版本,
        side:+f.方向,kind:kinds[f.点类]===4?2:kinds[f.点类],extreme:+f.极值时,price:+f.极值价,
        extension:f.分支==='延伸快验',name:f.点型,close:+f.收盘}
      assert.ok(r.kind && Number.isInteger(r.side))
      events.push(r)
      view.flowReadings.set(i,{at:r.at,key:i,peerBand:d.peer,marketBand:d.absolute})
      if(!formal && e.处置时)view.outcomes.set(i,{at:+e.处置时,status:e.处置})
      if(e.次开 && e.终点)view.paths.set(i,{at:r.at+6*W,entry:+e.次开,finish:+e.终点,move:(e.终点/e.次开-1)*r.side})
      if(e.顺向!=='')assert.equal(+(view.paths.get(i).move>0),+e.顺向)
      flows.delete(id);data.delete(f.记录)
    }
    assert.equal(flows.size+data.size,0)
  }
  return {view,events}
}
let total=0,tests=0,rows=0,checks=0
for(const venue of ['OKX','Binance'])for(let offset=0;offset<5;offset++){
  const {view,events}=fromRaw(venue,offset)
  total+=events.length
  for(const [p,[a,h]] of Object.entries(intervals)){
    const lo=Date.parse(a),hi=Date.parse(h)
    // 研究期为 [lo,hi)。按严格左开筛选还原。期末刚好到达的六根价和48根可见。
    view.rows[0].openTime=lo-1
    const states=events.filter(r=>lo<=r.at && r.at<hi).map(r=>priceState(view,r,hi))
    const batch=offset && !['长期','前推','近期'].includes(p)?[]:Object.keys(kinds)
    for(const phase of ['快验','正式']){
      const groups=['全部',...batch]
      if(batch.length){
        for(const family of batch){
          const stem=family==='类二'?family:family.slice(0,-1)
          groups.push(stem+'买',stem+'卖')
        }
        if(phase==='快验')groups.push('分型快验','延伸快验')
      }
      for(const name of groups){
        const source=phase==='正式'?'formal':name==='分型快验'?'turn':name==='延伸快验'?'extension':'quick'
        const side=name.endsWith('买')?1:name.endsWith('卖')?-1:0
        const kind=kinds[name]??(side?kinds[name.slice(0,-1)==='类二'?'类二':name.slice(0,-1)+'类']:0)
        const result=flowTable(view,{closed:hi},states,{source,axis:'peer',kind,side,range:'chart'})
        assert.equal(result.groups.reduce((sum,t)=>t.n+sum,0),result.total.n)
        const row=key(venue,offset,p,phase,name),test=matches.get(row)
        if(test){
          const cmp=comparableFlow(result.groups[0],result.groups[2])
          assert.equal(cmp.count,+test.共同组,row)
          assert.equal(cmp.upper,Math.round(test.上数*test.上保留/100),row)
          assert.equal(cmp.lower,Math.round(test.下数*test.下保留/100),row)
          assert.ok(Math.abs(cmp.gap-test.可比差)<1e-6,row)
          matches.delete(row)
        }
        for(const g of result.groups){
          const id=key(venue,offset,p,phase,name,label[g.name])
          const ref=targets.get(id)
          if(!ref){assert.equal(g.n,0,id);continue}
          const pair=(v,k)=>assert.equal(v,+ref[k],id+' '+k)
          pair(g.n,'分档数');pair(g.good,'顺向');pair(result.total.n,'全量')
          assert.ok(Math.abs(g.mean-Number(ref.平均方向bp))<.00001,id)
          if(phase==='快验'){
            pair(g.right,'命中');pair(g.total,'正式分母');pair(g.covered,'该档提前覆盖')
          }
          targets.delete(id)
          rows+=g.n;tests++
        }
      }
    }
  }
  view.quote={id:'HISTORY'}
  for(const r of events.filter((v,i)=>i%31===0 && view.paths.has(i))){
    assert.equal(priceState(view,r,r.at-1),null)
    for(const k of [0,5,6,47,48]){
      const closed=r.at+k*W
      const state=priceState(view,r,closed)
      assert.equal(!!state.path,k>=6)
      assert.equal(state.mature,k>=48)
      const d=view.outcomes.get(r.key)
      assert.equal(!!state.known,!!d && d.at<=closed)
      const csv=flowCsv(view,{closed},[{...state,reading:view.flowReadings.get(r.key),band:'测试'}])
      const fields=csv.split('\r\n')[1].slice(1,-1).split('","')
      assert.equal(fields.length,41)
      assert.equal(fields[36],k>=48?'是':'否')
      assert.equal(fields[37]!=='',k>=6)
      assert.equal(fields[39]!=='',k>=6)
      checks++
    }
  }
  console.log('pass',venue,offset,events.length,tests)
}
assert.equal(targets.size,0)
assert.equal(matches.size,0)
assert.equal(total,226607)
assert.equal(flowClass(null,'votes'),'未分档')
for(const [volumeRatio,efficiency6,vol,trend] of [[1.5,.35,'放量','顺向较强'],[.75,-.35,'常量','逆向较强'],[null,0,'未分档','拉锯'],[.749,.349,'缩量','拉锯']]){
  const z={measures:{volumeRatio,efficiency6,move15:-.1,move60:0,move240:1}}
  assert.equal(flowClass(z,'volume'),vol)
  assert.equal(flowClass(z,'strength'),trend)
  assert.equal(flowClass(z,'votes'),'1 周期同向')
}
console.log('FLOW_BOARD_PASS',total,tests,rows,checks,'comparable',matched)
