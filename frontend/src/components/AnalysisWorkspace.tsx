import {
  ArrowLeft,
  AlertTriangle,
  Check,
  Download,
  FileCheck2,
  Play,
  RefreshCw,
  Settings2,
  SkipForward,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../lib/api";
import type { AppConfig, Event, Frame, Job } from "../lib/types";
import { ParameterDrawer } from "./ParameterDrawer";
import { PipeMap } from "./PipeMap";
import { ProbabilityRail } from "./ProbabilityRail";
import { ReportDownloadDialog } from "./ReportDownloadDialog";
import { CategoryStatistics } from "./CategoryStatistics";

type Props = {
  job: Job;
  config: AppConfig;
  language?: "en" | "zh";
  onRefresh: () => Promise<void>;
  reportMode?: boolean;
  onBack?: () => void;
};
const time = (seconds: number) =>
  `${Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0")}:${(seconds % 60).toFixed(1).padStart(4, "0")}`;
const distance = (value: number | null, zh = false) =>
  value === null ? (zh ? "未知" : "Unknown") : `${value.toFixed(2)} m`;

export function AnalysisWorkspace({
  job,
  config,
  language = "en",
  onRefresh,
  reportMode = false,
  onBack,
}: Props) {
  const zh = language === "zh";
  const videoRef = useRef<HTMLVideoElement>(null);
  const reviewVideoRef = useRef<HTMLVideoElement>(null);
  const [selectedId, setSelectedId] = useState<string | null>(
    job.analysis?.events[0]?.id ?? null,
  );
  const [currentTime, setCurrentTime] = useState(0);
  const [drawer, setDrawer] = useState(false);
  const [editing, setEditing] = useState<Event | null>(null);
  const [error, setError] = useState("");
  const [approvalOpen, setApprovalOpen] = useState(false);
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [aiTrustOpen,setAiTrustOpen]=useState(false);
  const [aiRiskAccepted,setAiRiskAccepted]=useState(false);
  const [notice, setNotice] = useState("");
  const [downloadsOpen,setDownloadsOpen]=useState(false);
  const [noticesOpen,setNoticesOpen]=useState(false);
  const [distanceBusy,setDistanceBusy]=useState<string|null>(null);
  const [lightbox,setLightbox]=useState<{event:Event;index:number;zoom:number}|null>(null);
  const [sort, setSort] = useState<
    "priority" | "time" | "distance" | "probability"
  >("priority");
  const [endDistanceOpen, setEndDistanceOpen] = useState(false);
  const [endDistanceValue, setEndDistanceValue] = useState("");
  const [categoryFilter,setCategoryFilter]=useState<string|null>(null);
  const [normalConfirmation,setNormalConfirmation]=useState(false);
  const frames = useMemo(
    () => job.analysis?.frames ?? [],
    [job.analysis?.frames],
  );
  const events = useMemo(
    () => job.analysis?.events ?? [],
    [job.analysis?.events],
  );
  const activeEvents=useMemo(()=>events.filter(event=>(event.disposition??'defect')==='defect'),[events]);
  const excludedEvents=useMemo(()=>events.filter(event=>event.disposition==='normal'),[events]);
  const selected =
    activeEvents.find((event) => event.id === selectedId) ?? activeEvents[0] ?? null;
  const currentFrame = useMemo(
    () =>
      frames.reduce<Frame | null>(
        (best, frame) =>
          !best ||
          Math.abs(frame.time_s - currentTime) <
            Math.abs(best.time_s - currentTime)
            ? frame
            : best,
        null,
      ),
    [frames, currentTime],
  );
  const sortedEvents = useMemo(
    () =>
      activeEvents.filter(event=>!categoryFilter||event.label_code===categoryFilter).sort((a, b) => {
        if (a.reviewed !== b.reviewed)
          return Number(a.reviewed) - Number(b.reviewed);
        if (sort === "time") return a.start_time_s - b.start_time_s;
        if (sort === "distance")
          return (
            (a.start_distance_m ?? Infinity) - (b.start_distance_m ?? Infinity)
          );
        if (sort === "probability")
          return b.peak_probability - a.peak_probability;
        return (
          (b.review_priority_score ?? 0) - (a.review_priority_score ?? 0) ||
          a.start_time_s - b.start_time_s
        );
      }),
    [activeEvents, categoryFilter, sort],
  );
  const pending = sortedEvents.filter((event) => !event.reviewed);
  const selectEvent = (event: Event) => {
    setSelectedId(event.id);
    const video = videoRef.current;
    if (!video) return;
    const seek = () => {
      const evidenceTime = event.peak_time_s ?? event.start_time_s;
      const duration = Number.isFinite(video.duration) ? video.duration : evidenceTime;
      const target = Math.max(0, Math.min(evidenceTime, duration));
      video.currentTime = target;
      setCurrentTime(target);
      video.play().catch(() => undefined);
      video.scrollIntoView({ behavior: "smooth", block: "center" });
    };
    if (video.readyState >= HTMLMediaElement.HAVE_METADATA) seek();
    else video.addEventListener("loadedmetadata", seek, { once: true });
  };
  const openEditor = (event: Event) => {
    setEditing({ ...event });
    setSelectedId(event.id);
  };
  useEffect(() => {
    if (!editing || !reviewVideoRef.current) return;
    const padding=job.parameters.review_experience?.clip_padding_s??2;
    reviewVideoRef.current.currentTime = Math.max(0, editing.start_time_s - padding);
    reviewVideoRef.current.playbackRate=job.parameters.review_experience?.default_playback_rate??1;
    reviewVideoRef.current.play().catch(() => undefined);
  }, [editing,job.parameters.review_experience]);
  const loopReview = (element: HTMLVideoElement) => {
    if (!editing) return;
    const padding=job.parameters.review_experience?.clip_padding_s??2;
    const from = Math.max(0, editing.start_time_s - padding);
    const to = Math.min(
      job.analysis?.video.duration_s ?? Infinity,
      editing.end_time_s + padding,
    );
    if (element.currentTime >= to || element.currentTime < from) {
      element.currentTime = from;
      element.play().catch(() => undefined);
    }
  };
  const persistEvent = async () => {
    if (!editing) return;
    setError("");
    try {
      await api.patchEvent(job.id, editing.id, {
        label_code: editing.label_code,
        start_time_s: editing.start_time_s,
        end_time_s: editing.end_time_s,
        start_distance_m: editing.start_distance_m,
        end_distance_m: editing.end_distance_m,
        notes: editing.notes,
        reviewed: editing.reviewed,
        representative_frame_ids: editing.representative_frame_ids,
        disposition: editing.disposition??'defect',
        disposition_reason: editing.disposition_reason??'',
      });
      setEditing(null);
      await onRefresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Update failed");
    }
  };
  const saveEvent=async()=>{if(!editing)return;const original=events.find(event=>event.id===editing.id);if((editing.disposition??'defect')==='normal'&&(original?.disposition??'defect')!=='normal'){setNormalConfirmation(true);return}await persistEvent()}
  const approve = async () => {
    setApprovalBusy(true);
    setError("");
    try {
      const result = await api.approve(job.id);
      setApprovalOpen(false);
      setNotice(
        result.export.status === "ready"
          ? zh
            ? "分析已批准，三种报告已生成。"
            : "Analysis approved and all report formats generated."
          : zh
            ? `分析已批准，但导出失败：${result.export.error ?? ""}`
            : `Approved; export failed: ${result.export.error ?? ""}`,
      );
      await onRefresh();
    } catch (reason) {
      if (reason instanceof ApiError && reason.code === "UNREVIEWED_EVENTS") {
        setApprovalOpen(true);
      } else
        setError(reason instanceof Error ? reason.message : "Approval failed");
    } finally {
      setApprovalBusy(false);
    }
  };
  const acceptAiReview=async()=>{setApprovalBusy(true);setError("");try{const result=await api.acceptAiReview(job.id,job.metadata.operator||"");setAiTrustOpen(false);setApprovalOpen(false);setNotice(result.export.status==="ready"?(zh?"已记录您完全信任 AI 的决定，并生成三种报告。":"AI results were accepted with an audit record and all reports were generated."):(zh?`分析已批准，但导出失败：${result.export.error??""}`:`Approved; export failed: ${result.export.error??""}`));await onRefresh()}catch(reason){setError(reason instanceof Error?reason.message:"AI acceptance failed")}finally{setApprovalBusy(false)}};
  const exportReports = async () => {
    setError("");
    try {
      await api.createExports(job.id);
      setNotice(zh ? "报告已生成。" : "Reports generated.");
      await onRefresh();
      setDownloadsOpen(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Export failed");
    }
  };
  const saveEndDistance = async () => {
    const value = Number(endDistanceValue);
    if (!Number.isFinite(value) || value <= 0) {
      setError(
        zh ? "请输入有效的正数距离。" : "Enter a valid positive distance.",
      );
      return;
    }
    await api.patchEndDistance(job.id, value);
    setEndDistanceOpen(false);
    await onRefresh();
  };
  const retryDistance=async(event:Event)=>{setDistanceBusy(event.id);setError('');try{const result=await api.retryDistance(job.id,event.id);const vlm=result.vlm_image_requests+result.vlm_text_requests;setNotice(zh?`距离重试完成：OCR ${result.ocr_attempts} 次，VLM ${vlm} 次；结果 ${result.consensus.status}。`:`Distance retry completed: ${result.ocr_attempts} OCR attempts, ${vlm} VLM requests; result ${result.consensus.status}.`);await onRefresh()}catch(reason){setError(reason instanceof Error?reason.message:'Distance retry failed')}finally{setDistanceBusy(null)}};
  const retryAllDistances=async()=>{setDistanceBusy('all');setError('');try{const result=await api.retryUnknownDistances(job.id);setNotice(zh?`已重试 ${result.retried} 个未确认距离。`:`Retried ${result.retried} unconfirmed distance(s).`);await onRefresh()}catch(reason){setError(reason instanceof Error?reason.message:'Distance retry failed')}finally{setDistanceBusy(null)}};
  useEffect(()=>{const handler=(event:KeyboardEvent)=>{if(event.key==='Escape')setLightbox(null)};window.addEventListener('keydown',handler);return()=>window.removeEventListener('keydown',handler)},[]);
  const priorityLabel = (event: Event) =>
    event.reviewed
      ? zh
        ? "已审核"
        : "Reviewed"
      : event.review_priority === "high"
        ? zh
          ? "高优先级"
          : "High"
        : event.review_priority === "medium"
          ? zh
            ? "中优先级"
            : "Medium"
          : zh
            ? "常规"
            : "Standard";

  return (
    <div className="workspace">
      <header className="workspace-header">
        <div>
          <p>
            {reportMode
              ? zh
                ? "已批准工程报告"
                : "Approved Engineering Report"
              : zh
                ? "CCTV 管道缺陷分析"
                : "CCTV Defect Analysis"}
          </p>
          <h1>{job.name}</h1>
          <span>
            {job.source_filename} · {job.analysis?.video.duration_s.toFixed(1)}{" "}
            {zh ? "秒" : "seconds"}
          </span>
        </div>
        <div className="workspace-actions">
          {reportMode && onBack ? <button className="button secondary" onClick={onBack}><ArrowLeft size={17}/>{zh ? "返回报告列表" : "Back to Reports"}</button> : null}
          <span className={`state-label ${job.state}`}>
            {zh && job.state === "review_required"
              ? "需要审核"
              : job.state.replaceAll("_", " ")}
          </span>
          <button
            className="button secondary"
            onClick={() => setDrawer(true)}
            title={
              zh
                ? "查看本次分析的不可变参数快照"
                : "View the immutable parameter snapshot"
            }
          >
            <Settings2 size={17} />
            {zh ? "参数" : "Parameters"}
          </button>
          {job.state === "review_required" && (
            <button
              className="button primary"
              onClick={() => setApprovalOpen(true)}
            >
              <FileCheck2 size={17} />
              {zh ? "批准分析" : "Approve Analysis"}
            </button>
          )}
          {["approved", "exported"].includes(job.state) && (
            <button className="button primary" onClick={exportReports}>
              <Download size={17} />
              {zh ? "重新生成并保存报告" : "Regenerate & Save Reports"}
            </button>
          )}
        </div>
      </header>
      {!reportMode && (job.parameters.config_revision ?? 0) <
      (config.default_parameters.config_revision ?? 0) ? (
        <div className="configuration-banner">
          <span>
            {zh
              ? "存在新配置。重新分析会创建可审计的新版本，并清空当前审核状态。"
              : "New configuration available. Re-analysis creates an auditable revision and clears current reviews."}
          </span>
          <button
            className="text-button"
            onClick={async () => {
              if (
                confirm(
                  zh
                    ? "使用最新配置重新分析？"
                    : "Re-analyze with the latest configuration?",
                )
              ) {
                await api.reanalyze(job.id);
                await onRefresh();
              }
            }}
          >
            {zh ? "版本化重新分析" : "Versioned re-analysis"}
          </button>
        </div>
      ) : null}
      {job.analysis?.warnings.length?<div className="analysis-notices"><button className="notice-summary" onClick={()=>setNoticesOpen(value=>!value)} aria-expanded={noticesOpen}><AlertTriangle size={16}/>{zh?'分析提示':'Analysis Notices'} ({job.analysis!.warnings.length})</button>{noticesOpen?<div className="notice-popover">{job.analysis!.warnings.map(warning=><div key={warning}><AlertTriangle size={15}/><span>{warning}</span></div>)}</div>:null}</div>:null}
      {error && <div className="form-error page-error">{error}</div>}
      {notice && (
        <div className="success-strip">
          <Check />
          {notice}
        </div>
      )}
      <div className="analysis-grid">
        <section className="video-panel panel">
          <div className="video-frame">
            <video
              ref={videoRef}
              src={api.videoUrl(job.id)}
              controls
              onTimeUpdate={(event) =>
                setCurrentTime(event.currentTarget.currentTime)
              }
            />
            <div className="video-readout">
              <span>{time(currentTime)}</span>
              <strong>{distance(currentFrame?.distance_m ?? null, zh)}</strong>
            </div>
          </div>
          <div className="video-footer">
            <div>
              <Play size={15} />
              <span>
                {zh ? "帧" : "Frame"} {currentFrame?.index ?? 0}
              </span>
            </div>
            <button
              onClick={() => {
                if (videoRef.current)
                  videoRef.current.currentTime = selected?.start_time_s ?? 0;
              }}
              disabled={!selected}
            >
              <SkipForward size={15} />
              {zh ? "选中事件" : "Selected event"}
            </button>
          </div>
        </section>
        <ProbabilityRail
          frame={currentFrame}
          labels={config.labels}
          threshold={job.parameters.global_threshold}
        />
        <PipeMap
          events={categoryFilter?activeEvents.filter(event=>event.label_code===categoryFilter):activeEvents}
          frames={frames}
          layout={categoryFilter?undefined:job.analysis?.pipe_map}
          selectedId={selected?.id ?? null}
          endDistance={job.analysis?.video.end_distance_m ?? null}
          language={language}
          onSelect={selectEvent}
          onEditEndDistance={reportMode ? undefined : () => {
            setEndDistanceValue("");
            setEndDistanceOpen(true);
          }}
        />
      </div>
      <section className="event-panel panel">
        <div className="panel-heading">
          <div>
            <h2>{zh ? "缺陷事件" : "Defect events"}</h2>
            <p>
              {activeEvents.length}{" "}
              {reportMode
                ? zh
                  ? "个已批准归档事件"
                  : "approved archived events"
                : zh
                  ? "个经时间域确认的事件 · 需操作员审核"
                  : "time-confirmed events · operator review required"}
            </p>
          </div>
          <div className="event-toolbar">
            {!reportMode&&activeEvents.some(event=>event.distance_status==='unknown'||event.distance_status==='conflict')?<button className="button secondary compact-button" disabled={distanceBusy!==null||!api.supports('distance_retry')} title={!api.supports('distance_retry')?(zh?'需要重启后端':'Backend restart required'):undefined} onClick={retryAllDistances}><RefreshCw className={distanceBusy==='all'?'spin':''}/>{zh?'重试全部未知距离':'Retry All Unknown'}</button>:null}
            <span>
              {events.filter((event) => event.reviewed).length}/{events.length}{" "}
              {zh ? "已审核" : "reviewed"}
            </span>
            <label>
              {zh ? "排序" : "Sort"}
              <select
                value={sort}
                onChange={(event) => setSort(event.target.value as typeof sort)}
              >
                <option value="priority">
                  {zh ? "审核优先级" : "Review priority"}
                </option>
                <option value="time">{zh ? "时间" : "Time"}</option>
                <option value="distance">{zh ? "距离" : "Distance"}</option>
                <option value="probability">
                  {zh ? "概率" : "Probability"}
                </option>
              </select>
            </label>
          </div>
        </div>
        <div className="event-table-wrap">
          <table className="event-table">
            <thead>
              <tr>
                <th>{zh ? "证据" : "Evidence"}</th>
                <th>{zh ? "缺陷" : "Defect"}</th>
                <th>{zh ? "时间" : "Time"}</th>
                <th>{zh ? "距离" : "Distance"}</th>
                <th>{zh ? "峰值" : "Peak"}</th>
                <th
                  title={
                    zh
                      ? "优先级表示证据需要人工核查的程度，不是缺陷严重度。"
                      : "Evidence review urgency, not defect severity."
                  }
                >
                  {zh ? "审核优先级" : "Review priority"}
                </th>
                <th />
              </tr>
            </thead>
            <tbody>
              {sortedEvents.map((event) => {
                const frameId = event.representative_frame_ids[0];
                return (
                  <tr
                    key={event.id}
                    className={selected?.id === event.id ? "selected" : ""}
                    onClick={() => selectEvent(event)}
                  >
                    <td>
                      {frameId ? (
                        <button className="thumbnail-button" onClick={click=>{click.stopPropagation();setLightbox({event,index:0,zoom:1})}} aria-label={zh?'放大查看原始帧':'Open original frame'}><img src={api.frameUrl(job.id, frameId)} alt={`${event.label_code} evidence`}/></button>
                      ) : (
                        <span className="no-thumb">—</span>
                      )}
                    </td>
                    <td>
                      <strong>{event.label_code}</strong>
                      <span>{event.label_name}</span>
                    </td>
                    <td>
                      {time(event.start_time_s)}—{time(event.end_time_s)}
                    </td>
                    <td><span>{distance(event.location_distance_m??event.start_distance_m, zh)}</span>{event.distance_resolution_level==='provisional_vlm_best'?<small className="distance-provisional" title={zh?'融合 VLM 最佳值，需优先人工核查':'Fusion VLM best value; priority engineering review required'}>{zh?'VLM 暂定':'VLM provisional'}</small>:null}{!reportMode&&(event.distance_status==='unknown'||event.distance_status==='conflict')?<button className="retry-distance-button" disabled={distanceBusy!==null||!api.supports('distance_retry')} title={!api.supports('distance_retry')?(zh?'需要重启后端':'Backend restart required'):undefined} onClick={click=>{click.stopPropagation();void retryDistance(event)}}><RefreshCw className={distanceBusy===event.id?'spin':''}/>{zh?'重试':'Retry'}</button>:null}</td>
                    <td>{(event.peak_probability * 100).toFixed(1)}%</td>
                    <td>
                      <span
                        className={`review-priority ${event.reviewed ? "reviewed" : (event.review_priority ?? "standard")}`}
                        title={(event.review_reasons ?? [zh ? "旧版事件：请人工复核证据。" : "Legacy event: verify the evidence manually."]).join("\n")}
                      >
                        {event.reviewed && <Check size={14} />}{" "}
                        {priorityLabel(event)}
                      </span>
                    </td>
                    <td>
                      {!reportMode ? (
                      <button
                        className="text-button"
                        onClick={(click) => {
                          click.stopPropagation();
                          openEditor(event);
                        }}
                      >
                        {zh ? "审核" : "Review"}
                      </button>
                      ) : <span className="report-locked">{zh ? "已归档" : "Archived"}</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
      {excludedEvents.length?<section className="excluded-events panel"><header><div><h2>{zh?'已排除的 AI 候选':'Excluded AI candidates'}</h2><p>{zh?'这些候选保留完整模型证据和人工处置审计，但不进入正式缺陷结果。':'These candidates retain model evidence and operator audit, but are excluded from formal defect results.'}</p></div><strong>{excludedEvents.length}</strong></header><div>{excludedEvents.map(event=><article key={event.id}><div><b>{event.model_label_code??event.label_code}</b><span>{time(event.start_time_s)} · {(event.peak_probability*100).toFixed(1)}%</span><small>{event.disposition_reason|| (zh?'未填写原因':'No reason recorded')}</small></div>{!reportMode?<button className="button secondary compact-button" onClick={()=>openEditor(event)}>{zh?'恢复/复核':'Restore / Review'}</button>:null}</article>)}</div></section>:null}
      {job.analysis?.statistics?<CategoryStatistics statistics={job.analysis.statistics} enabledClasses={job.parameters.enabled_classes} selectedCode={categoryFilter} language={language} onSelect={setCategoryFilter}/>:null}
      <ParameterDrawer
        open={drawer}
        labels={config.labels}
        value={job.parameters}
        onChange={() => undefined}
        onClose={() => setDrawer(false)}
        readOnly
        language={language}
      />
      {downloadsOpen ? <ReportDownloadDialog job={job} language={language} onClose={()=>setDownloadsOpen(false)} onRegenerate={async()=>{await api.createExports(job.id);await onRefresh()}}/> : null}
      {lightbox?<div className="modal-layer frame-lightbox" onMouseDown={event=>{if(event.target===event.currentTarget)setLightbox(null)}}><section role="dialog" aria-modal="true" aria-label={zh?'原始采样帧':'Original sampled frame'}><header><div><strong>{lightbox.event.label_code} · {lightbox.event.label_name}</strong><span>{lightbox.index+1}/{lightbox.event.representative_frame_ids.length}</span></div><button className="icon-button" onClick={()=>setLightbox(null)}><X/></button></header><div className="lightbox-stage"><img style={{transform:`scale(${lightbox.zoom})`}} src={api.frameUrl(job.id,lightbox.event.representative_frame_ids[lightbox.index])} alt={`${lightbox.event.label_code} original evidence`}/></div><footer><button className="button secondary" disabled={lightbox.index===0} onClick={()=>setLightbox({...lightbox,index:lightbox.index-1,zoom:1})}>{zh?'上一帧':'Previous'}</button><button className="button secondary" onClick={()=>setLightbox({...lightbox,zoom:Math.max(1,lightbox.zoom-.25)})}>−</button><output>{Math.round(lightbox.zoom*100)}%</output><button className="button secondary" onClick={()=>setLightbox({...lightbox,zoom:Math.min(4,lightbox.zoom+.25)})}>+</button><button className="button secondary" disabled={lightbox.index>=lightbox.event.representative_frame_ids.length-1} onClick={()=>setLightbox({...lightbox,index:lightbox.index+1,zoom:1})}>{zh?'下一帧':'Next'}</button></footer></section></div>:null}
      {editing && (
        <div className="modal-layer">
          <section
            className="event-editor review-editor"
            role="dialog"
            aria-modal="true"
          >
            <header>
              <div>
                <h2>
                  {zh ? "审核" : "Review"} {editing.label_code}
                </h2>
                <p>
                  {zh
                    ? `循环播放事件前后各 ${job.parameters.review_experience?.clip_padding_s??2} 秒的原始视频。`
                    : `Original video loops with ${job.parameters.review_experience?.clip_padding_s??2} s padding on each side.`}
                </p>
              </div>
              <button className="icon-button" onClick={() => setEditing(null)}>
                <X />
              </button>
            </header>
            <div className="review-video">
              <video
                ref={reviewVideoRef}
                src={api.videoUrl(job.id)}
                controls
                autoPlay
                muted
                onTimeUpdate={(event) => loopReview(event.currentTarget)}
              />
              <div className="playback-speeds">
                {[0.5, 1, 2].map((rate) => (
                  <button
                    key={rate}
                    onClick={() => {
                      if (reviewVideoRef.current)
                        reviewVideoRef.current.playbackRate = rate;
                    }}
                  >
                    {rate}×
                  </button>
                ))}
              </div>
            </div>
            <div className="editor-body">
              <fieldset className="disposition-choice">
                <legend>{zh?'审核结论':'Review disposition'}</legend>
                <button type="button" className={(editing.disposition??'defect')==='defect'?'selected':''} onClick={()=>setEditing({...editing,disposition:'defect',disposition_reason:''})}><Check/>{zh?'确认缺陷':'Confirmed defect'}</button>
                <button type="button" className={editing.disposition==='normal'?'selected normal':''} onClick={()=>setEditing({...editing,disposition:'normal',reviewed:true})}><X/>{zh?'正常 — 排除 AI 误报':'Normal — exclude AI false positive'}</button>
              </fieldset>
              {(editing.disposition??'defect')==='defect'?<label className="field">
                <span>{zh ? "缺陷类别" : "Defect class"}</span>
                <select
                  value={editing.label_code}
                  onChange={(e) => {
                    const label = config.labels.find(
                      (item) => item.code === e.target.value,
                    )!;
                    setEditing({
                      ...editing,
                      label_code: label.code,
                      label_name: label.name,
                      category: label.category,
                    });
                  }}
                >
                  {config.labels.map((label) => (
                    <option value={label.code} key={label.code}>
                      {label.code} — {label.name}
                    </option>
                  ))}
                </select>
              </label>:<label className="field"><span>{zh?'排除原因（必填）':'Exclusion reason (required)'}</span><textarea rows={3} maxLength={1000} value={editing.disposition_reason??''} onChange={event=>setEditing({...editing,disposition_reason:event.target.value})} placeholder={zh?'记录直接可复核的人工判断依据。':'Record the directly reviewable basis for the operator decision.'}/><small>{zh?'原模型标签和全部证据会被保留。':'The original model label and all evidence will be retained.'}</small></label>}
              <div className="field-grid">
                <label className="field">
                  <span>{zh ? "开始时间（秒）" : "Start time (s)"}</span>
                  <input
                    type="number"
                    step=".1"
                    value={editing.start_time_s}
                    onChange={(e) =>
                      setEditing({
                        ...editing,
                        start_time_s: Number(e.target.value),
                      })
                    }
                  />
                </label>
                <label className="field">
                  <span>{zh ? "结束时间（秒）" : "End time (s)"}</span>
                  <input
                    type="number"
                    step=".1"
                    value={editing.end_time_s}
                    onChange={(e) =>
                      setEditing({
                        ...editing,
                        end_time_s: Number(e.target.value),
                      })
                    }
                  />
                </label>
              </div>
              <div className="field-grid">
                <label className="field">
                  <span>{zh ? "开始距离（米）" : "Start distance (m)"}</span>
                  <input
                    type="number"
                    step=".01"
                    value={editing.start_distance_m ?? ""}
                    onChange={(e) =>
                      setEditing({
                        ...editing,
                        start_distance_m:
                          e.target.value === "" ? null : Number(e.target.value),
                      })
                    }
                  />
                </label>
                <label className="field">
                  <span>{zh ? "结束距离（米）" : "End distance (m)"}</span>
                  <input
                    type="number"
                    step=".01"
                    value={editing.end_distance_m ?? ""}
                    onChange={(e) =>
                      setEditing({
                        ...editing,
                        end_distance_m:
                          e.target.value === "" ? null : Number(e.target.value),
                      })
                    }
                  />
                </label>
              </div>
              <label className="field">
                <span>{zh ? "操作员备注" : "Operator notes"}</span>
                <textarea
                  rows={3}
                  value={editing.notes}
                  onChange={(e) =>
                    setEditing({ ...editing, notes: e.target.value })
                  }
                />
              </label>
              {(editing.disposition??'defect')==='defect'?<label className="review-check">
                <input
                  type="checkbox"
                  checked={editing.reviewed}
                  onChange={(e) =>
                    setEditing({ ...editing, reviewed: e.target.checked })
                  }
                />
                <span>
                  <strong>
                    {zh ? "标记为已审核" : "Mark event as reviewed"}
                  </strong>
                  <small>
                    {zh
                      ? "我已核对类别、边界、位置和证据。"
                      : "I verified the label, boundaries, position and evidence."}
                  </small>
                </span>
              </label>:null}
            </div>
            <footer>
              <button
                className="button secondary"
                onClick={() => setEditing(null)}
              >
                {zh ? "取消" : "Cancel"}
              </button>
              <button className="button primary" onClick={saveEvent}>
                {zh ? "保存审核" : "Save review"}
              </button>
            </footer>
          </section>
        </div>
      )}
      {normalConfirmation&&editing?<div className="modal-layer nested-confirm"><section className="confirm-dialog panel" role="alertdialog" aria-modal="true"><header><div><AlertTriangle/><div><h2>{zh?'确认排除 AI 候选？':'Exclude this AI candidate?'}</h2><p>{zh?'该候选不会进入正式缺陷数量、管道图或报告正文。':'It will not appear in formal defect totals, the pipe map, or the main report.'}</p></div></div></header><div className="confirm-body"><p><strong>{editing.model_label_code??editing.label_code}</strong> · {(editing.peak_probability*100).toFixed(1)}%</p><p>{zh?'原标签、概率、时间、距离、代表帧和人工处置会继续保留在规范 JSON 与审计附录中。':'The original label, probability, time, distance, frames, and operator disposition remain in canonical JSON and the audit appendix.'}</p></div><footer><button className="button secondary" onClick={()=>setNormalConfirmation(false)}>{zh?'返回复核':'Go back'}</button><button className="button danger" disabled={!editing.disposition_reason?.trim()} onClick={async()=>{setNormalConfirmation(false);await persistEvent()}}>{zh?'确认排除':'Confirm exclusion'}</button></footer></section></div>:null}
      {approvalOpen && (
        <div className="modal-layer">
          <section
            className="confirm-dialog panel approval-dialog"
            role="dialog"
            aria-modal="true"
          >
            <header>
              <div>
                <FileCheck2 />
                <div>
                  <h2>
                    {pending.length
                      ? zh
                        ? "审批预检"
                        : "Approval preflight"
                      : zh
                        ? "确认批准并生成报告"
                        : "Approve and generate reports"}
                  </h2>
                  <p>
                    {pending.length
                      ? zh
                        ? `仍有 ${pending.length} 个事件需要审核。`
                        : `${pending.length} events still require review.`
                      : zh
                        ? "批准后事件记录将锁定，并自动生成 JSON、PDF 和 XLSX。"
                        : "Approval locks the event record and automatically creates JSON, PDF, and XLSX."}
                  </p>
                </div>
              </div>
              <button
                className="icon-button"
                onClick={() => setApprovalOpen(false)}
              >
                <X />
              </button>
            </header>
            {pending.length ? (
              <div className="preflight-list">
                {pending.slice(0, 8).map((event) => (
                  <button
                    key={event.id}
                    onClick={() => {
                      setApprovalOpen(false);
                      openEditor(event);
                    }}
                  >
                    <span
                      className={`review-priority ${event.review_priority ?? "standard"}`}
                    >
                      {priorityLabel(event)}
                    </span>
                    <strong>{event.label_code}</strong>
                    <span>{time(event.start_time_s)}</span>
                  </button>
                ))}
              </div>
            ) : null}
            <footer>
              <button
                className="button secondary"
                onClick={() => setApprovalOpen(false)}
              >
                {zh ? "取消" : "Cancel"}
              </button>
              {pending.length ? (
                <><button className="button danger-outline" onClick={()=>{setAiRiskAccepted(false);setAiTrustOpen(true)}}>{zh?"完全信任 AI 并审核全部":"Trust AI & Review All"}</button><button className="button primary" onClick={() => {setApprovalOpen(false);openEditor(pending[0]);}}>{zh ? "审核下一个" : "Review Next"}</button></>
              ) : (
                <button
                  className="button primary"
                  disabled={approvalBusy}
                  onClick={approve}
                >
                  {zh ? "批准并生成报告" : "Approve & Generate"}
                </button>
              )}
            </footer>
          </section>
        </div>
      )}
      {aiTrustOpen&&<div className="modal-layer"><section className="confirm-dialog panel risk-dialog" role="dialog" aria-modal="true"><header><div><AlertTriangle/><div><h2>{zh?'确认完全信任 AI 结果':'Confirm Full AI Acceptance'}</h2><p>{zh?'这会跳过逐项人工核验并立即批准分析。':'This bypasses individual human verification and immediately approves the analysis.'}</p></div></div><button className="icon-button" onClick={()=>setAiTrustOpen(false)}><X/></button></header><div className="risk-body"><ul><li>{zh?'AI 可能出现漏检、误检或类别混淆。':'AI may miss, misclassify, or falsely detect defects.'}</li><li>{zh?'该操作会以您的身份写入永久审核记录。':'This decision is permanently audited under the operator.'}</li><li>{zh?'报告不构成法规评级或免除工程复核责任。':'The report is not a regulatory grade and does not remove engineering responsibility.'}</li></ul><label><input type="checkbox" checked={aiRiskAccepted} onChange={event=>setAiRiskAccepted(event.target.checked)}/><span>{zh?'我理解风险，并授权接受全部 AI 结果。':'I understand the risks and authorize acceptance of all AI results.'}</span></label></div><footer><button className="button secondary" onClick={()=>setAiTrustOpen(false)}>{zh?'返回':'Go Back'}</button><button className="button danger" disabled={!aiRiskAccepted||approvalBusy} onClick={acceptAiReview}>{zh?'接受全部并生成报告':'Accept All & Generate Reports'}</button></footer></section></div>}
      {endDistanceOpen && (
        <div className="modal-layer">
          <section className="confirm-dialog panel">
            <header>
              <div>
                <AlertTriangle />
                <div>
                  <h2>
                    {zh ? "设置权威终点距离" : "Set authoritative end distance"}
                  </h2>
                  <p>
                    {zh
                      ? "人工值会保留旧值、来源和时间审计，不会静默覆盖。"
                      : "The override is audited with its old value, source and timestamp."}
                  </p>
                </div>
              </div>
              <button
                className="icon-button"
                onClick={() => setEndDistanceOpen(false)}
              >
                <X />
              </button>
            </header>
            <label className="field">
              <span>{zh ? "终点距离（米）" : "End distance (m)"}</span>
              <input
                autoFocus
                type="number"
                min=".01"
                step=".1"
                value={endDistanceValue}
                onChange={(event) => setEndDistanceValue(event.target.value)}
              />
            </label>
            <footer>
              <button
                className="button secondary"
                onClick={() => setEndDistanceOpen(false)}
              >
                {zh ? "取消" : "Cancel"}
              </button>
              <button className="button primary" onClick={saveEndDistance}>
                {zh ? "保存权威值" : "Save authoritative value"}
              </button>
            </footer>
          </section>
        </div>
      )}
    </div>
  );
}
