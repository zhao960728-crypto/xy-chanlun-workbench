// 用真实 Web 函数逐段读取全史。只从逐笔动作读入独立的首报选择，结果按原生结构账和价格账核对。
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {gunzipSync} from 'node:zlib'
import {join} from 'node:path'
globalThis.location={hash:''}
globalThis.sessionStorage={getItem:()=>''}
const {attachCloseFlow}=await import('../应用/Web/closeFlow.js')
const {closeStudy,closeCsv}=await import('../应用/Web/closeTrial.js')
const [job,flow]=process.argv.slice(2)
const close=join(job,'l4-release/closefull/完整'),M=60000,day=1440*M,due=240*M
const count={raw:0,Q:0,L:0,selected:0,unavailable:0,actions:0,block:0,groups:0,cut:0,csv:0,rows:0,rejected:0}
const num=x=>x===''?null:Number(x)
const key=(id,f,t)=>id+'|'+f+'|'+t
const identity=(r,o)=>[r.id,r.follow,r.extreme,r.price,o].join('|')
function read(file){
  const [h,...rows]=gunzipSync(readFileSync(file)).toString('utf8').trim().replace(/^\uFEFF/,'').split(/\r?\n/)
  const columns=h.split(',')
  return rows.map(line=>{
    const a=line.split(',')
    assert.equal(a.length,columns.length)
    return Object.fromEntries(columns.map((k,i)=>[k,a[i]]))
  })
}
function prep(venue,shift,c){
  const name=shift+'-'+c
  const raw=read(join(close,venue,name+'.csv.gz'))
  const choice=new Map(read(join(job,'ahead12',venue+'-'+shift+'-动作.csv.gz'))
    .filter(a=>a.币===c && a.来源!=='E').map(a=>[key(a.编号,a.跟随,a.时间),a.方案.split(' ').includes('临价')]))
  const items=new Map(read(join(flow,'完整',venue,name+'-flow.csv.gz')).map(d=>{
    const f=k=>num(d[k])
    const measures=d.t15?{closed15:+d.t15,closed60:+d.t60,closed240:+d.t240,move15:+d.m15,move60:+d.m60,
      move240:+d.m240,volumeRatio:f('volume'),recentVolumeRatio:f('recent'),
      efficiency6:+d.brief,efficiency36:+d.slow,activity:+d.activity}:null
    const reading=d.shift?{shift:+d.shift,quarter:+d.quarter,samples:+d.samples,first:f('first'),
      last:f('last'),score:f('score'),measures}:null
    return [+d.key,{key:+d.key,include:+d.include===1,reading}]
  }))
  const ledger=raw.map(d=>{
    const r={id:d.id,name:d.id.split('/').at(-1)}
    for(const k of ['key','at','mainAt','seen','kind','side','follow','version','extreme','price','close'])r[k]=+d[k]
    for(const k of ['quick','trial','last','formal','ready','extension'])r[k]=d[k]==='1'
    r.measures=d.used?Object.fromEntries(['used','standardHigh','standardLow','high','low','atr','distance','margin','volumeRatio'].map(k=>[k,+d[k]])):null
    const item=items.get(r.key)
    const id=key(r.id,r.follow,r.at)
    assert.equal(!!item,r.quick||r.trial)
    if(item){
      assert.equal(item.include,choice.get(id))
      choice.delete(id)
      count.actions+=Number(item.include)
      if(r.quick)count.Q++
      else{
        count.L++
        count.selected+=Number(item.include)
        count.unavailable+=Number(item.reading.score==null)
      }
    }
    const o=d.end?{at:+d.end,key:r.key,status:d.status,reason:''}:null
    const path=d.known?{at:+d.known,key:r.key,entry:+d.entry,finish:+d.finish,move:(d.finish/d.entry-1)*r.side}:null
    return {r,item,o,path}
  })
  assert.equal(choice.size,0)
  count.raw+=raw.length
  return ledger
}
function viewOf(batch,first,through,full){
  return {version:'chan-close-1.0',first:first<=through?first:null,notices:batch.map(x=>x.r),
    paths:batch.filter(x=>x.path&&(full||x.path.at<=through)).map(x=>x.path).sort((a,b)=>a.at-b.at),
    outcomes:batch.filter(x=>x.o&&(full||x.o.at<=through)).map(x=>x.o).sort((a,b)=>a.at-b.at)}
}
function run(venue,s,c){
  const ledger=prep(venue,s,c)
  const start=Date.UTC(2020,venue==='OKX'?0:8,1,0,s),end=Date.UTC(2026,11,26)
  const first=start+5*M,market=c+'-USDT-SWAP'
  function verify(at,replay){
    const after=at-90*day
    const batch=ledger.filter(x=>after<x.r.at&&x.r.at<=at)
    const active=batch.filter(x=>x.r.ready)
    const trial=viewOf(batch,first,at,false)
    const origin={tf:1,gaps:[],quote:{id:market},closeTrial:replay?viewOf(ledger.filter(x=>x.r.at>after-M&&x.r.at<=at+day),first,at,true):trial}
    const reply={market,tf:1,at,begin:start,version:'chan-close-flow-1.0',trial,
      items:batch.filter(x=>x.item).map(x=>x.item)}
    const tagged=attachCloseFlow(origin,at,reply)
    assert.ok(!origin.closeTrial.notices.some(x=>Object.hasOwn(x,'flow')))
    if(replay){
      assert.throws(()=>attachCloseFlow(origin,at+M,reply))
      assert.throws(()=>closeStudy(tagged,{closed:at-M},{plan:'flow'}))
      if(reply.items.length){
        const items=reply.items.slice()
        items[0]={...items[0],key:-1}
        assert.throws(()=>attachCloseFlow(origin,at,{...reply,items}))
        count.rejected++
      }
    }
    const stats=closeStudy(tagged,{closed:at},{plan:'flow'})
    const formal=new Set(active.filter(x=>x.r.formal).map(x=>identity(x.r,x.r.at)))
    assert.equal(stats.total,formal.size)
    const common=active.filter(x=>x.r.formal&&x.r.at-due>Math.max(after,first-5*M)&&x.r.at+due<=at)
    assert.equal(stats.common,common.length)
    const core=new Set(common.map(x=>identity(x.r,x.r.at)))
    const hit=x=>x.o && x.o.at<=at && x.o.status==='原极值确认' && formal.has(identity(x.r,x.o.at))
    const groups={quick:x=>x.r.quick,trial:x=>x.item?.include,formal:x=>x.r.formal,
      extra:x=>x.item?.include&&!x.r.quick,decisions:x=>x.r.trial&&!x.r.quick}
    for(const [name,fn] of Object.entries(groups)){
      const selected=active.filter(fn).reverse(),g=stats[name]
      assert.deepEqual(g.items.map(t=>t.r.key),selected.map(t=>t.r.key))
      const matured=selected.filter(x=>x.r.at+due<=at)
      if(!['formal','decisions'].includes(name)){
        assert.equal(matured.length,g.n)
        assert.equal(matured.filter(x=>x.path.move>0).length,g.good)
        assert.equal(matured.filter(hit).length,g.right)
        const linked=selected.filter(hit)
        assert.equal(linked.length,g.covered)
        const leads=linked.map(x=>(x.o.at-x.r.at)/M)
        assert.equal(Math.round(g.ahead*g.total),leads.reduce((a,b)=>a+b,0))
        assert.equal(g.joint,linked.filter(x=>core.has(identity(x.r,x.o.at)) && x.o.at>=x.r.at+10*M && x.path.move>0).length)
      }
      count.groups++
      if(!replay && name!=='decisions')continue
      const csv=closeCsv(tagged,stats,name)
      assert.ok(!/NaN|undefined|Infinity/.test(csv))
      const data=csv.trim().split('\r\n').slice(1)
      assert.equal(data.length,selected.length)
      for(const [i,line] of data.entries()){
        const a=line.slice(1,-1).split('","'),x=selected[i],r=x.r,d=x.item?.reading
        assert.equal(a.length,64)
        assert.equal(a[7],r.id)
        assert.equal(+a[11],r.at)
        assert.equal(+a[19],+!!x.item?.include)
        assert.equal(num(a[32]),x.o&&x.o.at<=at?x.o.at:null)
        assert.equal(num(a[38]),x.path&&x.path.at<=at?x.path.at:null)
        assert.equal(num(a[39]),r.formal?null:Number(r.at+due<=at && (!d||x.item.include)))
        assert.equal(num(a[52]),d?.score??null)
        assert.equal(num(a[53]),d?.measures?.closed15??null)
        assert.equal(num(a[55]),d?.measures?.closed240??null)
        count.rows++
      }
      count.csv++
    }
    if(replay)count.cut++
    else count.block++
  }
  for(let at=end;at>start;at-=90*day)verify(at,false)
  const opportunities=ledger.filter(x=>x.item?.reading)
  const tests=new Set([opportunities[0],opportunities.at(-1),opportunities.find(x=>x.item.include),
      opportunities.find(x=>!x.item.include && x.r.ready),opportunities.find(x=>x.o?.status!=='原极值确认')])
  for(const x of tests)if(x)for(const n of [-1,0,1,29,30,239,240])if(x.r.at+n*M<=end)verify(x.r.at+n*M,true)
  console.log(venue,s,c,count.raw,count.cut)
}
for(const v of ['OKX','Binance'])for(let s=0;s<5;s++)for(const c of ['BTC','ETH'])run(v,s,c)
assert.deepEqual([count.raw,count.Q,count.L,count.selected,count.unavailable,count.actions],[231239,109996,3447,1013,130,111000])
console.log('CLOSE_FLOW_GRID_PASS',JSON.stringify(count))
