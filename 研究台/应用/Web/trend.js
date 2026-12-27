import { $, api, download, esc, icon, local, num, pct, periodButtons, px, rate, tf, time, tone, val, signalList } from './common.js'

const direction=d=>icon(d>0?'up':d<0?'down':'flat')
function spark(row){
  const data=row.path
  if(data.length<2)return '—'
  const low=Math.min(...data),high=Math.max(...data)
  const path=data.map((p,i)=>`${i?'L':'M'}${i/(data.length-1)*98+1} ${28-25*(p-low)/(high-low||1)}`).join(' ')
  return `<svg class="mini ${tone(data.at(-1)-data[0])}" viewBox="0 0 100 31" preserveAspectRatio="none"><path d="${path}" vector-effect="non-scaling-stroke"/></svg>`
}
function paths(row){
  const h=px(row.resistance),l=px(row.support),period=tf(row.tf)
  if(row.resistance==null || row.support===row.resistance)return []
  return [
    ['up','上破观察',`${period}收盘高于 ${h}，随后回踩最低价守在上沿之上，再收过回踩柱高点。`,`回踩触及 ${h} 时重置。`],
    ['flat','区间内',`收盘仍在 ${l} 至 ${h} 内。影线越界只记试探，留意成交量变化。`,'收盘离开任一边界后，转入对应方向观察。'],
    ['down','下破观察',`${period}收盘低于 ${l}，随后反抽最高价仍低于下沿，再收破反抽柱低点。`,`反抽触及 ${l} 时重置。`]
  ]
}
function summarize(data){
  const {current:r,rows}=data
  const i=rows.findIndex(x=>x.tf===r.tf)
  const higher=rows[i+1],lower=rows[i-1]
  let summary=`${tf(r.tf)}${r.state.name}`
  if(higher)summary+=`，${tf(higher.tf)}${higher.state.name}`
  const notes=[]
  if(higher&&r.state.side){
    if(higher.state.side===r.state.side)notes.push('上级与本级同向')
    else if(higher.state.side)notes.push('上级与本级相反，方向尚未统一')
    else notes.push('上级暂无同向趋势')
  }
  if(lower)notes.push(`下级 ${tf(lower.tf)}${lower.state.name}`)
  if(r.volume!=null)notes.push(`本级量比 ${num(r.volume)}，${r.volume>=1.5?'成交放大':r.volume<.8?'成交偏淡':'接近近期常态'}`)
  if(data.previousHigh!=null)notes.push(r.close>data.previousHigh?'已收过此前 20 根高点':r.close<data.previousLow?'已收破此前 20 根低点':'仍在此前 20 根区间内')
  return {summary,text:notes.join('。')+(notes.length?'。':'')}
}
export async function showTrend(ctx,signal){
  const data=await api(`analysis?market=${ctx.market}&tf=${ctx.tf}&at=${ctx.at}`,null,signal)
  if(signal.aborted)return
  const {rows,current:r,stats:s,center:z}=data
  const levels=paths(r)
  const info=summarize(data)
  const ratio=(v)=>v==null?'—':pct(v/r.close-1)
  const stamps=['1 小时','4 小时','24 小时','7 天']
  const atLevel=r.resistance==null?50:100*(r.close-r.support)/(r.resistance-r.support||1)
  $('trend').innerHTML=`<div class="pagebar card">
    <div class="periods">${periodButtons(ctx.tf)}</div>
    <div class="group"><button class="btn" id="saveTrend">${icon('download')}保存分析</button><button class="btn" data-goto="board">返回盘面 ${icon('right')}</button></div>
  </div>
  <div class="trendgrid">
    <div class="column">
      <article class="card overview">
        <div class="row"><span class="muted">结构与动能 · ${tf(r.tf)}收盘 ${time(r.closed)}</span><span class="badge">仅用已收盘行情</span></div>
        <h1><span class="tonebox ${tone(r.state.side)}">${direction(r.state.side)}</span>${esc(info.summary)}</h1>
        <p>${esc(info.text)}</p>
        <div class="returns">${data.distances.map((d,i)=>`<div><small>近 ${stamps[i]}</small>${val(d.move,pct(d.move))}</div>`).join('')}</div>
      </article>
      <article class="card"><div class="titlebar"><h3>多周期趋势</h3><small>点击切换主周期</small></div>
      <div class="scroll"><table class="matrix"><thead><tr><th>周期</th><th>近期收盘</th><th>状态</th><th>ADX</th><th>RSI</th><th>量比</th><th>收盘价</th></tr></thead>
      <tbody>${rows.map(x=>`<tr data-tf="${x.tf}" class="${x.tf===r.tf?'selected':''}" title="${local(x.closed)}  ${esc(x.state.detail)}"><td><button>${tf(x.tf)}</button></td><td>${spark(x)}</td>
      <td><span class="flag ${tone(x.state.side)}">${x.state.name}</span></td>
      <td>${num(x.adx,1)}</td><td>${num(x.rsi,1)}</td><td>${num(x.volume)}</td><td>${px(x.close)}</td></tr>`).join('')}</tbody></table></div>
      <div class="footnote">${tf(r.tf)}判据　${esc(r.state.detail)}。按各周期最近完整收盘计算。</div></article>
      <article class="card historyStats"><div class="row"><h3>同状态历史表现</h3><small>${s.count} 个完整窗口</small></div>
      <p class="copy">在当前周期近 2,000 根内，从当前时点倒查同为“${r.state.name}”的互不重叠窗口，比较随后 ${s.horizon} 根的收盘变化。</p>
      ${s.count?`<div class="row"><span>上涨 ${val(1,s.up+' 次')}</span><span>平收 ${s.count-s.up-s.down} 次</span><span>下跌 ${val(-1,s.down+' 次')}</span></div>
      <div class="ratio"><i style="width:${s.up/s.count*100}%"></i><i style="width:${s.down/s.count*100}%"></i></div>
      <div class="row"><span>区间涨跌幅中位数 ${val(s.median,pct(s.median,4))}</span><small>未扣费用 · 不等于策略胜率</small></div>`:'<p class="muted">还没有足够的成熟样本。</p>'}
      </article>
    </div>
    <div class="column">
      <article class="card keylevels"><div class="row"><h3>关键价位</h3><small>最近 20 根 · 含当前收盘</small></div>
      <div class="levelnumbers"><div><small>区间下沿</small><b>${px(r.support)}</b><small>${ratio(r.support)}</small></div>
      <div><small>${tf(r.tf)}收盘</small><b>${px(r.close)}</b></div>
      <div><small>区间上沿</small><b>${px(r.resistance)}</b><small>${ratio(r.resistance)}</small></div></div>
      <div class="levelmark" style="--place:${atLevel}%"></div>
      <div class="row"><span>EMA20 / EMA50</span><b>${px(r.average)} / ${px(data.ema50)}</b></div>
      <div class="row"><span>ATR14 / 收盘价</span><b>${num(data.atr)} · ${data.atr==null?'—':rate(data.atr/r.close,2)}</b></div>
      <div class="row"><span>${z&&!z.active?'前一中枢':'笔级中枢'}</span><b>${z?px(z.low)+' – '+px(z.high):'待确认'}</b></div></article>
      <article class="card scenarios"><h3>后续路径与失效条件</h3>
      ${levels.map(([type,name,desc,reset])=>`<div class="path"><span class="tonebox ${type==='up'?'pos':type==='down'?'neg':'neutral'}">${icon(type)}</span><div>
      <b>${name}</b><p>${desc}</p><small>${reset}</small></div></div>`).join('')||'<p class="copy">尚无完整的价格区间。</p>'}</article>
      <article class="card events"><div class="row"><h3>最近的笔级信号</h3><small>可回到当时核对</small></div>${signalList(data.events.slice(0,3))}</article>
    </div>
  </div>`
  $('saveTrend').onclick=()=>{
    const md=[`# ${data.market} · ${tf(data.tf)} 走势分析`,`北京时间 ${local(data.at)}，本级最后收盘 ${local(r.closed)}。仅用本地已收盘数据。`,
      '## '+info.summary,info.text,r.state.detail, '## 多周期',
      ...rows.map(x=>`- ${tf(x.tf)} · ${local(x.closed)} 收盘 ${px(x.close)}，${x.state.name}，ADX ${num(x.adx)}，RSI ${num(x.rsi)}，量比 ${num(x.volume)}`),
      '## 后续路径',...levels.map(a=>a.slice(1).join('　')),
      `同状态最多回查 2,000 根，${s.count} 个不重叠的 ${s.horizon} 根窗口，上涨 ${s.up} 次，下跌 ${s.down} 次，中位涨跌 ${pct(s.median,4)}。未扣成本。`]
    download(`${data.market}-${data.tf}m-${data.at}.md`,new Blob([md.join('\n\n')],{type:'text/markdown'}))
  }
}
