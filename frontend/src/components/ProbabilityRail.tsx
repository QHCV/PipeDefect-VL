import type { Frame, Label } from '../lib/types'

export function ProbabilityRail({ frame, labels, threshold }: { frame: Frame | null; labels: Label[]; threshold: number }) {
  const sorted = [...labels].sort((a,b)=>(frame?.probabilities[b.code]??0)-(frame?.probabilities[a.code]??0))
  return <section className="probability-panel panel">
    <div className="panel-heading"><div><h2>Frame probabilities</h2><p>Independent sigmoid outputs</p></div><span className="threshold-readout">Threshold {threshold.toFixed(2)}</span></div>
    <div className="probability-list">
      {sorted.map((label)=>{const value=frame?.probabilities[label.code]??0; return <div className={`probability-row ${value>=threshold?'detected':''}`} key={label.code} title={label.description}><span className={`class-code ${label.category}`}>{label.code}</span><span className="class-name">{label.name}</span><span className="bar"><i style={{width:`${value*100}%`}}/></span><output>{(value*100).toFixed(1)}%</output></div>})}
    </div>
  </section>
}
