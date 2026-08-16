import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Clock3,
  Download,
  ExternalLink,
  FileBarChart,
  Film,
  LoaderCircle,
  RefreshCw,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Navigate, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { api } from "./lib/api";
import type { AppConfig, HealthContract, Job, JobActivity, Parameters, SystemSettings } from "./lib/types";
import { AnalysisWorkspace } from "./components/AnalysisWorkspace";
import { AppShell } from "./components/AppShell";
import { UploadDialog } from "./components/UploadDialog";
import { SettingsPage } from "./components/SettingsPage";
import { OperatorManual } from "./components/OperatorManual";
import { DeleteJobDialog } from "./components/DeleteJobDialog";
import { ReportDownloadDialog } from "./components/ReportDownloadDialog";

function EmptyAnalysis({
  onUpload,
  language,
}: {
  onUpload: () => void;
  language: "en" | "zh";
}) {
  return (
    <div className="empty-page">
      <div className="empty-visual">
        <div className="pipe-ring">
          <Film size={38} />
        </div>
        <span className="scan-line" />
      </div>
      <h1>
        {language === "zh" ? "CCTV 管道缺陷分析" : "CCTV Defect Analysis"}
      </h1>
      <p>
        {language === "zh"
          ? "上传检测视频，识别可见缺陷，通过时间域重复证据确认事件，仅在确认事件帧读取距离，并生成可审核的工程报告。"
          : "Upload an inspection video to classify visible defects, confirm repeated evidence in time, read distance only on confirmed event frames, and prepare a reviewable report."}
      </p>
      <button className="button primary large" onClick={onUpload}>
        <Upload size={18} />
        {language === "zh" ? "上传视频" : "Upload Video"}
      </button>
      <div className="empty-steps">
        <span>
          <b>1</b>
          {language === "zh" ? "配置视频" : "Configure video"}
        </span>
        <i />
        <span>
          <b>2</b>
          {language === "zh" ? "分析帧" : "Analyze frames"}
        </span>
        <i />
        <span>
          <b>3</b>
          {language === "zh" ? "审核事件" : "Review events"}
        </span>
        <i />
        <span>
          <b>4</b>
          {language === "zh" ? "导出报告" : "Export report"}
        </span>
      </div>
    </div>
  );
}

export function Processing({ job, onCancel, language }: { job: Job; onCancel: () => Promise<void>; language:'en'|'zh' }) {
  const zh=language==='zh'; const detail=job.progress_detail; const [confirming,setConfirming]=useState(false); const [busy,setBusy]=useState(false); const [clock,setClock]=useState(0)
  const [activities,setActivities]=useState<JobActivity[]>([]); const [activityTotal,setActivityTotal]=useState(0); const [beforeId,setBeforeId]=useState<number|null>(null); const [followLatest,setFollowLatest]=useState(true); const activityRef=useRef<HTMLDivElement>(null)
  useEffect(()=>{const timer=window.setInterval(()=>setClock(Date.now()),1000);return()=>window.clearInterval(timer)},[])
  useEffect(()=>{let cancelled=false;api.jobActivity(job.id,200).then(page=>{if(cancelled)return;setActivities(current=>{const merged=new Map<number,JobActivity>();[...page.items,...current].forEach(item=>merged.set(item.id,item));return [...merged.values()].sort((a,b)=>b.id-a.id)});setActivityTotal(page.total);setBeforeId(page.next_before_id);if(followLatest)requestAnimationFrame(()=>activityRef.current?.scrollTo({top:0,behavior:'smooth'}))}).catch(()=>undefined);return()=>{cancelled=true}},[job.id,job.progress_detail?.updated_at,job.state,followLatest])
  const loadOlder=async()=>{if(!beforeId)return;const page=await api.jobActivity(job.id,200,beforeId);setActivities(current=>{const merged=new Map(current.map(item=>[item.id,item]));page.items.forEach(item=>merged.set(item.id,item));return [...merged.values()].sort((a,b)=>b.id-a.id)});setActivityTotal(page.total);setBeforeId(page.next_before_id)}
  const serverElapsed=job.total_elapsed_s??detail?.total_elapsed_s??0
  const elapsedSeconds=serverElapsed+(clock&&detail?.updated_at?Math.max(0,(clock-new Date(detail.updated_at).getTime())/1000):0)
  const formatElapsed=(seconds:number)=>{const value=Math.max(0,Math.floor(seconds));return [Math.floor(value/3600),Math.floor(value%3600/60),value%60].map(part=>String(part).padStart(2,'0')).join(':')}
  const stageLabels:Record<string,string>={preprocessing:'预处理',classifying:'分类',merging:'时间域合并',generating:'距离定位',review_required:'等待审核'}
  const stageLabelsEn:Record<string,string>={preprocessing:'Preprocessing',classifying:'Classification',merging:'Temporal Merging',generating:'Distance Positioning',review_required:'Waiting for Review'}
  const metric=(label:string,value:string|number|undefined|null)=>value===undefined||value===null?null:<div><span>{label}</span><strong>{value}</strong></div>
  return (
    <div className="processing-page">
      <div className="processing-head">
        <LoaderCircle className="spin" size={28} />
        <div>
          <p>{zh?'分析处理中':'Analysis in progress'}</p>
          <h1>{job.name}</h1>
          <span>{job.source_filename}</span>
        </div>
      </div>
      <div className="progress-track">
        <i style={{ width: `${job.progress * 100}%` }} />
      </div>
      <div className="progress-meta">
        <span>{job.stage_message}</span>
        <strong>{Math.round(job.progress * 100)}%</strong>
      </div>
      <div className="stage-rail">
        {[
          "preprocessing",
          "classifying",
          "merging",
          "generating",
          "review_required",
        ].map((stage, index) => {
          const stages = [
            "uploaded",
            "preprocessing",
            "classifying",
            "merging",
            "generating",
            "review_required",
          ];
          const current = stages.indexOf(job.state);
          return (
            <div
              key={stage}
              className={
                current > index + 1
                  ? "done"
                  : current === index + 1
                    ? "active"
                    : ""
              }
            >
              <span>
                {current > index + 1 ? (
                  <CheckCircle2 size={16} />
                ) : (
                  <b>{index + 1}</b>
                )}
              </span>
              {zh?(stageLabels[stage]??stage):(stageLabelsEn[stage]??stage)}
            </div>
          );
        })}
      </div>
      <div className="progress-metrics" aria-label={zh?'实时处理指标':'Live processing metrics'}>
        {metric(zh?'子任务':'Subtask',detail?.subtask||detail?.stage)}
        {metric(zh?'完成量':'Completed',detail?.total?`${detail.completed??0} / ${detail.total}`:undefined)}
        {metric(zh?'吞吐量':'Throughput',detail?.throughput!=null?`${detail.throughput.toFixed(2)}/s`:undefined)}
        {metric(zh?'当前阶段用时':'Stage elapsed',formatElapsed(detail?.stage_elapsed_s??0))}
        {metric('ETA',detail?.eta_s!=null?`${Math.ceil(detail.eta_s)} s`:undefined)}
        {metric(zh?'实际批量':'Actual batch',detail?.actual_batch)}
        {metric(zh?'OOM 回退':'OOM backoff',detail?.oom_backoff_count)}
        {metric(zh?'OCR 尝试':'OCR attempts',detail?.ocr_attempts)}
        {metric(zh?'VLM 调用':'VLM calls',detail?.vlm_requests)}
        {metric(zh?'检查点':'Checkpoint',detail?.last_checkpoint)}
      </div>
      <section className="recent-activity">
        <header><div><h2>{zh?'处理活动':'Processing activity'}</h2><span>{zh?`${activityTotal} 条记录`:`${activityTotal} records`}</span></div>{!followLatest?<button className="text-button" onClick={()=>{setFollowLatest(true);activityRef.current?.scrollTo({top:0,behavior:'smooth'})}}>{zh?'跳到最新':'Jump to latest'}</button>:null}</header>
        <div ref={activityRef} className="recent-activity-list" onScroll={event=>setFollowLatest(event.currentTarget.scrollTop<12)}>
          {activities.map(item=><article key={item.id}><time>[{new Date(item.created_at).toLocaleTimeString()}]</time><span className="activity-message">{item.message}</span><em className={`activity-status ${item.status}`}>{item.status}</em></article>)}
          {!activities.length?<p className="empty-activity">{zh?'正在等待后端活动记录…':'Waiting for backend activity…'}</p>:null}
          {beforeId?<button className="button secondary activity-more" onClick={loadOlder}>{zh?"加载更早记录":"Load older records"}</button>:null}
        </div>
      </section>
      <div className="processing-elapsed" aria-label={zh?"总处理用时":"Total processing time"}><Clock3/><span>{zh?"总处理用时":"Total processing time"}</span><strong>{formatElapsed(elapsedSeconds)}</strong></div>
      <button className="button secondary danger-outline" onClick={()=>setConfirming(true)} disabled={busy||job.delete_after_cancel}>
        {zh?"取消分析":"Cancel analysis"}
      </button>
      {confirming?<div className="modal-layer" onMouseDown={(event)=>{if(event.target===event.currentTarget)setConfirming(false)}}><section className="confirm-dialog panel" role="alertdialog" aria-modal="true"><header><AlertCircle/><div><h2>{zh?'取消并永久删除项目？':'Cancel and permanently delete project?'}</h2><p>{zh?'处理将在最近的安全边界停止。':'Processing stops at the nearest safe boundary.'}</p></div></header><div className="confirm-body"><p>{zh?'以下数据将被永久删除且无法恢复：':'The following data will be permanently deleted and cannot be recovered:'}</p><ul><li>{job.source_filename}</li><li>{zh?'已提取帧和检查点':'Extracted frames and checkpoints'}</li><li>{zh?'任务修订和数据库记录':'Job revisions and database records'}</li><li>{zh?'所有已生成的导出文件':'Any generated export files'}</li></ul></div><footer><button className="button secondary" onClick={()=>setConfirming(false)}>{zh?'返回':'Go back'}</button><button className="button danger" disabled={busy} onClick={async()=>{setBusy(true);try{await onCancel()}finally{setBusy(false);setConfirming(false)}}}><Trash2/>{busy?(zh?'正在停止…':'Stopping…'):(zh?'取消并删除':'Cancel & Delete')}</button></footer></section></div>:null}
    </div>
  );
}

function FailedAnalysis({job,language,onRetry}:{job:Job;language:'en'|'zh';onRetry:()=>Promise<void>}) {
  const zh = language === 'zh'
  const report = job.failure_report
  const [busy, setBusy] = useState(false)
  const [details, setDetails] = useState(false)
  const [copied, setCopied] = useState(false)
  const retry = async () => {
    setBusy(true)
    try { await onRetry() } finally { setBusy(false) }
  }
  const diagnostic = JSON.stringify({
    job_id: job.id,
    source: job.source_filename,
    updated_at: job.updated_at,
    error: job.error,
    failure_report: report,
    parameters: {
      config_revision: job.parameters.config_revision,
      sampling_fps: job.parameters.sampling_fps,
      batch_size: job.parameters.batch_size,
    },
  }, null, 2)
  return <div className="failure-page"><section className="failure-card panel">
    <div className="failure-icon"><AlertCircle /></div>
    <p className="eyebrow">{zh ? '分析恢复中心' : 'Analysis Recovery Center'}</p>
    <h1>{zh ? '分析未能完成' : 'Analysis did not complete'}</h1>
    <p className="failure-summary">{report?.message || job.error || job.stage_message}</p>
    <div className="failure-facts">
      <div><span>{zh ? '阶段' : 'Stage'}</span><strong>{report?.stage || 'unknown'}</strong></div>
      <div><span>{zh ? '服务' : 'Service'}</span><strong>{report?.service || 'pipeline'}</strong></div>
      <div><span>{zh ? '错误代码' : 'Code'}</span><strong>{report?.code || 'ANALYSIS_FAILED'}</strong></div>
      <div><span>{zh ? '检查点' : 'Checkpoint'}</span><strong>{report?.checkpoint_available ? (zh ? '可用' : 'Available') : (zh ? '未记录' : 'Not recorded')}</strong></div>
    </div>
    {report?.suggestions?.length ? <div className="recovery-actions"><strong>{zh ? '建议操作' : 'Recommended actions'}</strong><ol>{report.suggestions.map(item => <li key={item}>{item}</li>)}</ol></div> : null}
    <div className="failure-buttons">
      <button className="button primary" onClick={retry} disabled={busy || report?.recoverable === false}><RefreshCw className={busy ? 'spin' : ''} />{busy ? (zh ? '正在排队…' : 'Queueing…') : (zh ? '恢复并重新分析' : 'Resume & Retry Analysis')}</button>
      <button className="button secondary" onClick={() => setDetails(value => !value)}>{details ? (zh ? '隐藏技术报告' : 'Hide Technical Report') : (zh ? '查看详细失败报告' : 'View Detailed Failure Report')}</button>
    </div>
    {details ? <div className="technical-report"><div><strong>{zh ? '开发者诊断信息' : 'Developer diagnostic bundle'}</strong><button className="text-button" onClick={async () => { await navigator.clipboard.writeText(diagnostic); setCopied(true) }}>{copied ? (zh ? '已复制' : 'Copied') : (zh ? '复制' : 'Copy')}</button></div><pre>{diagnostic}</pre></div> : null}
  </section></div>
}

function DeveloperInfo({language,onClose}:{language:'en'|'zh';onClose:()=>void}) {
  const zh = language === 'zh'
  return <div className="modal-layer"><section className="developer-dialog panel" role="dialog" aria-modal="true" aria-labelledby="developer-title">
    <header><div><p>PipeDefect-VL v1.0.8</p><h2 id="developer-title">{zh ? '开发者信息' : 'Developer Information'}</h2></div><button className="icon-button" onClick={onClose} aria-label={zh ? '关闭' : 'Close'}><X /></button></header>
    <div className="developer-body"><dl>
      <div><dt>{zh ? '开发者' : 'Developer'}</dt><dd>QH</dd></div>
      <div><dt>{zh ? '开发时间' : 'Development period'}</dt><dd>August 2026</dd></div>
      <div><dt>{zh ? '版本' : 'Version'}</dt><dd>1.0.8</dd></div>
    </dl><p>{zh ? '© 2026 QH。保留所有权利。本软件用于可审计的 CCTV 管道缺陷分析，输出结果仍须由合格工程人员审核。' : '© 2026 QH. All rights reserved. This software supports auditable CCTV pipe-defect analysis; outputs remain subject to qualified engineering review.'}</p><a className="button secondary" href="https://qhcv.github.io/chenasuny/" target="_blank" rel="noreferrer">QH Website <ExternalLink size={15} /></a></div>
  </section></div>
}

function JobsPage({jobs,onSelect,onUpload,onRefresh,onDelete,language}:{jobs:Job[];onSelect:(id:string)=>void;onUpload:()=>void;onRefresh:()=>void;onDelete:(id:string)=>Promise<void>;language:'en'|'zh'}) {
  type Group = 'processing'|'review'|'failed'|'completed'
  const zh = language === 'zh'
  const [group,setGroup] = useState<Group>('processing')
  const [pendingDelete,setPendingDelete] = useState<Job|null>(null)
  const groups = useMemo(() => ({
    processing: jobs.filter(job => ['uploaded','preprocessing','classifying','merging','generating'].includes(job.state)),
    review: jobs.filter(job => job.state === 'review_required'),
    failed: jobs.filter(job => ['failed','cancelled'].includes(job.state)),
    completed: jobs.filter(job => ['approved','exported'].includes(job.state)),
  }), [jobs])
  const labels:Record<Group,string> = zh
    ? {processing:'正在处理',review:'需要审核',failed:'处理失败',completed:'已完成'}
    : {processing:'Processing',review:'Needs review',failed:'Failed',completed:'Completed'}
  return <div className="listing-page">
    <header className="page-title"><div><p>{zh?'本地工作区':'Local Workspace'}</p><h1>{zh?'分析任务':'Analysis Jobs'}</h1><span>{zh?'持久保存处理历史、审核状态与工程记录。':'Durable processing history, review state, and engineering records.'}</span></div><div><button className="button secondary" onClick={onRefresh}><RefreshCw size={16}/>{zh?'刷新':'Refresh'}</button><button className="button primary" onClick={onUpload}><Upload size={16}/>{zh?'上传视频':'Upload Video'}</button></div></header>
    <nav className="job-group-tabs" aria-label={zh?'任务分组':'Job groups'}>{(Object.keys(labels) as Group[]).map(key=><button key={key} className={group===key?'active':''} onClick={()=>setGroup(key)}><span>{labels[key]}</span><b>{groups[key].length}</b></button>)}</nav>
    <section className="jobs-list panel">{groups[group].length===0?<div className="list-empty">{zh?'此分组暂无任务。':'No jobs in this group.'}</div>:groups[group].map(job=><div key={job.id} className="job-row"><button className="job-open" onClick={()=>onSelect(job.id)}><span className={`job-state-icon ${job.state}`}>{job.state==='failed'?<AlertCircle/>:job.state==='review_required'?<Clock3/>:<Film/>}</span><span className="job-main"><strong>{job.name}</strong><small>{job.source_filename}</small></span><span className="job-project">{job.metadata.project||(zh?'无项目':'No project')}</span><span className={`state-label ${job.state}`}>{job.state.replace('_',' ')}</span><span className="job-date">{new Date(job.created_at).toLocaleString()}</span><ArrowRight size={17}/></button><button className="job-delete" title={zh?'删除任务':'Delete job'} aria-label={`Delete ${job.name}`} disabled={!['review_required','approved','exported','failed','cancelled'].includes(job.state)} onClick={()=>setPendingDelete(job)}><Trash2 size={16}/></button></div>)}</section>
    {pendingDelete?<DeleteJobDialog job={pendingDelete} language={language} onClose={()=>setPendingDelete(null)} onDelete={onDelete}/>:null}
  </div>
}

function ReportsPage({jobs,onOpen,onDelete,onRefresh,language}:{jobs:Job[];onOpen:(id:string)=>void;onDelete:(id:string)=>Promise<void>;onRefresh:()=>Promise<void>;language:'en'|'zh'}) {
  const zh=language==='zh'
  const [downloadJob,setDownloadJob]=useState<Job|null>(null)
  const [deleteJob,setDeleteJob]=useState<Job|null>(null)
  const reports=jobs.filter(job=>['approved','exported'].includes(job.state))
  return <div className="listing-page">
    <header className="page-title report-page-title"><div><p>{zh?'已批准分析':'Approved Analyses'}</p><h1>{zh?'报告':'Reports'}</h1><span>{zh?'查看完整分析结果并下载 PDF、工作簿、规范 JSON 与工程日志。':'Review complete results and download PDF, workbooks, canonical JSON, and engineering logs.'}</span></div><button className="button secondary" onClick={()=>void onRefresh()}><RefreshCw size={16}/>{zh?'刷新':'Refresh'}</button></header>
    <section className="jobs-list panel">{reports.length===0?<div className="list-empty">{zh?'暂无已批准报告。':'No approved reports yet.'}</div>:reports.map(job=><div className="job-row report-row" key={job.id}><button className="job-open" onClick={()=>onOpen(job.id)}><span className="job-state-icon exported"><FileBarChart/></span><span className="job-main"><strong>{job.name}</strong><small>{job.source_filename}</small></span><span className="job-project">{job.analysis?.statistics?.effective_event_count??job.analysis?.events?.length??0} {zh?'个有效事件':'effective events'}</span><span className={`state-label ${job.state}`}>{job.state}</span><span className="job-date">{new Date(job.updated_at).toLocaleString()}</span><ArrowRight size={17}/></button><button className="job-download" title={zh?'下载报告':'Download reports'} aria-label={`Download ${job.name}`} onClick={()=>setDownloadJob(job)}><Download size={16}/></button><button className="job-delete" title={zh?'删除报告':'Delete report'} aria-label={`Delete ${job.name}`} onClick={()=>setDeleteJob(job)}><Trash2 size={16}/></button></div>)}</section>
    {downloadJob?<ReportDownloadDialog job={downloadJob} language={language} onClose={()=>setDownloadJob(null)} onRegenerate={async()=>{await api.createExports(downloadJob.id);await onRefresh()}}/>:null}
    {deleteJob?<DeleteJobDialog job={deleteJob} language={language} onClose={()=>setDeleteJob(null)} onDelete={onDelete}/>:null}
  </div>
}

function ReportDetailRoute({jobs,config,language,onRefresh}:{jobs:Job[];config:AppConfig;language:'en'|'zh';onRefresh:()=>Promise<void>}) {
  const {reportId}=useParams()
  const navigate=useNavigate()
  const job=jobs.find(item=>item.id===reportId&&['approved','exported'].includes(item.state))
  if(!job)return <div className="empty-page"><FileBarChart size={42}/><h1>{language==='zh'?'未找到报告':'Report not found'}</h1><p>{language==='zh'?'报告可能尚未批准或已被删除。':'The report may not be approved yet or has been deleted.'}</p><button className="button primary" onClick={()=>navigate('/reports')}>{language==='zh'?'返回报告':'Back to Reports'}</button></div>
  return <AnalysisWorkspace job={job} config={config} language={language} onRefresh={onRefresh} reportMode onBack={()=>navigate('/reports')}/>
}

export function ManualDialog({language,onClose}:{language:'en'|'zh';onClose:()=>void}) {
  return <OperatorManual initialLanguage={language} onClose={onClose}/>
}

function normalizeSystemSettings(value: SystemSettings, config: AppConfig): SystemSettings {
  const defaults = config.default_parameters;
  const supplied = value.analysis_parameters;
  return {
    ...value,
    appearance: { ...value.appearance, font_scale: value.appearance.font_scale ?? 1.0 },
    analysis_parameters: {
      sampling_fps: supplied?.sampling_fps ?? defaults.sampling_fps,
      batch_size: supplied?.batch_size ?? defaults.batch_size,
      global_threshold: supplied?.global_threshold ?? defaults.global_threshold,
      enabled_classes: supplied?.enabled_classes ?? defaults.enabled_classes,
      class_thresholds: supplied?.class_thresholds ?? defaults.class_thresholds,
      thresholds_calibrated: supplied?.thresholds_calibrated ?? defaults.thresholds_calibrated,
      exit_delta: supplied?.exit_delta ?? defaults.exit_delta,
      high_confidence_gate: supplied?.high_confidence_gate ?? defaults.high_confidence_gate,
      temporal_profiles: supplied?.temporal_profiles ?? defaults.temporal_profiles,
      class_temporal_profiles: supplied?.class_temporal_profiles ?? defaults.class_temporal_profiles,
      temporal_mode: supplied?.temporal_mode ?? defaults.temporal_mode,
      unified_temporal_profile: supplied?.unified_temporal_profile ?? defaults.unified_temporal_profile,
      representative_frames: supplied?.representative_frames ?? defaults.representative_frames,
      representative_min_separation_s: supplied?.representative_min_separation_s ?? defaults.representative_min_separation_s,
      distance_vlm: {
        ...defaults.distance_vlm,
        ...supplied?.distance_vlm,
        attempts_per_frame: supplied?.distance_vlm?.attempts_per_frame ?? defaults.distance_vlm.attempts_per_frame ?? 3,
        additional_candidate_frames: supplied?.distance_vlm?.additional_candidate_frames ?? defaults.distance_vlm.additional_candidate_frames ?? 2,
        retry_unknown: supplied?.distance_vlm?.retry_unknown ?? defaults.distance_vlm.retry_unknown ?? true,
      },
    },
    self_test_prompts: value.self_test_prompts ?? {classifier:'Verify exactly 17 finite probabilities.',report:'Return exactly one JSON object: {"status":"ok"}.',distance:'Read the visible distance. Return only XX.XX m or UNKNOWN.'},
    locks: value.locks ?? { analysis_parameters: false, active_analysis_jobs: 0 },
  };
}

export default function App() {
  const navigate = useNavigate();
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [upload, setUpload] = useState(false);
  const [manual, setManual] = useState(false);
  const [developer, setDeveloper] = useState(false);
  const [systemSettings, setSystemSettings] = useState<SystemSettings | null>(
    null,
  );
  const [healthContract, setHealthContract] = useState<HealthContract | null>(null);
  const [fatal, setFatal] = useState("");
  const refreshJobs = useCallback(async () => {
    try {
      const next = await api.jobs();
      setJobs(next);
      if (selectedId) {
        const selected = next.find((item) => item.id === selectedId);
        if (!selected) setSelectedId(null);
      }
    } catch (reason) {
      setFatal(reason instanceof Error ? reason.message : "API unavailable");
    }
  }, [selectedId]);
  useEffect(() => {
    Promise.all([api.config(), api.jobs(), api.systemSettings(), api.health()])
      .then(([cfg, next, preferences, health]) => {
        api.setContract(health);
        setConfig(cfg);
        setJobs(next);
        setSystemSettings(normalizeSystemSettings(preferences, cfg));
        setHealthContract(health);
      })
      .catch((reason) =>
        setFatal(reason instanceof Error ? reason.message : "API unavailable"),
      );
  }, []);
  useEffect(() => {
    if (!systemSettings) return;
    const root = document.documentElement;
    root.dataset.theme = systemSettings.appearance.theme;
    root.dataset.accent = systemSettings.appearance.accent;
    root.dataset.reduceMotion = String(systemSettings.appearance.reduce_motion);
    root.style.setProperty('--content-font-scale', String(systemSettings.appearance.font_scale ?? 1));
    document.documentElement.lang =
      systemSettings.appearance.language === "zh" ? "zh-CN" : "en";
  }, [systemSettings]);
  const selected = useMemo(
    () => jobs.find((job) => job.id === selectedId) ?? null,
    [jobs, selectedId],
  );
  const uploadDefaults = useMemo<Parameters | null>(() => {
    if (!config || !systemSettings) return null;
    return {
      ...structuredClone(config.default_parameters),
      ...structuredClone(systemSettings.analysis_parameters),
      config_revision: systemSettings.config_revision,
      performance: structuredClone(systemSettings.performance),
      prompts: structuredClone(systemSettings.prompts),
      prompt_protocols: structuredClone(systemSettings.prompt_protocols),
      prompt_hashes: structuredClone(config.default_parameters.prompt_hashes),
      reporting: structuredClone(systemSettings.reporting),
      review_experience: structuredClone(systemSettings.review_experience),
    };
  }, [config, systemSettings]);
  useEffect(() => {
    if (
      !selected ||
      ![
        "uploaded",
        "preprocessing",
        "classifying",
        "merging",
        "generating",
      ].includes(selected.state)
    )
      return;
    let staleTimer = window.setTimeout(refreshJobs, 12_000);
    const source = new EventSource(api.progressUrl(selected.id));
    source.addEventListener('progress',(event)=>{
      window.clearTimeout(staleTimer);
      const update=JSON.parse((event as MessageEvent).data) as {state:string;progress:number;message:string;error:string|null;progress_detail:Job['progress_detail'];updated_at:string}
      setJobs(current=>current.map(item=>item.id===selected.id?{...item,state:update.state,progress:update.progress,stage_message:update.message,error:update.error,progress_detail:update.progress_detail,updated_at:update.updated_at}:item))
      if(['review_required','approved','exported','failed','cancelled'].includes(update.state)){source.close();void refreshJobs()}
      else staleTimer=window.setTimeout(refreshJobs,12_000)
    })
    source.addEventListener('heartbeat',()=>{window.clearTimeout(staleTimer);staleTimer=window.setTimeout(refreshJobs,12_000)})
    source.onerror=()=>{source.close();window.clearTimeout(staleTimer);staleTimer=window.setTimeout(refreshJobs,1_000)}
    return () => {source.close();window.clearTimeout(staleTimer)};
  }, [selected, refreshJobs]);
  const chooseJob = (id: string) => {
    setSelectedId(id);
    navigate("/");
  };
  const createJob = async (
    file: File,
    metadata: Record<string, string>,
    parameters: Parameters,
  ) => {
    const job = await api.createJob(file, metadata, parameters);
    setJobs((current) => [job, ...current]);
    setSelectedId(job.id);
    navigate("/");
  };
  const openAnalysisHome = () => {
    const actionable = jobs.find(job => ["uploaded","preprocessing","classifying","merging","generating"].includes(job.state));
    setSelectedId(actionable?.id ?? null);
    navigate("/");
  };
  if (fatal)
    return (
      <div className="fatal">
        <AlertCircle size={34} />
        <h1>PipeDefect-VL API unavailable</h1>
        <p>{fatal}</p>
        <button className="button secondary" onClick={() => location.reload()}>
          Retry connection
        </button>
      </div>
    );
  if (!config || !systemSettings || !uploadDefaults)
    return (
      <div className="boot">
        <LoaderCircle className="spin" />
        <span>Loading PipeDefect-VL</span>
      </div>
    );
  const language = systemSettings.appearance.language;
  return (
    <AppShell
      onUpload={() => setUpload(true)}
      onManual={() => setManual(true)}
      onDeveloper={() => setDeveloper(true)}
      onAnalysisHome={openAnalysisHome}
      branding={systemSettings.branding}
      language={language}
    >
      {(!healthContract?.api_contract_version || healthContract.api_contract_version < 7) ? <div className="backend-contract-warning" role="alert"><AlertCircle/>{language==='zh'?'需要重启后端。请重启 APP 后端以启用 v1.0.8 审核、统计和活动记录功能。':'Backend restart required. Restart the APP backend to enable v1.0.8 review, statistics, and activity features.'}</div> : null}
      <Routes>
        <Route
          path="/"
          element={
            !selected ? (
              <EmptyAnalysis
                onUpload={() => setUpload(true)}
                language={language}
              />
            ) : [
                "uploaded",
                "preprocessing",
                "classifying",
                "merging",
                "generating",
              ].includes(selected.state) ? (
              <Processing
                job={selected}
                language={language}
                onCancel={async () => {
                  await api.cancelAndDelete(selected.id);
                  setSelectedId(null);
                  await refreshJobs();
                  navigate('/');
                }}
              />
            ) : selected.analysis ? (
              <AnalysisWorkspace
                job={selected}
                config={config}
                language={language}
                onRefresh={refreshJobs}
              />
            ) : selected.state === "failed" ? (
              <FailedAnalysis job={selected} language={language} onRetry={async()=>{await api.reanalyze(selected.id);await refreshJobs()}}/>
            ) : <div className="fatal"><AlertCircle/><h1>{language==='zh'?'暂无分析数据':'No analysis data'}</h1><p>{selected.error||selected.stage_message}</p></div>}
         />
        <Route
          path="/jobs"
          element={
            <JobsPage
              jobs={jobs}
              onSelect={chooseJob}
              onUpload={() => setUpload(true)}
              onRefresh={refreshJobs}
              language={language}
              onDelete={async (id) => {
                await api.deleteJob(id);
                if (selectedId === id) setSelectedId(null);
                await refreshJobs();
              }}
            />
          }
        />
        <Route
          path="/reports"
          element={
            <ReportsPage jobs={jobs} onOpen={(id)=>navigate(`/reports/${id}`)} onDelete={async(id)=>{await api.deleteJob(id);if(selectedId===id)setSelectedId(null);await refreshJobs()}} onRefresh={refreshJobs} language={language} />
          }
        />
        <Route path="/reports/:reportId" element={<ReportDetailRoute jobs={jobs} config={config} language={language} onRefresh={refreshJobs}/>}/>
        <Route
          path="/settings"
          element={
             <SettingsPage
                key={`${systemSettings.config_revision}-${systemSettings.analysis_parameters.sampling_fps}-${systemSettings.appearance.language}`}
                settings={systemSettings}
              onSaved={(value) => setSystemSettings(normalizeSystemSettings(value, config))}
              labels={config.labels}
            />
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      {upload ? <UploadDialog
        open={upload}
        config={config}
        defaultParameters={uploadDefaults}
        onClose={() => setUpload(false)}
        onSubmit={createJob}
        language={language}
      /> : null}
      {manual && <OperatorManual initialLanguage={language} onClose={() => setManual(false)} />}
      {developer && <DeveloperInfo language={language} onClose={()=>setDeveloper(false)}/>}
    </AppShell>
  );
}
