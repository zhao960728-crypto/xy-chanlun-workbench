"""分钟时钟离线验收。独立核对分钟价格字节、报表、同版配对、到时揭示和关键操作。"""
from __future__ import annotations
import argparse,hashlib,json,csv
from pathlib import Path
import numpy as np
from playwright.sync_api import sync_playwright
from 分型样本 import M,END,digest,read_csv,ms,COINS
from 分钟估计 import files
from 分钟对照页 import FIRST,PLANS

PRICE="""async coin=>{
 const check=(s,m)=>{if(!s)throw Error(m)}
 const a=await bars(venue+'-'+coin)
 const bytes=await crypto.subtle.digest('SHA-256',a)
 const sha=Array.from(new Uint8Array(bytes),c=>c.toString(16).padStart(2,'0')).join('')
 let alerts=0,trial=0,covered=0,formal=0,absent=0
 const targets=new Set(data.formal.map(f=>[f.coin,f.id,f.follow,f.ext,f.price,f.at].join(':')))
 for(const x of data.q){
  if(x.coin!==coin)continue
  check(x.at===x.plans.q.at&&x.at%(5*M)===0,'首报')
  for(const k of plans){
   const m=x.plans[k]
   if(!m){absent++;continue}
   alerts++
   const j=(m.at-meta.first)/M
   check(j%1===0&&m.at>=x.at&&m.main<=m.at&&m.at<m.main+5*M,'分钟格')
   if(m.at+30*M<=meta.end)check(m.op===a[4*j]&&m.cl===a[4*(j+29)+3],'取价')
   if(m.at+32*M<=meta.end){
    check(m.delay[0]===a[4*(j+2)]&&m.delay[1]===a[4*(j+31)+3],'迟两分')
    trial++
   }
   if(m.resolved!==null)check(m.resolved>m.at&&m.resolved<=m.at+240*M,'处置界')
   if(m.win){
    check(targets.has([coin,x.id,x.follow,m.ext,m.p,m.resolved].join(':')),'命中')
    covered++
   }
  }
 }
 for(const f of data.formal){
  if(f.coin!==coin)continue
  const j=(f.at-meta.first)/M
  if(f.at+30*M>meta.end)continue
  check(Math.abs((a[4*(j+29)+3]-a[4*j])*f.side*10000/a[4*j]-f.bp)<1e-6,'正式价')
  formal++
 }
 return {根数:a.length/4,哈希:sha,发报:alerts,延迟:trial,已确认:covered,正式取价:formal,未发:absent}
}"""

SUMMARY="""()=>{
 const result={total:{},pairs:{},parts:{},checks:0}
 const check=(s,m)=>{if(!s)throw Error(m)}
 for(const w of Object.keys(meta.windows)){
  $('window').value=w;renderStats()
  const raw=map.q
  const rows=$$('#slip tbody tr')
  for(const u of table){
   const key=w+'/'+u.k
   const values=[u.n,u.wins,u.hits,u.count,u.hit,u.sw,u.sn,u.rate,u.ok,u.coverage,u.total,u.bp,u.lead,u.wait]
   const missing=[...raw.covered.keys()].filter(k=>!u.covered.has(k)).length
   const add=[...u.covered.keys()].filter(k=>!raw.covered.has(k)).length
   result.total[key]=[...values,add,missing]
   const pairs=countPairs(raw,u)
   const late=pairs.filter(a=>a.dt>0&&a.dt<30)
   result.pairs[key]=[pairs.length,pairs.filter(a=>a.dt>=30).length,late.length,...['before','after','fixed'].map(k=>late.filter(x=>x[k]).length)]
   const splits={}
   let fixed=0,roll=0
   for(const a of u.due){
    const x=a.x
    fixed+=Number(x.side*(a.m.cl-a.m.delay[0])>0)
    roll+=Number(x.side*(a.m.delay[1]-a.m.delay[0])>0)
    for(const [tag,v] of Object.entries({原有向格:x.family+'·'+x.reg,点型:x.point,点类:x.family,原行情:x.state,原分支:x.branch,币:x.coin,动作:a.m.action})){
     const hit=splits[tag+'/'+v]??=[0,0,0]
     hit[0]++;hit[1]+=Number(a.bp>0);hit[2]+=Number(a.m.win)
    }
   }
   const cells=rows[plans.indexOf(u.k)].querySelectorAll('small')
   const line=Array.from(cells,e=>e.textContent)
   for(const total of [u.wins,fixed,roll])check(line.includes(total+' / '+u.n),key+'迟取表')
   result.parts[key]=splits
   result.checks++
  }
 }
 $('window').value='近期';renderStats()
 return result
}"""

TIME="""async coin=>{
 const check=(s,m)=>{if(!s)throw Error(m)}
 const t=data.q.filter(x=>x.coin===coin)
 let count=0,frames=0,stages=0,secret=0
 const picks=new Set()
 for(const k of plans){
  const b=t.filter(x=>!x.plans[k])
  if(b.length)picks.add(b[0])
  const c=t.filter(x=>x.plans[k])
  for(const a of new Set(c.map(x=>x.plans[k].action)))picks.add(c.find(x=>x.plans[k].action===a))
  for(const a of new Set(c.map(x=>x.plans[k].status)))picks.add(c.find(x=>x.plans[k].status===a))
  picks.add(c.reduce((a,b)=>a.plans[k].at-a.at>b.plans[k].at-b.at?a:b))
 }
 for(let i=0;i<t.length;i+=Math.ceil(t.length/22))picks.add(t[i])
 for(const x of t.slice(-3))picks.add(x)
 cases=[...picks]
 listing()
 for(let i=0;i<cases.length;i++){
  const x=cases[i]
  ref=plans[i%plans.length]
  await loadCase(i)
  const times=new Set([-5,-1,0,1,3,5,30,32,240,data.limit])
  for(const m of Object.values(x.plans))if(m){
   for(const h of [-1,0,1,2,3,29,30,31,32])times.add((m.at-x.at)/M+h)
   if(m.resolved)for(const h of [-1,0])times.add((m.resolved-x.at)/M+h)
   check(m.at-x.at+240*M<=data.limit*M,'时间窗')
  }
  count++
  for(const f of [...times].sort((a,b)=>a-b)){
   if(f>+$('line').max)continue
   setFrame(f)
   const now=x.at+f*M
   check(chart.end+1===(now-meta.first)/M&&chart.marks.size===new Set(Object.values(x.plans).filter(m=>m&&m.at<=now).map(m=>m.at)).size,'可见柱')
   for(const k of plans){
    const m=x.plans[k],cells=$('actual').querySelector('tr[data-plan='+k+']').cells
    const txt=Array.from(cells,e=>e.textContent)
    check(txt.length===8,'列表宽')
    if(!m||m.at>now){
     check(txt[1]==='暂未发报'&&txt.slice(2).every(v=>v==='—'),'发报之前')
     continue
    }
    check(txt[1].startsWith(hm(m.at))&&txt[2].startsWith(m.action)&&txt[3].startsWith(price(m.p)),'真实发报')
    const d=(now-m.at)/M
    if(m.bounds){
     check(txt[2].includes(price(m.bounds[0])+' 至 '+price(m.bounds[1])),'标准柱范围')
     check(x.side>0?quotes[4*((m.at-meta.first)/M)-1]<m.bounds[0]:quotes[4*((m.at-meta.first)/M)-1]>m.bounds[1],'越界已收价')
    }
    check(txt[4]===(d>=1?price(m.op):'—'),'未收开价')
    check(txt[5]===(d>=30?price(m.cl):'—'),'未收终价')
    check(txt[6].startsWith(d>=30?signed(move(x,m)):'—'),'未到顺向')
    const resolved=m.resolved!==null&&m.resolved<=now
    check(txt[7].startsWith(resolved?m.status:d>=240?'观察期满':'待核验'),'未来处置')
    stages++
   }
   const current=x.plans[ref]
   if(!current||current.at>now)check(!$('delayed').textContent,'延迟提前')
   else{
    const h=(now-current.at)/M
    check($('delayed').textContent.includes('第三分开 '+(h>=3?price(quotes[4*((current.at-meta.first)/M+2)]):'—')),'延迟开价')
    check($('delayed').textContent.split('待收').length-1===Number(h<30)+Number(h<32),'延迟终价')
   }
   if(f===0||f===3){
    const snap=()=>['bars','actual','standing','delayed','ohlc','info'].map(k=>$(k).innerHTML).join('!')
    const before=snap(),j=(chart.end+1)*4,z=quotes.slice(j,j+320)
    const keep=x.plans
    quotes.fill(-123456,j,j+z.length)
    x.plans=Object.fromEntries(plans.map(k=>{
      const a=keep[k]
      if(!a||a.at>now)return [k,null]
      const b={...a,op:1,cl:2,delay:[3,4]}
      if(!a.resolved||a.resolved>now){b.resolved=null;b.status='不可见'}
      return [k,b]
    }))
    setFrame(f);check(snap()===before,'未来价格和结论扰动')
    quotes.set(z,j);x.plans=keep;secret++
   }
   frames++
  }
 }
 goHome();ref='r';renderStats()
 return {样本:count,时间步:frames,已发逐格:stages,隐藏未来:secret}
}"""

def raw_hash(seq):
    h=hashlib.sha256()
    i=FIRST
    for p in seq:
        a=np.loadtxt(p,delimiter=',',skiprows=1,usecols=(0,1,2,3,4),ndmin=2)
        a=a[(a[:,0]>=FIRST)&(a[:,0]<END)]
        if not len(a):continue
        assert np.array_equal(a[:,0],i+M*np.arange(len(a)))
        i+=len(a)*M
        cents=np.rint(100*a[:,1:]).astype('<i4')
        assert np.array_equal(a[:,1:],cents/100)
        h.update(cents.tobytes())
        if i==END:break
    assert i==END
    return h.hexdigest()


def validate(calc,compiled,edge,venue):
    reports=[]
    for filename,key,fields in [
        ('方案','total','满期 顺向 命中 正式点 提前覆盖 整套顺向 整套总数 顺向率 确认率 覆盖率 整套顺向率 均值bp 全体平均早分钟 平均等待分 新增 丢失'),
        ('配对','pairs','同版 同版晚30分及以上 可比推迟 条件原顺向 各自顺向 同截止顺向'),
        ('分组','parts','满期 顺向 命中')]:
        n=0
        for row in read_csv(calc/(filename+'.csv')):
            plan=PLANS.get(row['方案'])
            if not plan:continue
            name=row['分期']+'/'+plan
            got=compiled[key][name]
            if key=='parts':
                got=got[row['维度']+'/'+row['分组']]
            assert len(got)==len(fields.split())
            for field,value in zip(fields.split(),got):
                if not row[field]:
                    assert value is None
                else:
                    assert abs(float(row[field])-value)<1e-5,(name,field,row[field],value)
            n+=1
        reports.append((filename,n))
    if edge:
        score=edge/('u1'+venue[0])
        num=parts=pairs=0
        fields='满期 顺向 命中 正式点 提前覆盖 整套顺向 整套总数 顺向率 确认率 覆盖率 整套顺向率 均值bp 全体平均早分钟 平均等待分 新增 丢失'.split()
        for row in read_csv(score/'方案.csv'):
            if row['方案']!='收盘越界':continue
            name=row['分期']+'/e'
            values=compiled['total'][name]
            for field,got in zip(fields,values,strict=True):
                assert abs(float(row[field])-got)<1e-5 if row[field] else got is None,(name,field,row[field],got)
            num+=1
        for row in read_csv(score/'分组.csv'):
            if row['方案']!='收盘越界' or row['维度']=='行情与点型':continue
            name=row['分期']+'/e'
            tag={'行情':'原行情','有向格':'原有向格'}.get(row['维度'],row['维度'])
            got=compiled['parts'][name][tag+'/'+row['分组']]
            assert got==[int(row[k]) for k in ('满期','顺向','命中')]
            parts+=1
        for row in read_csv(edge/'compare5/分格明细.csv'):
            if row['平台']!=venue or row['方案']!='收盘越界' or row['点型']!='全部' or row['行情']!='全部':continue
            name=row['分期']+'/e'
            got=compiled['pairs'][name]
            assert [got[0],*got[2:]]==[int(row[k]) for k in ('同组同版','可比推迟','可比原顺向','可比各自顺向','可比同截止顺向')]
            pairs+=1
        assert pairs==num==14 and parts>0
        reports.extend([('越界方案',num),('越界分组',parts),('越界配对',pairs)])
    assert reports[0][1]+(num if edge else 0)==compiled['checks']
    return dict(reports)


def run(target,dest,inputs,edge=None):
    roots={k:(Path(cache),Path(calc)) for k,cache,calc in inputs}
    dest.mkdir(parents=True,exist_ok=False)
    result={'页面字节':target.stat().st_size,'页面哈希':digest(target)}
    errors=[];outside=[]
    with sync_playwright() as p:
        br=p.chromium.launch(headless=True)
        page=br.new_page(viewport=dict(width=1440,height=960),offline=True)
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('console',lambda m:errors.append(m.text[:150]) if m.type=='error' else None)
        page.on('request',lambda r:outside.append(r.url) if not r.url.startswith('file:') else None)
        page.set_default_timeout(18000)
        page.goto(target.resolve().as_uri())
        page.wait_for_selector('#compare tbody tr')
        def wait_check(expr,arg=None):
            for _ in range(180):
                if page.evaluate(expr,arg):
                    return
                page.wait_for_timeout(65)
            raise AssertionError((expr,errors))
        def shot(k):
            page.screenshot(path=str(dest/(k+'.png')),full_page=True)
        assert set(page.evaluate('meta.venues'))==set(roots)
        for v,(cache,calc) in roots.items():
            page.click('[data-venue='+v+']')
            wait_check('v=>venue===v&&!document.getElementById("main").hidden',arg=v)
            item=result[v]={}
            for c in COINS:
                stats=page.evaluate(PRICE,c)
                assert stats['哈希']==raw_hash(files(cache,v,c))
                item[c]=stats
                print('RAW',v,c,stats,flush=True)
            item['报表']=validate(calc,page.evaluate(SUMMARY),edge,v)
            print('TABLE',v,item['报表'],flush=True)
            for c in COINS:
                item[c]['回放']=page.evaluate(TIME,c)
                print('CLOCK',v,c,item[c]['回放'],flush=True)
        page.select_option('#window','长期')
        page.select_option('#kind','三类')
        page.select_option('#side','-1')
        page.select_option('#coin','ETH')
        page.click('[data-method="d"]')
        page.select_option('#state','震荡')
        page.select_option('#branch','延伸快验')
        page.select_option('#outcome','better')
        assert page.evaluate("cases.length>0&&cases.every(x=>x.state==='震荡'&&x.coin==='ETH'&&x.point==='三卖'&&x.branch==='延伸快验'&&move(x,x.plans.q)<=0&&move(x,x.plans.d)>0)")
        page.click('#playNow')
        page.wait_for_selector('#actual table td')
        assert '暂未发报' in page.locator('[data-plan="d"]').inner_text()
        page.click('#retry')
        assert page.evaluate("frame===-5&&document.getElementById('actual').innerText.split('暂未发报').length===plans.length+1")
        page.click('[data-at="0"]')
        page.keyboard.press('ArrowRight')
        assert page.evaluate('frame===1')
        page.keyboard.press('Shift+ArrowRight')
        assert page.evaluate('frame===6')
        page.click('#tz')
        assert '北京' in page.locator('#date').inner_text()
        page.click('#tz')
        page.click('#next')
        wait_check("slot===1&&frame===0")
        page.click('#prev')
        wait_check("slot===0&&frame===0")
        page.click('#auto')
        wait_check("frame>0")
        page.click('#auto')
        assert page.evaluate("ticker===null")
        page.click('[data-at="240"]')
        assert page.evaluate('frame===240')
        page.click('#home')
        for field,choice in [('state',''),('branch',''),('outcome',''),('side','0'),('kind',''),('coin',''),('window','近期')]:
            page.select_option('#'+field,choice)
        page.click('[data-method=e]' if edge else '[data-method=r]')
        shot('六种时点' if edge else '五种时点')
        page.select_option('#branch','延伸快验')
        page.select_option('#outcome','later')
        page.click('#openCases')
        page.wait_for_selector('#actual table td')
        shot('原快验')
        page.click('[data-at="32"]')
        shot('推后两分钟')
        result['屏宽']=[]
        for player in [True,False]:
            if not player:page.click('#home')
            for w in [320,360,390,412,525,710,711,770,900,1024,1051,1150,1280,1366,1440]:
                page.set_viewport_size(dict(width=w,height=850))
                page.wait_for_timeout(60)
                assert page.evaluate('document.body.scrollWidth<=window.innerWidth+1'),(player,w)
                if w==390:shot('小屏回放' if player else '小屏对照')
                result['屏宽'].append([player,w])
        if edge:
            page.goto(target.resolve().as_uri()+'#venue=Binance&window=长期&kind=三类&side=-1&state=下行&branch=分型快验&plan=e')
            page.reload()
            page.wait_for_selector('#compare tbody tr')
            assert page.evaluate("venue==='Binance'&&ref==='e'&&val('window')==='长期'&&cases.length>0&&cases.every(x=>x.state==='下行'&&x.point==='三卖'&&x.branch==='分型快验')")
            result['联动']=page.evaluate('cases.length')
        br.close()
    assert not outside and not errors,(outside,errors)
    result.update(外网请求=outside,页面错误=errors)
    (dest/'分钟页核验.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    print('MINUTE_PAGE_PASS',len(result['屏宽']),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target',type=Path)
    parser.add_argument('dest',type=Path)
    parser.add_argument('--input',nargs=3,action='append',required=True,metavar=('平台','分钟目录','时钟目录'))
    parser.add_argument('--edge',type=Path)
    args=parser.parse_args()
    run(args.target,args.dest,args.input,args.edge)
