import { api, esc, local, num, signed, time, tone } from './common.js'

const minute=60000,day=1440*minute
const check=pass=>{if(!pass)throw Error('量价试算与当前盘面不一致，请刷新行情后重试。')}

// 延迟加载时盘面可能已刷新。核对截至光标的全量事件、已知处置与取价结果。
// 只创建副本，原快验、逐分和仅余一分钟的时钟永远不被选项覆盖。
export function attachCloseFlow(view,through,reply){
  const {version,market,tf,at,begin,trial,items}=reply,origin=view.closeTrial
  check(version==='chan-close-flow-1.0' && market===view.quote.id && tf===view.tf && at===through &&
    begin<at && trial.first===(origin.first>at?null:origin.first) && trial.version===origin.version)
  const notices=origin.notices.filter(r=>r.at>at-90*day && r.at<=at)
  const keys=new Set(notices.map(r=>r.key))
  const equals=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
  check(equals(notices,trial.notices))
  for(const group of ['outcomes','paths']){
    check(equals(origin[group].filter(r=>r.at<=at && keys.has(r.key)),trial[group]))
  }
  let pos=0
  const tagged=notices.map(r=>{
    if(!(r.quick||r.trial))return {...r,flow:false,decision:null}
    const x=items[pos++],d=x?.reading
    check(x?.key===r.key && typeof x.include==='boolean')
    if(r.quick)check(d===null && (x.include||!r.trial))
    else{
      const z=new Date(r.at),q=Date.UTC(z.getUTCFullYear(),3*Math.floor(z.getUTCMonth()/3),1)
      check(d && d.shift===r.at/minute%5 && d.quarter===q && d.samples>=0 &&
        (d.samples===0?d.first===null && d.last===null:
          d.first>=begin && d.last-d.first===(d.samples-1)*5*minute && d.last+day+240*minute<q) &&
        (d.samples<17280?d.score===null:Number.isFinite(d.score)) && x.include===(d.score>0))
      if(d.measures)for(const n of [15,60,240]){
        const t=d.measures['closed'+n]
        check(t<=r.at && t>r.at-n*minute && (t/minute-d.shift)%n===0)
      }
    }
    return {...r,flow:x.include,decision:d}
  })
  check(pos===items.length)
  return {...view,closeTrial:{...trial,notices:tagged},closeFlow:{version,begin,at}}
}

export async function requestCloseFlow(view,through,signal){
  const args=new URLSearchParams({market:view.quote.id,tf:view.tf,at:through})
  return attachCloseFlow(view,through,await api('close-flow?'+args,null,signal))
}

export const decisionText=r=>!r.decision?'':r.flow?'同向补报':
  r.decision.score==null?'训练不足':r.decision.score===0?'读数为零':'方向相反'
const points=d=>d.score==null?'无读数':signed(d.score,6)
export function directionTitle(r){
  const d=r.decision
  if(!d)return ''
  return `<div class="row ct-decision"><span>量价方向 <b class="${tone(d.score)}">${points(d)}</b> · ${decisionText(r)}</span>
    <span>普通五分钟训练 ${num(d.samples,0)} 条</span></div>`
}

export function directionDetails(r){
  const d=r.decision
  if(!d)return ''
  const v=d.measures
  return `<div>本次读数 ${signed(d.score,10)} · 五分钟起点偏移 ${d.shift} 分 · 更新日 ${local(d.quarter)}</div>
    <div>训练收盘 ${d.samples?local(d.first)+' 至 '+local(d.last):'暂无可用历史'}</div>
    ${v?`<div>已收方向强度 · ${[15,60,240].map(n=>n+' 分 '+signed(v['move'+n],3)+'（'+time(v['closed'+n])+'）').join(' · ')}</div>
    <div>完整五分钟量比 ${num(v.volumeRatio,2)}× · 近半小时量比 ${num(v.recentVolumeRatio,2)}× · 近三小时方向效率 ${signed(v.efficiency36,3)}</div>`:''}`
}

export function decisionSummary(study){
  const {items}=study.decisions
  const missing=items.filter(x=>x.r.decision.score==null).length
  const n=study.extra.items.length
  return `<div class="ct-decision-summary" data-flow-count="${items.length}">
    <div>逐分首个机会 <b>${items.length}</b>　同向 <b>${n}</b>　未同向 <b>${items.length-missing-n}</b>　训练不足 <b>${missing}</b></div>
    <div>本地行情自 ${local(study.meta.begin)} 起。训练最多用两年，历史起点变化可能改变是否补报。</div>
    <div>只检查首次逐分机会。读数为零、负数或训练不足时，继续等原快验。“判定依据”列出所有已预热机会。</div>
  </div>`
}

export const directionNotes=meta=>`<p>量价同向 · 按首个逐分机会的实际收盘重组已收五分钟、十五分钟、一小时和四小时，结合分钟冲力、方向效率与成交量。正数支持本点方向，数值不代表概率。原快验和正式点不额外筛选。</p>
  <p>每个 UTC 季初更新，在同币同起点的普通五分钟中留出 1 天及 240 分钟，训练至少 17,280 条。训练明细以北京时间显示。量价条件只能减少部分试报，未保证顺向率改善。${esc(meta.version)}</p>`

export const flowColumns=['量价方案版本','本地起点UTC毫秒','判定','实际偏移分','训练季初UTC毫秒','训练样本','训练首条UTC毫秒',
  '训练末条UTC毫秒','原方向读数','15分已收UTC毫秒','60分已收UTC毫秒','240分已收UTC毫秒','15分强度','60分强度','240分强度',
  '完整五分量比','近半小时量比','近半小时效率','近三小时效率','活跃度']
export function flowFields(meta,r){
  const d=r.decision,v=d?.measures
  return [meta.version,meta.begin,decisionText(r),d?.shift,d?.quarter,d?.samples,d?.first,d?.last,d?.score,
    v?.closed15,v?.closed60,v?.closed240,v?.move15,v?.move60,v?.move240,v?.volumeRatio,v?.recentVolumeRatio,
    v?.efficiency6,v?.efficiency36,v?.activity]
}
