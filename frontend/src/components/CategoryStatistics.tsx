import { BarChart3, FilterX } from 'lucide-react'
import { useMemo, useState } from 'react'
import type { CategoryStatistics as Statistics } from '../lib/types'

type Props={statistics:Statistics;enabledClasses:string[];selectedCode:string|null;language:'en'|'zh';onSelect:(code:string|null)=>void}

export function CategoryStatistics({statistics,enabledClasses,selectedCode,language,onSelect}:Props){
  const zh=language==='zh'; const [showZero,setShowZero]=useState(false)
  const rows=useMemo(()=>statistics.categories.filter(row=>enabledClasses.includes(row.code)&&(showZero||row.count>0)),[statistics.categories,enabledClasses,showZero])
  const maxCount=Math.max(1,...rows.map(row=>row.count))
  return <section className="category-statistics panel" aria-labelledby="category-statistics-title">
    <header><div><BarChart3/><div><h2 id="category-statistics-title">{zh?'缺陷类别统计':'Defect Category Statistics'}</h2><p>{zh?'仅统计经时间域确认且未被操作员排除的有效事件。':'Counts time-confirmed events that were not excluded by the operator.'}</p></div></div>{selectedCode?<button className="button secondary compact-button" onClick={()=>onSelect(null)}><FilterX/>{zh?'清除筛选':'Clear filter'}</button>:null}</header>
    <div className="statistics-summary">
      <div><span>{zh?'有效事件':'Effective events'}</span><strong>{statistics.effective_event_count}</strong></div>
      <div><span>{zh?'结构性':'Structural'}</span><strong>{statistics.structural_event_count}</strong></div>
      <div><span>{zh?'功能性':'Functional'}</span><strong>{statistics.functional_event_count}</strong></div>
      <div><span>{zh?'人工排除':'Excluded as Normal'}</span><strong>{statistics.excluded_normal_count}</strong></div>
    </div>
    <div className="category-bars">
      {rows.map(row=><button key={row.code} className={`category-bar ${selectedCode===row.code?'selected':''}`} onClick={()=>onSelect(selectedCode===row.code?null:row.code)} aria-pressed={selectedCode===row.code}>
        <span className="category-label"><b>{row.code}</b><span>{row.name}</span></span>
        <span className="category-track" aria-hidden="true"><i style={{width:`${row.count/maxCount*100}%`}}/></span>
        <span className="category-values"><b>{row.count}</b><span>{(row.share*100).toFixed(1)}%</span><small>{zh?'平均':'avg'} {(row.average_peak_probability*100).toFixed(1)}% · {zh?'最高':'max'} {(row.maximum_peak_probability*100).toFixed(1)}%</small></span>
      </button>)}
      {!rows.length?<p className="empty-statistics">{zh?'启用类别中没有有效缺陷事件。':'No effective defect events in the enabled classes.'}</p>:null}
    </div>
    <button className="text-button zero-category-toggle" onClick={()=>setShowZero(value=>!value)}>{showZero?(zh?'隐藏零结果类别':'Hide zero-result classes'):(zh?'显示已启用的零结果类别':'Show enabled zero-result classes')}</button>
  </section>
}
