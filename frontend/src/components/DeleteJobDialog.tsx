import { AlertCircle, LoaderCircle, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import type { Job } from '../lib/types'

export function DeleteJobDialog({job,language,onClose,onDelete}:{job:Job;language:'en'|'zh';onClose:()=>void;onDelete:(id:string)=>Promise<void>}) {
  const zh=language==='zh'; const [busy,setBusy]=useState(false); const [error,setError]=useState('')
  const remove=async()=>{setBusy(true);setError('');try{await onDelete(job.id);onClose()}catch(reason){setError(reason instanceof Error?reason.message:'Unable to delete job')}finally{setBusy(false)}}
  return <div className="modal-layer" role="dialog" aria-modal="true" aria-labelledby="delete-job-title"><section className="confirm-dialog panel"><header><div><AlertCircle/><div><h2 id="delete-job-title">{zh?'删除任务及报告？':'Delete job and reports?'}</h2><p>{zh?'此操作无法撤销。以下本地数据将被永久删除：':'This cannot be undone. The following local data will be permanently removed:'}</p></div></div><button className="icon-button" onClick={onClose} aria-label={zh?'关闭':'Close'}><X/></button></header><div className="delete-impact"><strong>{job.name}</strong><span>{job.source_filename}</span><ul><li>{zh?'任务记录与所有分析修订':'Job record and all analysis revisions'}</li><li>{zh?'源视频、抽取帧与中间检查点':'Source video, extracted frames, and checkpoints'}</li><li>{zh?'PDF、Excel 和 JSON 报告文件':'PDF, Excel, and JSON report files'}</li></ul></div>{error?<div className="form-error">{error}</div>:null}<footer><button className="button secondary" onClick={onClose} disabled={busy}>{zh?'返回':'Go Back'}</button><button className="button danger" onClick={remove} disabled={busy}>{busy?<LoaderCircle className="spin"/>:<Trash2/>}{busy?(zh?'正在删除…':'Deleting…'):(zh?'永久删除':'Delete permanently')}</button></footer></section></div>
}
