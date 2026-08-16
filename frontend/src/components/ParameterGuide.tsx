import { ArrowLeft, BookOpenCheck, X } from 'lucide-react'
import { useEffect } from 'react'
import { parameterGuide } from './parameterGuideData'

export function ParameterGuide({language,onClose}:{language:'en'|'zh';onClose:()=>void}) {
  const zh=language==='zh'
  useEffect(()=>{
    const handler=(event:KeyboardEvent)=>{if(event.key==='Escape')onClose()}
    window.addEventListener('keydown',handler)
    return()=>window.removeEventListener('keydown',handler)
  },[onClose])
  return <div className="modal-layer parameter-guide-layer" onMouseDown={(event)=>{if(event.target===event.currentTarget)onClose()}}>
    <section className="parameter-guide panel" role="dialog" aria-modal="true" aria-labelledby="parameter-guide-title">
      <header><div><BookOpenCheck/><div><h2 id="parameter-guide-title">{zh?'分析参数说明':'Analysis Parameter Guide'}</h2><p>{zh?'参数如何进入实际算法与结果':'How each setting is consumed by the analysis pipeline'}</p></div></div><button className="icon-button" onClick={onClose} aria-label={zh?'关闭':'Close'}><X/></button></header>
      <div className="parameter-guide-content">{parameterGuide[language].map(([title,body])=><section key={title}><h3>{title}</h3><p>{body}</p></section>)}</div>
      <footer><button className="button primary" onClick={onClose}><ArrowLeft/>{zh?'返回参数设置':'Back to Parameters'}</button></footer>
    </section>
  </div>
}
