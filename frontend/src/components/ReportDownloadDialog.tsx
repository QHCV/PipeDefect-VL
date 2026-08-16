import { Download, FileJson, FileSpreadsheet, FileText, FolderOpen, LoaderCircle, RefreshCw, X } from 'lucide-react'
import { useState } from 'react'
import { api } from '../lib/api'
import type { Job } from '../lib/types'

type ExportKind = 'pdf' | 'xlsx' | 'json' | 'processing-log'
type SavingKind = ExportKind | 'all'
type SaveFilePicker = (options: { suggestedName: string; types: Array<{ description: string; accept: Record<string, string[]> }> }) => Promise<{ createWritable: () => Promise<{ write: (data: Blob) => Promise<void>; close: () => Promise<void> }> }>

const formats: Array<{ kind: ExportKind; icon: typeof FileText; mime: string; description: string; extension: string; label: string }> = [
  { kind: 'pdf', icon: FileText, mime: 'application/pdf', description: 'PDF report', extension: 'pdf', label: 'PDF' },
  { kind: 'xlsx', icon: FileSpreadsheet, mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', description: 'Report workbook', extension: 'xlsx', label: 'XLSX' },
  { kind: 'json', icon: FileJson, mime: 'application/json', description: 'Canonical JSON', extension: 'json', label: 'JSON' },
  { kind: 'processing-log', icon: FileSpreadsheet, mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', description: 'Engineering processing log', extension: 'xlsx', label: 'LOG XLSX' },
]

async function saveUrl(url: string, suggestedName: string, mime: string, extension: string) {
  const picker = (window as typeof window & { showSaveFilePicker?: SaveFilePicker }).showSaveFilePicker
  if (picker) {
    const handle = await picker.call(window, { suggestedName, types: [{ description: extension.toUpperCase(), accept: { [mime]: [`.${extension}`] } }] })
    const response = await fetch(url)
    if (!response.ok) throw new Error(`Download failed (${response.status})`)
    const writable = await handle.createWritable()
    await writable.write(await response.blob())
    await writable.close()
    return
  }
  const response = await fetch(url)
  if (!response.ok) throw new Error(`Download failed (${response.status})`)
  const objectUrl = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = suggestedName
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
}

async function saveExport(job: Job, kind: ExportKind) {
  const format = formats.find(item => item.kind === kind)!
  const stem = job.name.replace(/[<>:"/\\|?*]+/g, '_') || 'cctv-defect-report'
  const suggestedName = `${stem}${kind === 'processing-log' ? '-processing-log' : ''}.${format.extension}`
  const url = kind === 'processing-log' ? api.processingLogUrl(job.id) : api.exportUrl(job.id, kind)
  await saveUrl(url, suggestedName, format.mime, format.extension)
}

export function ReportDownloadDialog({ job, language, onClose, onRegenerate }: { job: Job; language: 'en'|'zh'; onClose: () => void; onRegenerate: () => Promise<void> }) {
  const zh = language === 'zh'
  const [saving, setSaving] = useState<SavingKind | null>(null)
  const [downloadStarted, setDownloadStarted] = useState(false)
  const [regenerating, setRegenerating] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const save = async (kind: ExportKind) => {
    setSaving(kind); setMessage(''); setError('')
    try {
      await saveExport(job, kind)
      setDownloadStarted(true)
      setMessage(zh ? `${kind.toUpperCase()} 已保存到本地。` : `${kind.toUpperCase()} was saved locally.`)
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === 'AbortError') setMessage(zh ? '已取消保存。' : 'Save cancelled.')
      else setError(reason instanceof Error ? reason.message : 'Download failed')
    } finally { setSaving(null) }
  }

  const saveAll = async () => {
    setSaving('all'); setMessage(''); setError('')
    try {
      const name = `${job.name.replace(/[<>:"/\\|?*]+/g, '_') || 'cctv-defect-report'}-bundle.zip`
      await saveUrl(api.exportBundleUrl(job.id), name, 'application/zip', 'zip')
      setDownloadStarted(true)
      setMessage(zh ? '完整报告 ZIP 已保存到本地。' : 'The complete report ZIP was saved locally.')
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === 'AbortError') setMessage(zh ? '已取消保存。' : 'Save cancelled.')
      else setError(reason instanceof Error ? reason.message : 'Download failed')
    } finally { setSaving(null) }
  }

  const regenerate = async () => {
    setRegenerating(true); setMessage(''); setError('')
    try { await onRegenerate(); setMessage(zh ? '报告文件已重新生成，请选择格式保存。' : 'Report files regenerated. Choose a format to save.') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Export failed') }
    finally { setRegenerating(false) }
  }

  const reveal = async () => {
    setError('')
    try { await api.revealExports(job.id); setMessage(zh ? '已在 Windows 资源管理器中打开 APP 报告目录。' : 'The APP report directory was opened in Windows Explorer.') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Unable to open report directory') }
  }

  return <div className="modal-layer"><section className="report-download-dialog panel" role="dialog" aria-modal="true" aria-labelledby="download-title">
    <header><div><p>{zh ? '本地报告包' : 'Local report bundle'}</p><h2 id="download-title">{zh ? '保存报告到本地' : 'Save reports locally'}</h2><span>{job.name} · {job.analysis?.events.length ?? 0} {zh ? '个事件' : 'events'}</span></div><button className="icon-button" onClick={onClose} aria-label={zh ? '关闭' : 'Close'}><X/></button></header>
    <div className="download-body"><p>{zh ? '选择一种格式后，系统将打开浏览器的本地保存窗口。三个文件可分别保存到不同目录。' : 'Choose a format to open the browser save dialog. Each file can be saved to a different folder.'}</p><div className="download-formats">
      {formats.map(({kind, icon: Icon, description, label}) => <button key={kind} onClick={() => save(kind)} disabled={saving !== null || regenerating}><Icon/><span><strong>{label}</strong><small>{description}</small></span>{saving === kind ? <LoaderCircle className="spin"/> : <Download/>}</button>)}
      <button className="download-all button primary" onClick={saveAll} disabled={saving !== null || regenerating}>{saving === 'all' ? <LoaderCircle className="spin"/> : <Download/>}{zh ? '下载全部 ZIP' : 'Download All ZIP'}</button>
    </div>{message ? <div className="success-strip">{message}</div> : null}{error ? <div className="form-error">{error}</div> : null}</div>
    <footer>{downloadStarted ? <button className="button secondary" onClick={reveal} disabled={!api.supports('export_reveal')} title={!api.supports('export_reveal') ? (zh ? '需要重启后端' : 'Backend restart required') : undefined}><FolderOpen/>{zh ? '打开 APP 报告目录' : 'Open APP Report Folder'}</button> : null}<button className="button secondary" onClick={regenerate} disabled={regenerating || saving !== null}>{regenerating ? <LoaderCircle className="spin"/> : <RefreshCw/>}{zh ? '重新生成文件' : 'Regenerate files'}</button><button className="button primary" onClick={onClose}>{zh ? '完成' : 'Done'}</button></footer>
  </section></div>
}
