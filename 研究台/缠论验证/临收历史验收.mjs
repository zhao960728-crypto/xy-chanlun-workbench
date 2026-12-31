// 读取交付 HTML 本身，逐字段核对临收时钟、分钟图、各时距、分层、55 组取价。
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import './临收历史统计.js'
const C=globalThis.XYClose
const [job,file,native,clocks,flow=native]=process.argv.slice(2)
const html=fs.readFileSync(file,'utf8')
const meta=JSON.parse(html.match(/^const META=(\{.*\})$/m)[1])
for(const name of ['临收历史统计.js','临收历史交互.js'])
  assert.ok(html.includes(fs.readFileSync(new URL('./'+name,import.meta.url),'utf8').replaceAll('\r\n','\n').trim()))
const tallies={rows:0,examples:0,marks:0,frames:0,spots:0,gates:0,windows:0,ci:0,dir:0,yes:0,prior:0,delayed:0}
function* records(p){
  let b=fs.readFileSync(p)
  if(p.endsWith('.gz'))b=zlib.gunzipSync(b)
  const lines=b.toString('utf8').replace(/^\uFEFF/,'').trimEnd().split(/\r?\n/)
  const h=lines.shift().split(',')
  for(const line of lines){
    const a=line.split(',')
    assert.equal(a.length,h.length)
    yield Object.fromEntries(h.map((k,j)=>[k,a[j]]))
  }
}
const kg={'一':1,'二':2,'类二':4,'三':3}
function scope(name,bounds,plan){
  const c=name==='BTC'?0:name==='ETH'?1:-1
  const side=name.endsWith('买')?1:name.endsWith('卖')?-1:0
  const kind=c>=0||['全部','分型快验','延伸快验'].includes(name)?0:kg[name]||kg[name.slice(0,-1)]
  assert.ok(kind!==undefined,name)
  return {c,side,kind,bounds,plan}
}
const ref=[...records(path.join(clocks,'combined/各时距.csv')),...records(path.join(clocks,'stats/点类与币.csv.gz'))]
  .filter(r=>['Q','L逐分','L4'].includes(r.方案))
const wins=[...records(path.join(job,'windowperf/逐分钟对照.csv'))]
const fresh=[...records(path.join(job,'aheadperf/时距.csv'))].filter(r=>r.方案==='临价')
const delayed=[...records(path.join(job,'clock-independent/延迟比较.csv'))].filter(r=>['临价','L逐分','Q'].includes(r.方案))
for(const r of records(path.join(job,'clock-independent/迟五分区间.csv'))){
  if(!['临价','L逐分'].includes(r.方案)||r.对照!=='Q')continue
  const key=[r.平台,r.偏移,r.分期,r.方案].join('.')
  assert.deepEqual(meta.lateCI[key],[+r.差额,+r.下界,+r.上界])
}
assert.equal(Object.keys(meta.lateCI).length,60)
const label=(r)=>[r.平台,r.偏移,r.分期,r.分组,r.方案].join('/')
const rounded=(v,w,msg)=>assert.ok(v===null?w==='':Math.abs(v-Number(w))<=.0000006,msg+' '+v+' != '+w)
for(const [key,ind] of Object.entries(meta.frames)){
  const venue=key.slice(0,-1),shift=key.slice(-1)
  const raw=zlib.gunzipSync(Buffer.from(html.match(new RegExp('id="'+key+'">([^<]+)</script>'))[1],'base64'))
  assert.equal(createHash('sha256').update(raw).digest('hex'),ind.sign)
  const data=C.parse(raw.toString('utf8'),meta)
  assert.equal(data.rows.length,ind.n)
  assert.equal(Object.keys(data.examples).length,ind.cases)
  tallies.frames++
  for(const [c,coin] of ['BTC','ETH'].entries()){
    const current=data.rows.filter(r=>r.c===c)
    const readings=new Map([...records(path.join(flow,'完整',venue,shift+'-'+coin+'-flow.csv.gz'))].map(d=>[d.key,d]))
    let i=0
    for(const x of records(path.join(native,'完整',venue,shift+'-'+coin+'.csv.gz'))){
      const r=current[i++]
      assert.equal(C.id(r),x.id)
      assert.equal(r.t*60000,+x.at)
      assert.equal(r.extreme*60000,+x.extreme)
      assert.equal(r.k,(+x.follow?4:+x.kind)*+x.side)
      assert.equal(C.coin(r),coin)
      const d=readings.get(x.key)
      assert.equal(!!d,x.trial==='1'||x.quick==='1')
      if(d){assert.equal(d.at,x.at);readings.delete(x.key);tallies.dir++}
      assert.equal(r.mode,+x.quick+2*x.trial+4*x.last+8*x.formal+16*x.extension+32*Number(d?.include??0))
      assert.equal(r.status,{'':0,'原极值确认':1,'撤销':2,'极值变更':3,'期末待定':0}[x.status])
      assert.equal(r.lead,x.end?(+x.end-x.at)/60000:0)
      assert.equal(r.price/100,+x.price)
      assert.equal(r.start/100,+x.entry)
      assert.equal(r.end/100,+x.finish)
      assert.equal(r.version,+x.version)
      assert.equal(r.follow,+x.follow)
      assert.equal(C.win(r),Number((+x.finish-x.entry)*x.side>0))
      assert.equal(r.used,+x.used)
      tallies.rows++
      if(!r.used)continue
      assert.equal((r.t-r.used)*60000,+x.mainAt)
      const e=data.examples[C.key(r)]
      assert.equal(!!e.flow,!!d)
      if(d){
        assert.equal(Object.keys(e.flow).length,17)
        for(const [k,n] of Object.entries(e.flow))assert.equal(n,d[k]===''?null:+d[k])
        assert.equal(+d.include,Number(+d.score>0))
        tallies.yes+=+d.include;tallies.prior++
      }
      assert.equal(e.bars.length,41)
      assert.equal(e.vol.length,41)
      assert.ok(e.vol.every(x=>Number.isFinite(x)&&x>=0))
      assert.ok(Math.abs(e.vol.slice(6-r.used,6).reduce((a,b)=>a+b,0)/e.base-x.volumeRatio)<1e-10)
      assert.equal(e.high,+x.standardHigh)
      assert.equal(e.low,+x.standardLow)
      assert.equal(e.atr,+x.atr)
      assert.ok(Math.abs(r.distance/1e5-x.distance)<.0000051)
      assert.ok(Math.abs(r.margin/1e5-x.margin)<.0000051)
      assert.ok(Math.abs(r.vol/1e5-x.volumeRatio)<.0000051)
      assert.equal((e.offset+e.bars[5][3])/100,+x.close)
      assert.equal(e.offset+e.bars[6][0],r.start)
      assert.equal(e.offset+e.bars[35][3],r.end)
      const active=e.bars.slice(6-r.used,6)
      assert.equal((Math.max(...active.map(a=>a[1]))+e.offset)/100,+x.high)
      assert.equal((Math.min(...active.map(a=>a[2]))+e.offset)/100,+x.low)
      for(const [j,[a,b]] of meta.cases.entries()){
        assert.equal(C.win(r,j),Number((e.bars[5+b][3]-e.bars[6+a][0])*r.k>0))
        tallies.marks++
      }
      tallies.examples++
    }
    assert.equal(i,current.length)
    assert.equal(readings.size,0)
  }
  const cache=new Map()
  const selected=(x,plan)=>{
    const p=x.分期+x.分组+plan
    if(!cache.has(p))cache.set(p,C.collect(data,scope(x.分组,meta.periods[x.分期],plan)))
    return cache.get(p)
  }
  const pick=x=>x.平台===venue&&x.偏移===shift
  for(const x of ref.filter(pick)){
    const plan=x.方案==='L4'?4:2
    const r=selected(x,plan)
    const isbase=x.方案==='Q'
    const b=isbase?r.old:r.trial
    for(const [k,v] of Object.entries({满期:b.n,顺向:b.good,命中:b.ok,正式点:r.m,共同正式:r.core,提前覆盖:b.early.length,
      总提前分:C.sum(b.early,t=>t.lead),抢先:isbase?0:r.added.n,抢先命中:isbase?0:r.added.ok,抢先顺向:isbase?0:r.added.good,
      新增覆盖:isbase?0:r.gained,丢失原覆盖:isbase?0:r.lost})){
      assert.equal(v,+x[k],label(x)+k)
    }
    for(const [k,v] of Object.entries({顺向率:b.p,确认率:b.confirm,覆盖率:b.cover,迟两分等长率:b.late,全体平均早分钟:b.lead}))
      rounded(v,x[k],label(x)+k)
    for(const [k,any,num,yes] of b.totals){
      const name='早'+k+'分'
      if(Object.hasOwn(x,name)){
        assert.equal(num,+x[name],label(x)+name)
        assert.equal(yes,+(x[name+'且顺']??x['早'+k+'且顺']),label(x)+name+'且顺')
        assert.ok(any>=num&&num>=yes)
        tallies.gates++
      }
    }
    const ci=meta.ci[[venue,shift,x.分期,x.方案].join('.')]
    if(ci&&x.分组==='全部'){
      rounded(r.price,ci[0],label(x)+'顺向差')
      tallies.ci++
    }
    tallies.spots++
  }
  for(const x of fresh.filter(pick)){
    const r=selected(x,32),b=r.trial
    for(const [k,v] of Object.entries({满期:b.n,顺向:b.good,命中:b.ok,正式点:r.m,共同正式:r.core,提前覆盖:b.early.length,
      总提前分:C.sum(b.early,t=>t.lead),L抢先:r.added.n,新增覆盖:r.gained,丢失原覆盖:r.lost,'早10分且顺':b.joint,
      十顺净增:r.joint}))assert.equal(v,+x[k],label(x)+k)
    for(const [k,v] of Object.entries({顺向率:b.p,确认率:b.confirm,覆盖率:b.cover,迟两分等长率:b.late,全体平均早分钟:b.lead}))
      rounded(v,x[k],label(x)+k)
    for(const [k,any,n] of b.totals)if(Object.hasOwn(x,'共同早'+k+'分')){
      assert.equal(n,+x['共同早'+k+'分']);tallies.gates++
    }
    if(x.分组==='全部' && ['前推','近期','长期'].includes(x.分期)){
      const a=meta.ci[[venue,shift,x.分期,x.方案].join('.')]
      rounded(r.price,a[0],label(x)+'顺向差');tallies.ci++
    }
    tallies.spots++
  }
  for(const x of delayed.filter(pick)){
    const r=selected({...x,分组:'全部'},x.方案==='临价'?32:2)
    const m=x.方案==='Q'?r.old:r.trial
    rounded(m.later,x.迟五分顺率,label(x)+'迟五分顺率')
    assert.equal(Math.round(m.later*m.n/100),+x.迟五分顺)
    tallies.delayed++
  }
  const grid=new Map()
  for(const x of wins.filter(pick)){
    const k=x.分期+x.分组+x.阶段
    if(!grid.has(k)){
      const r=selected(x,2)
      const seq=x.阶段==='正式'?r.formal.filter(y=>y.t<=meta.periods[x.分期][1]-240):
        x.分组==='分型快验'?r.old.ready.filter(y=>!(y.mode&16)):
        x.分组==='延伸快验'?r.old.ready.filter(y=>y.mode&16):r.old.ready
      grid.set(k,[C.grid(seq),seq.length])
    }
    const [matrix,total]=grid.get(k)
    const j=meta.cases.findIndex(([a,b])=>a===+x.起分&&b===+x.止分)
    assert.equal(total,+x.满期,label(x))
    assert.equal(Math.round(matrix[j]*total/100),+x.顺向,label(x))
    rounded(matrix[j],x.顺向率,label(x))
    tallies.windows++
  }
  console.log(key,tallies.rows,tallies.spots,tallies.windows)
}
assert.deepEqual([tallies.rows,tallies.examples,tallies.marks,tallies.spots,tallies.windows,tallies.ci],[231239,4632,254760,3620,25080,90])
assert.deepEqual([tallies.dir,tallies.prior,tallies.yes,tallies.delayed],[113443,3447,1013,90])
console.log('CLOSE_HTML_DATA_PASS',JSON.stringify(tallies))
