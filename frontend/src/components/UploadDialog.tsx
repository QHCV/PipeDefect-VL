import { FileVideo2, Settings2, Upload, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { AppConfig, Parameters } from '../lib/types'
import { ParameterDrawer } from './ParameterDrawer'

type Props = {
  open: boolean
  config: AppConfig
  defaultParameters: Parameters
  onClose: () => void
  onSubmit: (file: File, metadata: Record<string, string>, parameters: Parameters) => Promise<void>
  language?: 'en'|'zh'
}

export function UploadDialog({ open, config, defaultParameters, onClose, onSubmit, language='en' }: Props) {
  const [file, setFile] = useState<File | null>(null)
  const [url, setUrl] = useState('')
  const [parameters, setParameters] = useState<Parameters>(()=>structuredClone(defaultParameters))
  const [metadata, setMetadata] = useState({ name: '', project: '', pipe_id: '', start_asset: '', end_asset: '', inspection_date: '', operator: '', notes: '' })
  const [drawer, setDrawer] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [parametersConfirmed,setParametersConfirmed]=useState(false)
  const zh=language==='zh'

  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])
  if (!open) return null

  const selectFile = (next: File | null) => {
    if (url) URL.revokeObjectURL(url)
    setFile(next)
    setParametersConfirmed(false)
    setUrl(next ? URL.createObjectURL(next) : '')
    setMetadata((current) => ({ ...current, name: current.name || next?.name.replace(/\.[^.]+$/, '') || '' }))
  }
  const submit = async () => {
    if (!file || !metadata.name.trim()) { setError(zh?'请选择视频并填写任务名称。':'Choose a video and enter a job name.'); return }
    if (!parametersConfirmed) { setError(zh?'开始前请确认分析参数。':'Confirm the analysis parameters before starting.'); return }
    setBusy(true); setError('')
    try { await onSubmit(file, metadata, parameters); onClose() } catch (reason) { setError(reason instanceof Error ? reason.message : 'Upload failed') } finally { setBusy(false) }
  }

  return <div className="modal-layer" role="dialog" aria-modal="true" aria-labelledby="upload-title">
    <div className="upload-dialog">
      <header><div><h2 id="upload-title">{zh?'新建 CCTV 分析':'New CCTV analysis'}</h2><p>{zh?'配置视频、分类阈值和时间域多帧确认参数。':'Configure the video, classifier thresholds and time-domain confirmation profiles.'}</p></div><button className="icon-button" onClick={onClose} aria-label={zh?'关闭上传':'Close upload'}><X /></button></header>
      <div className="upload-body">
        <section className="upload-media">
          {!url ? <label className="drop-zone"><input type="file" accept="video/*" onChange={(e) => selectFile(e.target.files?.[0] ?? null)} /><FileVideo2 size={34} /><strong>{zh?'选择 CCTV 视频':'Select CCTV video'}</strong><span>MP4, MOV, MKV, AVI or WebM</span></label> : <>
            <div className="video-roi"><video src={url} controls muted preload="metadata" /></div>
            <div className="file-line"><FileVideo2 size={16}/><span>{file?.name}</span><button onClick={() => selectFile(null)}>{zh?'替换':'Replace'}</button></div>
          </>}
        </section>
        <section className="metadata-form">
          <label className="field"><span>{zh?'任务名称 *':'Job name *'}</span><input value={metadata.name} onChange={(e)=>setMetadata({...metadata,name:e.target.value})}/></label>
          <div className="field-grid"><label className="field"><span>{zh?'项目':'Project'}</span><input value={metadata.project} onChange={(e)=>setMetadata({...metadata,project:e.target.value})}/></label><label className="field"><span>{zh?'管段 ID':'Pipe ID'}</span><input value={metadata.pipe_id} onChange={(e)=>setMetadata({...metadata,pipe_id:e.target.value})}/></label></div>
          <div className="field-grid"><label className="field"><span>{zh?'起始设施':'Start asset'}</span><input value={metadata.start_asset} onChange={(e)=>setMetadata({...metadata,start_asset:e.target.value})}/></label><label className="field"><span>{zh?'终止设施':'End asset'}</span><input value={metadata.end_asset} onChange={(e)=>setMetadata({...metadata,end_asset:e.target.value})}/></label></div>
          <div className="field-grid"><label className="field"><span>{zh?'检测日期':'Inspection date'}</span><input type="date" value={metadata.inspection_date} onChange={(e)=>setMetadata({...metadata,inspection_date:e.target.value})}/></label><label className="field"><span>{zh?'操作员':'Operator'}</span><input value={metadata.operator} onChange={(e)=>setMetadata({...metadata,operator:e.target.value})}/></label></div>
          <label className="field"><span>{zh?'备注':'Notes'}</span><textarea rows={3} value={metadata.notes} onChange={(e)=>setMetadata({...metadata,notes:e.target.value})}/></label>
          <button className="parameter-summary" onClick={() => setDrawer(true)}><Settings2 size={18}/><span><strong>{zh?'处理参数':'Processing parameters'}</strong><small>{parameters.sampling_fps} FPS · {zh?'阈值':'threshold'} {parameters.global_threshold.toFixed(2)} · {zh?'仅事件帧读取距离':'event-only VLM distance'}</small></span><span>{zh?'检查':'Review'}</span></button>
          <label className="parameter-confirm"><input type="checkbox" checked={parametersConfirmed} onChange={event=>setParametersConfirmed(event.target.checked)}/><span><strong>{zh?'我已检查并确认本次分析参数':'I reviewed and confirm the analysis parameters'}</strong><small>{zh?'上传后参数将锁定并写入不可变任务快照。':'After upload, these values are locked in the immutable job snapshot and used by the algorithms.'}</small></span></label>
          {error && <div className="form-error">{error}</div>}
        </section>
      </div>
      <footer><button className="button secondary" onClick={onClose}>{zh?'取消':'Cancel'}</button><button className="button primary" onClick={submit} disabled={busy||!parametersConfirmed}><Upload size={17}/>{busy ? (zh?'上传中…':'Uploading…') : (zh?'开始分析':'Start analysis')}</button></footer>
    </div>
    <ParameterDrawer open={drawer} labels={config.labels} value={parameters} onChange={(value)=>{setParameters(value);setParametersConfirmed(false)}} onClose={()=>setDrawer(false)} language={language}/>
  </div>
}
