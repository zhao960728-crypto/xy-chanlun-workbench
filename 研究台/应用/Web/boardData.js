// 这里只整理已经收盘的数值和版本，不从右端状态倒推历史，也不在缩放时重算指标。
export const defaults={
  osc:'macd',compare:'',ema:true,ema20:true,ema50:true,ema200:true,boll:false,channel:false,
  chan:true,pens:true,segments:true,zones:true,points:true,preview:false,volumeMean:true,selected:true,quick:true,priceWatch:false,
  gates:true,fan:true,median:false,pulse:true,pulseHour:false
}
export const oscillators={macd:'MACD',rsi:'RSI',kdj:'KDJ',dmi:'DMI',atr:'ATR%',bbw:'布林带宽'}

export function prepareBoard(data){
  const width=data.tf*60000
  const {events,initialPending}=data.overlay
  const slot=r=>r.kind*r.side
  const pending=new Map(initialPending.map(r=>[slot(r),r]))
  const chanLog=data.chanLog??{notices:[],resolutions:[],version:''}
  const resolved=new Map(chanLog.resolutions.map(r=>[noticeKey(r),r]))
  const directions=new Map((chanLog.directions??[]).map(r=>[directionKey(r),r]))
  const priceLog=data.priceLog
  const outcomes=new Map((priceLog?.outcomes??[]).map(r=>[r.key,r]))
  const paths=new Map((priceLog?.paths??[]).map(r=>[r.key,r]))
  const backgrounds=new Map((data.priceContext?.rows??[]).map(r=>[r.key,r]))
  const pricePrior=new Map((data.priceContext?.prior??[]).map(r=>[r.key,r]))
  const flowReadings=new Map((data.priceFlow?.items??[]).map(r=>[r.key,r]))
  const trials=[data.priceTiming,data.priceMinute,data.priceEdge].filter(Boolean)
  const index=field=>new Map(trials.flatMap(t=>t[field]??[]).map(r=>[r.key,r]))
  const waitOutcomes=index('outcomes')
  const waitPaths=index('paths')
  const latePaths=index('delayed')
  const byWait=new Map()
  for(const r of trials.flatMap(t=>t.notices??[])){
    // 本柱途中提前的分钟记录只跟随本柱收盘导出。保留原实际时刻。
    const at=Math.ceil(r.at/width)*width
    if(!byWait.has(at))byWait.set(at,[])
    byWait.get(at).push(r)
  }
  const signals=new Map()
  for(const item of priceLog?.notices??[]){
    if(!signals.has(item.at))signals.set(item.at,[])
    signals.get(item.at).push(item)
  }
  const closes=data.penCloses??[]
  let head=events.length,center=null,change=0,through=0,noticed=0,pen=0
  const rows=data.bars.map((values,i)=>{
    const [openTime,open,high,low,close,volume,ema20,ema50,ema200,upper,mid,lower,
      dif,dea,hist,rsi,adx,plus,minus,atr,ratio]=values
    const closed=openTime+width
    while(pen<closes.length && closes[pen]<=closed)pen++
    const lastPen=pen && closes[pen-1]>closed-data.readings[i].count*width?closes[pen-1]:null
    // 事件以倒序传输，同一收盘严格按原账本的写入顺序处理。跨缺口时以断点撤销为准。
    while(head>0 && events[head-1].at<=openTime)head--
    const current=[]
    while(head>0 && events[head-1].at<=closed){
      const r=events[--head]
      if(r.preview)pending.set(slot(r),r)
      else pending.delete(slot(r))
      current.push(r)
    }
    while(change<data.centers.length && data.centers[change].at<=closed)center=data.centers[change++].center
    const begin=through
    while(through<data.changes.length && data.changes[through].at<=closed)through++
    while(noticed<chanLog.notices.length && chanLog.notices[noticed].at<=openTime)noticed++
    const start=noticed
    while(noticed<chanLog.notices.length && chanLog.notices[noticed].at<=closed)noticed++
    return {openTime,closed,open,high,low,close,volume,ema20,ema50,ema200,upper,mid,lower,
      dif,dea,hist,rsi,adx,plus,minus,atr,ratio,...data.readings[i],
      center,current,head,pulse:data.pulses?.[i],backdrop:data.backdrop?.[i],activity:data.activity?.[i],
      pending:[...pending.values()],through,changes:data.changes.slice(begin,through),
      lastPen,penBars:lastPen==null?null:(closed-lastPen)/width,
      noticed,notices:chanLog.notices.slice(start,noticed),priceSignals:signals.get(closed)??[],waitSignals:byWait.get(closed)??[],
      gap:i>0 && data.bars[i-1][0]+width!==openTime}
  })
  return {...data,rows,width,chanLog,resolved,directions,outcomes,paths,backgrounds,pricePrior,flowReadings,waitOutcomes,waitPaths,latePaths}
}

const noticeKey=r=>[r.id,r.version,r.seen].join('|')
const directionKey=r=>[r.id,r.version,r.noticeAt??r.at].join('|')
export function noticeState(view,r,closed){
  if(r.at>closed)return null
  const result=view.resolved.get(noticeKey(r))
  const known=result?.at<=closed?result:null
  const outcome=view.directions.get(directionKey(r))
  const direction=outcome?.at<=closed?outcome:null
  const deadline=r.at+48*view.width
  // 光标右方的缺口不能使当前读数提前中断。已经处置的版本也须留足完整观察期。
  const interrupted=known?.reason==='行情断点' && known.at<=deadline ||
    (view.gaps??[]).some(g=>g.start<Math.min(closed,deadline) && g.end>r.at)
  const hit=known?.status==='原极值确认' && known.at<=deadline
  const expired=(known?.at??closed)>deadline || (!known && closed===deadline)
  return {known,direction,hit,expired,interrupted,mature:!interrupted && closed>=deadline,
    label:known?.reason==='行情断点'?'行情断点':expired?'超出48根':known?.status??'待确认',
    lead:hit?(known.at-r.at)/view.width:null}
}

export function channelState(b){
  if(b.high20==null)return '预热中'
  if(b.close>b.high20)return '收盘上破'
  if(b.close<b.low20)return '收盘下破'
  if(b.high>b.high20 && b.low<b.low20)return '双向试探'
  if(b.high>b.high20)return '上探回落'
  if(b.low<b.low20)return '下探收回'
  if(b.close===b.high20 || b.close===b.low20)return '触及边界'
  return '区间内'
}

export function phaseLabel(r){
  return !r.preview && ['候选','修订'].includes(r.phase)?'同刻替换':r.phase
}

export function marksAt(row,options){
  const marks=row.current.filter(r=>(options.points && r.phase==='确认') || (options.preview && r.preview))
  const observed=options.priceWatch?(row.priceSignals??[]).filter(r=>r.watch):[]
  for(const r of row.notices??[]){
    const stage=options.quick && r.quick?'快':options.selected && r.selected?'选':''
    if(stage && !observed.some(x=>x.id===r.id && x.follow===r.follow && x.version===r.version))
      marks.push({...r,preview:true,stage})
  }
  for(const r of observed)marks.push({...r,preview:true,stage:'观'})
  return marks
}
