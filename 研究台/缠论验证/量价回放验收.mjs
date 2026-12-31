// 验收单文件或构建中间件。与 Python 核算一致，检查所有重建价格、方向、分母及时间。
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import './量价回放统计.js'
const R=globalThis.XYReplay
const [job,src,pair]=process.argv.slice(2)
const html=fs.statSync(src).isFile()?fs.readFileSync(src,'utf8'):null
const index=html?JSON.parse(html.match(/^const INDEX=(\{.*\})$/m)[1]):JSON.parse(fs.readFileSync(path.join(src,'索引.json'),'utf8'))
if(html)for(const name of ['量价回放统计.js','量价回放交互.js'])
  assert.ok(html.includes(fs.readFileSync(new URL('./'+name,import.meta.url),'utf8').replaceAll('\r\n','\n').trim()))
const body=(k,label)=>{
  const name=k+'-'+label
  const encoded=html?html.match(new RegExp('id="'+name+'">([^<]+)</script>'))[1]:fs.readFileSync(path.join(src,name+'.txt'),'ascii')
  const data=zlib.gunzipSync(Buffer.from(encoded,'base64'))
  assert.equal(createHash('sha256').update(data).digest('hex'),index.slots[k][label])
  return data
}
const key=(...a)=>a.join('|')
function* records(file){
  const p=path.resolve(job,file)
  let b=fs.readFileSync(p)
  if(p.endsWith('.gz'))b=zlib.gunzipSync(b)
  const lines=b.toString('utf8').replace(/^\uFEFF/,'').trimEnd().split(/\r?\n/)
  const header=lines.shift().split(',')
  for(const line of lines){
    const a=line.split(',')
    assert.equal(a.length,header.length)
    yield Object.fromEntries(header.map((k,j)=>[k,a[j]]))
  }
}
const clocks=new Map(),traj=new Map(),peers=new Map(),pos=new Map()
const pace=new Map()
for(const e of records('tempo/节奏与价格.csv'))pace.set(key(e.平台,e.偏移,e.分期,e.分支,e.点类),e)
if(fs.existsSync(path.join(job,'pairperf/正值上档.csv')))for(const e of records('pairperf/正值上档.csv'))
  if(e.模型==='D2')pos.set(key(e.平台,e.偏移,e.分期,e.阶段),e)
for(const e of records('perf2/整体时钟.csv'))if(e.方案==='原快验' && e.分组==='全部')
  clocks.set(key(e.平台,e.偏移,e.分期),e)
for(const e of records('pathstudy/逐根路径.csv'))
  traj.set(key(e.平台,e.偏移,e.分期,e.阶段,e.分组,e.档,e.分钟),e)
if(pair)for(const e of records(path.resolve(pair)))if(e.分层==='主分层' && ['前推','长期','近期'].includes(e.分期))
  peers.set(key(e.平台,e.偏移,e.分期,e.阶段,e.点类),e)
let n=0,prices=0,volume=0,groups=0
const totals=[clocks.size,traj.size,peers.size,pos.size,pace.size]
for(const venue of ['OKX','Binance'])for(let shift=0;shift<5;shift++){
  const k=venue+shift
  const rows=R.metadata(body(k,'meta'),k,index),p=R.bars(body(k,'bars'),k,index)
  n+=rows.length;prices+=p.o.length
  const original=new Map()
  for(const e of records(`relatives/${venue}-${shift}-同类.csv.gz`))original.set(key(e.币,e.记录),e)
  const tags=['高','中','低','无']
  const targets=new Set()
  let t=0
  for(const r of rows){
    const i=r.origin,code=key(R.coin(r),r.no),v=original.get(code)
    assert.ok(v && v.编号===R.id(r) && Number(v.跟随)===r.follow && Number(v.方向)===R.direction(r) && r.t>=t)
    assert.equal(Number(v.时刻),r.t*60000)
    assert.equal(r.close,p.c[i]);assert.equal(r.close/100,+v.收盘)
    assert.equal(r.price/100,+v.极值价);assert.equal((r.t-r.age)*60000,+v.极值时)
    assert.equal([1,2,4,3][['一类','二类','类二','三类'].indexOf(v.点类)],R.family(r))
    assert.equal(tags[r.band],v.D3档);assert.equal(tags[r.market],v.全量价档)
    if(r.stop>=6){assert.equal(r.entry,p.o[i+1]);assert.equal(r.finish,p.c[i+6])}
    if(r.branch===2)targets.add([R.id(r),r.follow,r.t-r.age,r.price,r.t].join('/'))
    assert.ok(r.outcome>=-240 && r.outcome<=240)
    for(let j=i-r.pre;j<=i+r.stop;j++){
      assert.ok(p.h[j]>=p.o[j]&&p.h[j]>=p.c[j]&&p.l[j]<=p.o[j]&&p.l[j]<=p.c[j]&&p.l[j]>0&&p.v[j]>=0)
      volume++
    }
    t=r.t;original.delete(code)
  }
  for(const r of rows)if(R.isHit(r))assert.ok(targets.has([R.id(r),r.follow,r.t-r.age,r.price,R.when(r)].join('/')))
  assert.equal(original.size,0)
  for(const [period,[a,b]] of Object.entries(index.intervals)){
    const common={a,b,coin:-1,kind:0,side:0,stage:'quick',regime:'all',axis:'band'}
    const all=R.aggregate(rows,common)
    const idx=key(venue,shift,period)
    const clock=clocks.get(idx)
    for(const [stage,title] of [['quick','快验'],['formal','正式']]){
      const code=key(idx,title)
      if(!pos.has(code))continue
      const g=R.aggregate(rows,{...common,stage,axis:'positive'}).split[0],e=pos.get(code)
      assert.equal(g.n,+e.子组,code);assert.equal(g.good,+e.顺向,code)
      if(stage==='quick')assert.equal(g.cov,+e.提前覆盖,code)
      pos.delete(code)
    }
    if(clock){
      const d=all.base
      const check=(value,field)=>assert.equal(value,+clock[field],idx+' '+field)
      check(d.n,'满期');check(d.good,'顺向');check(d.hit,'命中');check(d.cov,'提前覆盖')
      check(all.den,'正式点');check(all.core,'共同正式');check(d.early,'早10分且顺')
      check(d.late,'迟两分等长')
      assert.ok(Math.abs(d.ahead-clock.全体平均早分钟)<1e-6)
      clocks.delete(idx)
    }
    if(shift===0||['长期','前推','近期'].includes(period)){
      for(const [stage,branch] of [['quick','全部'],['turn','分型快验'],['ext','延伸快验']]){
        for(const [kind,group] of ['全部','一类','二类','三类','类二'].entries()){
          const d=R.aggregate(rows,{...common,kind,stage}).base
          const {count,success,sizes}=R.tempo(d)
          const tag=key(idx,branch,group),e=pace.get(tag)
          assert.ok(e,tag)
          assert.equal(d.n,+e.满期)
          assert.deepEqual(count,[+e.五分内,+e.十分内,+e.三十分内,+e.确认])
          assert.deepEqual(success,[+e.五分内且顺向,+e.较慢确认且顺向,+e.未中且顺向])
          assert.deepEqual(sizes,[+e.五分内,+e.确认-e.五分内,+e.未中])
          pace.delete(tag)
        }
      }
    }
    if(!['长期','前推','近期'].includes(period))continue
    for(const stage of ['quick','formal','turn','ext']){
      const phase=stage==='formal'?'正式':'快验'
      for(const kind of (['turn','ext'].includes(stage)?[0]:[0,1,2,4,3])){
        const group=stage==='turn'?'分型快验':stage==='ext'?'延伸快验':['全部','一类','二类','三类','类二'][kind]
        const ref=key(idx,phase,group)
        const stats=R.aggregate(rows,{...common,kind,stage})
        if(peers.has(ref)){
          const e=peers.get(ref)
          assert.ok(Math.abs(stats.comp.gap-e.可比差)<1e-6,ref)
          assert.equal(stats.comp.groups,+e.共同组)
          peers.delete(ref)
        }
        for(const [j,d] of [stats.base,...stats.split].entries()){
          if(!d.n)continue
          const seq=R.curve(d,p)
          for(let i=0;i<seq.length;i++){
            const tag=key(ref,j?tags[j-1]:'全部',(i+1)*5)
            const e=traj.get(tag)
            assert.ok(e,tag);assert.equal(+e.顺向,seq[i]);assert.equal(+e.样本,d.n)
            traj.delete(tag)
          }
        }
        groups++
      }
    }
  }
  console.log(k,rows.length,p.c.length)
}
assert.equal(n,226607)
assert.equal(clocks.size+traj.size+peers.size+pos.size+pace.size,0)
console.log('PAGE_DATA_PASS',n,prices,volume,groups,...totals)
