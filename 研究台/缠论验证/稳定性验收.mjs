// 只从组装后的落地页解压，逐行对照离线计量和原始量价回放。
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import {createHash} from 'node:crypto'
import assert from 'node:assert/strict'
import './稳定性统计.js'
const U=globalThis.XYStable
const [job,file,old]=process.argv.slice(2)
const page=fs.readFileSync(file,'utf8')
const binary=zlib.gunzipSync(Buffer.from(page.match(/id="binary">([^<]+)<\/script>/)[1],'base64'))
const sig=bytes=>createHash('sha256').update(bytes).digest('hex')
assert.equal(sig(binary),page.match(/^const HASH='(.*)'$/m)[1])
const data=U.decode(JSON.parse(binary.toString('utf8')))
for(const f of ['统计','交互']){
  const text=fs.readFileSync(new URL('./稳定性'+f+'.js',import.meta.url),'utf8')
  assert.ok(page.includes(text.replaceAll('\r\n','\n').trim()))
}
const source=fs.readFileSync(old)
assert.equal(sig(source),data.source)
const raw=source.toString('utf8')
const idx=JSON.parse(raw.match(/^const INDEX=(\{.*\})$/m)[1])
const stats={行:0,字段:0,分层:0,分档:0,原价:0,方案:0,区间:0,滚动:0}
function* read(file){
  let bytes=fs.readFileSync(path.join(job,file))
  if(file.endsWith('.gz'))bytes=zlib.gunzipSync(bytes)
  const lines=bytes.toString('utf8').replace(/^\uFEFF/,'').trimEnd().split(/\r?\n/)
  const header=lines.shift().split(',')
  for(const line of lines){
    const fields=line.split(',')
    assert.equal(fields.length,header.length)
    yield Object.fromEntries(header.map((x,j)=>[x,fields[j]]))
  }
}
const near=(a,b)=>{if(a===null)assert.equal(b,'');else assert.ok(Math.abs(a-Number(b))<.000002,[a,b])}
const key=x=>x.平台+x.偏移
const select=(rs,x)=>{
  const g=x.分组
  let phase=x.阶段==='正式'?3:2
  if(g==='分型快验')phase=0
  if(g==='延伸快验')phase=1
  const domain=['下行','震荡','上行'].indexOf(g)
  const a=domain>=0?rs.filter(r=>r.regime===domain-1):data.groups.includes(g)?rs.filter(r=>U.group(r,g)):rs
  return [a,data.periods[x.分期],phase]
}
const trend={}
for(const [slot,rs] of Object.entries(data.streams)){
  const n=idx.slots[slot].count
  assert.equal(rs.length,n)
  const packed=raw.match(new RegExp('id="'+slot+'-meta">([^<]+)<\/script>'))[1]
  const meta=zlib.gunzipSync(Buffer.from(packed,'base64'))
  assert.equal(sig(meta),idx.slots[slot].meta)
  const col=Object.fromEntries(idx.keys.map((k,i)=>[k,4*i*n]))
  for(let j=0;j<n;j++){
    const r=rs[j]
    const val=k=>{
      const i=col[k]+j
      return meta[i]|meta[i+n]<<8|meta[i+2*n]<<16|meta[i+3*n]<<24
    }
    for(const k of data.fields){
      const exp=k==='positive'?Number(val('score')>0):k==='win'?Number((val('finish')-val('entry'))*Math.sign(val('kind'))>0):val(k)
      assert.equal(r[k],exp);stats.字段++
    }
    assert.ok([0,1].includes(r.late))
    stats.行++
  }
  const periods=['前推','近期','长期']
  for(const p of periods){
    for(const g of data.groups){
      const a=U.comparison(data,slot,p,g)
      for(const r of a){
        assert.ok(r.added>=0&&r.lost>=0&&r.covered<=r.m&&r.good<=r.core&&r.ok<=r.n&&r.y<=r.n)
        assert.ok(r.e+r.l<=r.n)
        stats.区间+=r.ci.filter(x=>x!==null).length
        stats.方案++
      }
      const q=U.count(rs.filter(r=>U.group(r,g)),data.periods[p],2)
      assert.deepEqual([q.n,q.y,q.ok],[a[0].n,a[0].y,a[0].ok])
    }
  }
  const windows=U.series(rs,data.timepoints,data.span)
  trend[slot]=new Map(windows.map(w=>[new Date(w.b*60000).toISOString().slice(0,10),w.branch]))
  for(const j of [0,9,77,135,240,windows.length-1]){
    const w=windows[j],r=w.branch[2]
    assert.equal(r.n,w.branch[0].n+w.branch[1].n)
    assert.equal(r.y,w.branch[0].y+w.branch[1].y)
    for(const x of ['band','votes','trendGroup','volGroup','regime']){
      const rows=U.byAxis(rs,[w.b-data.span,w.b],2,x)
      assert.equal(rows.reduce((a,x)=>a+x.n,0),r.n)
      assert.equal(rows.reduce((a,x)=>a+x.y,0),r.y)
      stats.分层++
    }
  }
}
for(const x of read('scan11/滚动116天.csv.gz')){
  const phase={'分型快验':0,'延伸快验':1,'正式':3}[x.分支]
  const r=trend[key(x)].get(x.段末不含)[phase]
  assert.equal(r.n,+x.窗内);assert.equal(r.y,+x.窗内顺);near(r.p,x.窗内率);stats.滚动++
}
for(const x of read('windowperf/区间分组.csv')){
  const z=select(data.streams[key(x)],x)
  const r=U.count(...z)
  assert.equal(r.n,+x.满期);assert.equal(r.y,+x.顺向);near(r.late,x.迟两分等长)
  const g=U.stageGaps(...z)
  assert.equal(g.top.n,+x.上档);assert.equal(g.low.n,+x.下档);near(g.gap,x.同类高减低)
  stats.原价++
}
const cache=new Map()
for(const x of read('relatives/分档对照.csv')){
  if(x.模型!=='D3')continue
  const id=[key(x),x.分期,x.阶段,x.分组].join('/')
  if(!cache.has(id))cache.set(id,U.byAxis(...select(data.streams[key(x)],x),'band'))
  const a=cache.get(id)[['高','中','低','无'].indexOf(x.档)]
  assert.equal(a.n,+x.分档数,id);assert.equal(a.y,+x.顺向,id)
  near(a.p,x.顺向率)
  if(x.阶段==='快验')assert.equal(a.ok,+x.命中,id)
  stats.分档++
}
assert.deepEqual([stats.行,stats.滚动,stats.原价,stats.方案,stats.区间],[226607,8880,596,4500,1350])
console.log('STABLE_DATA_PASS',JSON.stringify(stats))
