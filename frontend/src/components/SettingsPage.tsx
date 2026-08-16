import {
  Activity,
  ArrowUp,
  AlertCircle,
  Braces,
  CheckCircle2,
  CircleOff,
  Copy,
  Cpu,
  Eye,
  ImagePlus,
  FileText,
  Gauge,
  HelpCircle,
  LoaderCircle,
  LockKeyhole,
  MessageSquareText,
  Network,
  Palette,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  ServerCog,
  ShieldCheck,
  SlidersHorizontal,
  SquareActivity,
  TestTube2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type {
  ApiActivity,
  DeploymentStatus,
  HealthContract,
  Label,
  Parameters,
  ServiceName,
  ServiceSettings,
  SystemSettings,
} from "../lib/types";
import { ParameterDrawer } from './ParameterDrawer';

type TestResult = Awaited<ReturnType<typeof api.testApi>>;

const serviceCopy: Record<
  ServiceName,
  { en: [string, string]; zh: [string, string] }
> = {
  classifier: {
    en: ["Classification API", "LoRA ON · score head 2048 → 17"],
    zh: ["分类接口", "LoRA 开启 · score 分类头 2048 → 17"],
  },
  report: {
    en: ["Report API", "LoRA OFF · original language-model head"],
    zh: ["报告接口", "LoRA 关闭 · 原始语言模型 Head"],
  },
  distance: {
    en: ["Vision API", "LoRA OFF · original multimodal LM head"],
    zh: ["视觉接口", "LoRA 关闭 · 原始多模态 LM Head"],
  },
};

function ActivityMonitor({
  service,
  language,
  onClose,
}: {
  service: ServiceName | null;
  language: "en" | "zh";
  onClose: () => void;
}) {
  const [items, setItems] = useState<ApiActivity[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const next = await api.apiActivity(100);
        if (active) {
          setItems(
            service ? next.filter((item) => item.service === service) : next,
          );
          setError("");
        }
      } catch (reason) {
        if (active)
          setError(
            reason instanceof Error
              ? reason.message
              : "Unable to load activity",
          );
      }
    };
    void load();
    const timer = window.setInterval(load, 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [service]);
  return (
    <div className="modal-layer">
      <section
        className="activity-dialog panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="activity-title"
      >
        <header>
          <div>
            <SquareActivity />
            <div>
              <h2 id="activity-title">
                {language === "zh" ? "实时 API 调用" : "Live API Activity"}
              </h2>
              <p>
                {service
                  ? serviceCopy[service][language][0]
                  : language === "zh"
                    ? "全部模型服务"
                    : "All model services"}{" "}
                · {language === "zh" ? "每秒刷新" : "Refreshes every second"}
              </p>
            </div>
          </div>
          <button className="icon-button" onClick={onClose} aria-label="Close">
            <X />
          </button>
        </header>
        {error ? <div className="form-error">{error}</div> : null}
        <div className="activity-table-wrap">
          <table className="activity-table">
            <thead>
              <tr>
                <th>{language === "zh" ? "时间" : "Time"}</th>
                <th>{language === "zh" ? "服务" : "Service"}</th>
                <th>{language === "zh" ? "操作" : "Operation"}</th>
                <th>{language === "zh" ? "状态" : "Status"}</th>
                <th>{language === "zh" ? "延迟" : "Latency"}</th>
                <th>{language === "zh" ? "消息" : "Message"}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td>{new Date(item.created_at).toLocaleTimeString()}</td>
                  <td>{item.service}</td>
                  <td>{item.operation}</td>
                  <td>
                    <span className={`activity-status ${item.status}`}>
                      {item.status}
                    </span>
                  </td>
                  <td>
                    {item.latency_ms === null ? "—" : `${item.latency_ms} ms`}
                  </td>
                  <td title={item.message}>{item.message || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {items.length === 0 && !error ? (
            <div className="activity-empty">
              {language === "zh" ? "暂无调用记录。" : "No API calls yet."}
            </div>
          ) : null}
        </div>
        <footer>
          <span>
            <span className="live-dot" />
            {language === "zh" ? "实时监控中" : "Monitoring live"}
          </span>
          <button className="button secondary" onClick={onClose}>
            {language === "zh" ? "关闭" : "Close"}
          </button>
        </footer>
      </section>
    </div>
  );
}

function CapabilityCard({
  service,
  value,
  connected,
  language,
  onChange,
  onActivity,
}: {
  service: ServiceName;
  value: ServiceSettings;
  connected: boolean;
  language: "en" | "zh";
  onChange: (value: ServiceSettings) => void;
  onActivity: () => void;
}) {
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);
  const copy = serviceCopy[service][language];
  const endpoint =
    service === "classifier"
      ? "/v1/classify"
      : service === "report"
        ? "/v1/chat/completions"
        : "/v1/vision";
  const test = async () => {
    setRunning(true);
    setResult(null);
    try {
      setResult(await api.testApi(service, value));
    } catch (reason) {
      setResult({
        ok: false,
        service,
        message: reason instanceof Error ? reason.message : "Test failed",
        latency_ms: null,
        model: value.model,
        details: {},
      });
    } finally {
      setRunning(false);
    }
  };
  return (
    <section className="settings-panel panel capability-card">
      <div className="capability-head">
        <div>
          <ServerCog />
          <div>
            <h3>{copy[0]}</h3>
            <p>{copy[1]}</p>
          </div>
        </div>
        <span
          className={
            service === "classifier" ? "mode-pill lora" : "mode-pill base"
          }
        >
          {service === "classifier" ? "LoRA ON" : "LoRA OFF"}
        </span>
      </div>
      <div className="endpoint-code">
        <Braces />
        POST {endpoint}
      </div>
      <label className="field">
        <span>{language === "zh" ? "模型名称" : "Model Name"}</span>
        <input
          value={value.model}
          onChange={(event) =>
            onChange({ ...value, model: event.target.value })
          }
          spellCheck={false}
        />
      </label>
      {result ? (
        <div className={`api-test-result ${result.ok ? "success" : "failure"}`}>
          {result.ok ? <CheckCircle2 /> : <AlertCircle />}
          <div>
            <strong>
              {result.ok
                ? language === "zh"
                  ? "接口可用"
                  : "API contract passed"
                : language === "zh"
                  ? "接口失败"
                  : "API test failed"}
            </strong>
            <p>
              {result.message}
              {result.latency_ms !== null ? ` · ${result.latency_ms} ms` : ""}
            </p>
          </div>
        </div>
      ) : null}
      <div className="model-actions">
        <button
          className="button secondary"
          onClick={test}
          disabled={!connected || running}
        >
          {running ? <LoaderCircle className="spin" /> : <TestTube2 />}
          {language === "zh" ? "测试接口" : "Test API"}
        </button>
        <button className="button secondary" onClick={onActivity}>
          <Activity />
          {language === "zh" ? "调用情况" : "Activity"}
        </button>
      </div>
    </section>
  );
}

function DeploymentPanel({
  status,
  classifier,
  language,
  busy,
  message,
  onPathChange,
  onStart,
  onStop,
  onRefresh,
}: {
  status: DeploymentStatus | null;
  classifier: ServiceSettings;
  language: "en" | "zh";
  busy: boolean;
  message: { ok: boolean; text: string } | null;
  onPathChange: (value: ServiceSettings) => void;
  onStart: () => void;
  onStop: () => void;
  onRefresh: () => void;
}) {
  const state = status?.state ?? "offline";
  const connected = Boolean(status?.connected);
  const stateText =
    language === "zh"
      ? {
          offline: "未运行",
          available: "已检测，未连接",
          starting: "正在加载模型",
          ready: "已就绪",
          error: "启动失败",
        }[state]
      : {
          offline: "Offline",
          available: "Detected · Not connected",
          starting: "Loading models",
          ready: "Ready",
          error: "Startup failed",
        }[state];
  const health = status?.health;
  const actionLabel =
    state === "available"
      ? language === "zh"
        ? "一键连接并启用"
        : "Connect & Enable"
      : language === "zh"
        ? "一键启动模型"
        : "Start Model Service";
  return (
    <section className={`deployment-control panel state-${state}`}>
      <div className="deployment-control-head">
        <div>
          <span className="deployment-icon">
            <Cpu />
          </span>
          <div>
            <p>
              {language === "zh" ? "统一模型运行时" : "Unified Model Runtime"}
            </p>
            <h2>Qwen3.5 Dual-Head Service</h2>
            <span>
              {language === "zh"
                ? "一个基础模型，按接口切换 LoRA 分类头与原始 LM Head。"
                : "One backbone; requests switch between the LoRA classifier and the original LM head."}
            </span>
          </div>
        </div>
        <span className={`deployment-state ${state}`}>
          {state === "starting" ? (
            <LoaderCircle className="spin" />
          ) : connected ? (
            <CheckCircle2 />
          ) : (
            <CircleOff />
          )}
          {stateText}
        </span>
      </div>
      <div className="runtime-grid">
        <div>
          <span>HTTP API</span>
          <strong>http://localhost:8001</strong>
          <small>FastAPI · Uvicorn · 1 worker</small>
        </div>
        <div>
          <span>GPU Runtime</span>
          <strong>{health?.gpu || "RTX 5080 / CUDA"}</strong>
          <small>
            {health?.cuda_available === false
              ? "CUDA unavailable"
              : `${health?.gpu_memory_allocated_gb ?? "—"} GB allocated`}
          </small>
        </div>
        <div>
          <span>{language === "zh" ? "当前模式" : "Current Mode"}</span>
          <strong>
            {health?.loaded_family === "classifier"
              ? "LoRA Classifier"
              : health?.loaded_family === "vlm"
                ? "Base LM / Vision"
                : connected
                  ? "API Managed"
                  : "Waiting"}
          </strong>
          <small>{health?.architecture || "one-backbone-dual-head"}</small>
        </div>
      </div>
      <div className="deployment-paths">
        <label className="field">
          <span>
            {language === "zh"
              ? "Qwen3.5-2B 基础模型目录"
              : "Qwen3.5-2B Base Model Directory"}
          </span>
          <input
            value={classifier.base_model_path}
            onChange={(event) =>
              onPathChange({
                ...classifier,
                base_model_path: event.target.value,
              })
            }
            spellCheck={false}
          />
        </label>
        <label className="field">
          <span>
            {language === "zh"
              ? "LoRA + Classification Head 目录"
              : "LoRA + Classification Head Directory"}
          </span>
          <input
            value={classifier.adapter_path}
            onChange={(event) =>
              onPathChange({ ...classifier, adapter_path: event.target.value })
            }
            spellCheck={false}
          />
        </label>
      </div>
      <div className="endpoint-checks">
        {[
          "/health",
          "/v1/models",
          "/v1/classify",
          "/v1/chat/completions",
          "/v1/vision",
        ].map((endpoint) => (
          <span
            className={status?.endpoints.includes(endpoint) ? "ok" : ""}
            key={endpoint}
          >
            {status?.endpoints.includes(endpoint) ? (
              <CheckCircle2 />
            ) : (
              <CircleOff />
            )}
            {endpoint}
          </span>
        ))}
      </div>
      {message ? (
        <div className={`inline-message ${message.ok ? "success" : "warning"}`}>
          {message.text}
        </div>
      ) : null}
      {status?.last_error && !message ? (
        <div className="inline-message warning">{status.last_error}</div>
      ) : null}
      <div className="deployment-actions">
        {connected ? (
          <button className="button secondary" onClick={onStop} disabled={busy}>
            <CircleOff />
            {status?.process.owned
              ? language === "zh"
                ? "停止模型服务"
                : "Stop Model Service"
              : language === "zh"
                ? "断开 APP 连接"
                : "Disconnect APP"}
          </button>
        ) : (
          <button
            className="button primary deployment-start"
            onClick={onStart}
            disabled={busy || state === "starting"}
          >
            {busy || state === "starting" ? (
              <LoaderCircle className="spin" />
            ) : (
              <Play />
            )}
            {actionLabel}
          </button>
        )}
        <button
          className="button secondary"
          onClick={onRefresh}
          disabled={busy}
        >
          <RefreshCw />
          {language === "zh" ? "刷新状态" : "Refresh Status"}
        </button>
      </div>
    </section>
  );
}

function EngineeringSettings({
  draft,
  setDraft,
  language,
  onResetPrompts,
  labels,
}: {
  draft: SystemSettings;
  setDraft: React.Dispatch<React.SetStateAction<SystemSettings>>;
  language: "en" | "zh";
  onResetPrompts: (names?: string[]) => void;
  labels: Label[];
}) {
  const [analysisEditor,setAnalysisEditor]=useState(false);
  const [classifierCopied,setClassifierCopied]=useState(false);
  const [classifierVerified,setClassifierVerified]=useState(false);
  const zh = language === "zh";
  const performance = draft.performance;
  const updatePerformance = (
    key: keyof typeof performance,
    value: number | boolean,
  ) =>
    setDraft((current) => ({
      ...current,
      performance: { ...current.performance, [key]: value },
    }));
  const promptNames = ["classifier", "distance"] as const;
  const promptTitles = {
    classifier: zh ? "分类指令" : "Classification instruction",
    distance: zh ? "距离提取" : "Distance extraction",
  };
  const parameterValue: Parameters = {
    ...draft.analysis_parameters,
    classifier_contract_hash: draft.classifier_contract?.hash ?? '',
    config_revision: draft.config_revision,
    performance: draft.performance,
    prompts: draft.prompts,
    prompt_protocols: draft.prompt_protocols,
    prompt_hashes: {},
    reporting: draft.reporting,
    review_experience: draft.review_experience,
  };
  const updateAnalysisDefaults = (value: Parameters) => setDraft(current=>({
    ...current,
    analysis_parameters: {
      sampling_fps:value.sampling_fps,batch_size:value.batch_size,global_threshold:value.global_threshold,enabled_classes:value.enabled_classes,
      class_thresholds:value.class_thresholds,thresholds_calibrated:value.thresholds_calibrated,
      exit_delta:value.exit_delta,high_confidence_gate:value.high_confidence_gate,
      temporal_profiles:value.temporal_profiles,class_temporal_profiles:value.class_temporal_profiles,temporal_mode:value.temporal_mode,unified_temporal_profile:value.unified_temporal_profile,
      representative_frames:value.representative_frames,representative_min_separation_s:value.representative_min_separation_s,
      distance_vlm:value.distance_vlm,
    },
    performance:{...current.performance,classifier_batch_size:value.batch_size},
  }));
  return (
    <>
      <nav
        className="settings-subnav"
        aria-label={zh ? "设置分区" : "Settings sections"}
      >
        <a href="#model-deployment">{zh ? "模型部署" : "Model Deployment"}</a>
        <a href="#analysis-defaults">{zh ? "分析默认参数" : "Analysis Defaults"}</a>
        <a href="#performance">
          {zh ? "处理性能" : "Processing & Performance"}
        </a>
        <a href="#prompts">{zh ? "Prompt 管理" : "Prompt Management"}</a>
        <a href="#reporting">{zh ? "报告与导出" : "Reports & Export"}</a>
        <a href="#review-experience">{zh ? "审核体验" : "Review Experience"}</a>
        <a href="#appearance">{zh ? "品牌与外观" : "Branding & Appearance"}</a>
      </nav>
      <section id="analysis-defaults" className="settings-section">
        <div className="section-title"><div><SlidersHorizontal/><h2>{zh?'分析默认参数':'Analysis Defaults'}</h2></div><p>{zh?'新任务与版本化重新分析使用这些完整参数；运行任务保留不可变快照。':'New jobs and versioned re-analysis use these complete defaults; running jobs keep an immutable snapshot.'}</p></div>
        <div className="analysis-default-summary panel">
          <div><strong>{draft.analysis_parameters.sampling_fps} FPS</strong><span>{zh?'帧采样':'Frame sampling'}</span></div>
          <div><strong>Batch {draft.analysis_parameters.batch_size}</strong><span>{zh?'分类微批量':'Classification micro-batch'}</span></div>
          <div><strong>{Math.round(draft.analysis_parameters.global_threshold*100)}%</strong><span>{zh?'全局阈值':'Global threshold'}</span></div>
          <div><strong>{draft.analysis_parameters.enabled_classes.length}/17</strong><span>{zh?'启用类别':'Enabled classes'}</span></div>
          <div><strong>{draft.analysis_parameters.distance_vlm.attempts_per_frame} × {draft.analysis_parameters.distance_vlm.max_frames_per_event}+{draft.analysis_parameters.distance_vlm.additional_candidate_frames}</strong><span>Distance</span></div>
          <button className="button secondary" disabled={Boolean(draft.locks?.analysis_parameters)} onClick={()=>setAnalysisEditor(true)}><SlidersHorizontal/>{zh?'编辑全部参数':'Edit All Parameters'}</button>
        </div>
        {draft.locks?.analysis_parameters?<div className="settings-lock-notice"><LockKeyhole/>{zh?`有 ${draft.locks.active_analysis_jobs} 个任务正在处理，分析默认参数已锁定。`:`${draft.locks.active_analysis_jobs} active job(s); analysis defaults are locked until processing finishes.`}</div>:null}
        <ParameterDrawer open={analysisEditor} labels={labels} value={parameterValue} onChange={updateAnalysisDefaults} onClose={()=>setAnalysisEditor(false)} readOnly={Boolean(draft.locks?.analysis_parameters)} language={language}/>
      </section>
      <section id="performance" className="settings-section">
        <div className="section-title">
          <div>
            <Gauge />
            <h2>{zh ? "处理与性能" : "Processing & Performance"}</h2>
          </div>
          <p>
            {zh
              ? "GPU 使用真实微批量；显存不足时自动拆分，不改变图像或模型。"
              : "GPU requests use real micro-batches. OOM recovery splits a batch without changing images or model weights."}
          </p>
        </div>
        <div className="settings-grid-five panel">
          {(
            [
              [
                "classifier_batch_size",
                zh ? "分类 Batch" : "Classification batch",
                1,
                16,
              ],
              [
                "distance_batch_size",
                zh ? "距离 Batch" : "Distance batch",
                1,
                16,
              ],
              [
                "preprocessing_workers",
                zh ? "CPU 预处理线程" : "CPU preprocessing workers",
                1,
                16,
              ],
              [
                "prefetch_batches",
                zh ? "预取 Batch" : "Prefetch batches",
                1,
                8,
              ],
              [
                "connection_retry_attempts",
                zh ? "连接重试次数" : "Connection retries",
                1,
                8,
              ],
            ] as const
          ).filter(([key])=>key!=="classifier_batch_size").map(([key, label, min, max]) => (
            <label className="field" key={key}>
              <span>
                {label}
                <span className="help-icon"><HelpCircle
                  aria-label={
                    zh
                      ? "该值会写入新任务及重新分析任务的参数快照。"
                      : "Stored in new and re-analysis parameter snapshots."
                  }
                /></span>
              </span>
              <input
                type="number"
                min={min}
                max={max}
                value={performance[key] as number}
                onChange={(event) =>
                  updatePerformance(key, Number(event.target.value))
                }
              />
            </label>
          ))}
          <label className="preference-toggle wide">
            <span>
              <ShieldCheck />
              <span>
                <strong>
                  {zh ? "自动 OOM 回退" : "Automatic OOM backoff"}
                </strong>
                <small>
                  {zh
                    ? "显存不足时二分批次并重试。"
                    : "Split and retry a batch when CUDA memory is insufficient."}
                </small>
              </span>
            </span>
            <input
              type="checkbox"
              checked={performance.automatic_oom_backoff}
              onChange={(event) =>
                updatePerformance("automatic_oom_backoff", event.target.checked)
              }
            />
          </label>
        </div>
      </section>
      <section id="prompts" className="settings-section">
        <div className="section-title">
          <div>
            <MessageSquareText />
            <h2>{zh ? "Prompt 管理" : "Prompt Management"}</h2>
          </div>
          <p>
            {zh
              ? "分类输入严格锁定为训练契约；距离与 API 自测试 Prompt 可编辑，并在保存时执行严格校验。事件描述由权威标签确定性生成。"
              : "Classification input is locked to the training contract. Distance and API self-test prompts remain editable with strict validation; event descriptions are deterministic label templates."}
          </p>
        </div>
        <div className="prompt-toolbar">
          <span>
            <LockKeyhole />
            {zh
              ? `配置修订 ${draft.config_revision}`
              : `Configuration revision ${draft.config_revision}`}
          </span>
          <button className="button secondary" onClick={() => onResetPrompts()}>
            <RotateCcw />
            {zh ? "全部恢复默认" : "Reset all prompts"}
          </button>
        </div>
        <div className="prompt-grid">
          {promptNames.map((name) => (
            <section className="settings-panel panel prompt-card" key={name}>
              <header>
                <div>
                  <h3>{promptTitles[name]}</h3>
                  <p>{name === "classifier" ? (zh ? "只读训练契约" : "Locked training contract") : (zh ? "可编辑指令区" : "Editable instruction")}</p>
                </div>
                {name === "classifier" ? <div className="prompt-header-actions"><button
                  className="text-button"
                  onClick={async () => {
                    await navigator.clipboard.writeText(`${draft.prompts.classifier}\n\n${draft.prompt_protocols.classifier}`);
                    setClassifierCopied(true);
                    window.setTimeout(()=>setClassifierCopied(false), 1800);
                  }}
                ><Copy />{classifierCopied ? (zh ? "已复制" : "Copied") : (zh ? "复制" : "Copy")}</button><button className="text-button" onClick={async()=>{const health=await api.health() as HealthContract & {classifier_contract_hash?:string};setClassifierVerified(health.classifier_contract_hash===draft.classifier_contract?.hash)}}><ShieldCheck/>{classifierVerified?(zh?'哈希已验证':'Hash verified'):(zh?'验证哈希':'Verify hash')}</button></div> : <button
                  className="text-button"
                  onClick={() => onResetPrompts([name])}
                >
                  <RotateCcw />
                  {zh ? "重置" : "Reset"}
                </button>}
              </header>
              <textarea
                rows={6}
                maxLength={4000}
                value={draft.prompts[name]}
                readOnly={name === "classifier"}
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    prompts: { ...current.prompts, [name]: event.target.value },
                  }))
                }
              />
              <label className="prompt-protocol">
                <span><ShieldCheck /> {zh ? "输出协议与安全规则（高级）" : "Output protocol & safeguards (advanced)"}</span>
                <textarea
                  rows={6}
                  maxLength={4000}
                  value={draft.prompt_protocols[name]}
                  readOnly={name === "classifier"}
                  onChange={(event) => setDraft((current) => ({
                    ...current,
                    prompt_protocols: { ...current.prompt_protocols, [name]: event.target.value },
                  }))}
                />
                <div>
                  <strong>
                    {name === "classifier"
                      ? zh
                        ? "只读训练契约"
                        : "Read-only training contract"
                      : zh
                        ? "可编辑，但保存时严格校验"
                        : "Editable with strict validation on save"}
                  </strong>
                  <p>
                    {name === "classifier"
                      ? zh
                        ? `System 与 User 文本按训练样例原样发送，不追加任何协议。SHA-256: ${draft.classifier_contract?.hash ?? "unavailable"}`
                        : `System and User text are sent exactly as trained, without appended instructions. SHA-256: ${draft.classifier_contract?.hash ?? "unavailable"}`
                      : name === "distance"
                        ? zh
                          ? "输出仅允许 XX.XX m 或 UNKNOWN；不可读时禁止猜测。"
                          : "Output only XX.XX m or UNKNOWN; never guess unreadable values."
                        : zh
                          ? "必须保留类别占位符、JSON 字段和禁止严重度推断规则。"
                          : "Keep both class placeholders, JSON fields, and the no-severity rule."}
                  </p>
                </div>
              </label>
            </section>
          ))}
          <section className="settings-panel panel prompt-card self-test-prompts">
            <header>
              <div>
                <h3>{zh ? "API 自测试 Prompt" : "API self-test prompts"}</h3>
                <p>{zh ? "可编辑；保存时严格校验" : "Editable with contract validation"}</p>
              </div>
            </header>
            {(['classifier','report','distance'] as const).map((name)=><label className="field" key={name}><span>{name==='classifier'?(zh?'分类验证期望':'Classifier expectation'):name==='report'?(zh?'报告测试请求':'Report request'):(zh?'距离测试请求':'Distance request')}</span><textarea rows={3} maxLength={1000} value={draft.self_test_prompts[name]} onChange={(event)=>setDraft(current=>({...current,self_test_prompts:{...current.self_test_prompts,[name]:event.target.value}}))}/></label>)}
            <p className="prompt-help">{zh?'分类文本只定义验证期望，不会替换锁定的训练 Prompt；报告与 Distance 文本会作为实际自测试请求发送。':'The classifier text defines validation expectations and never replaces the locked training prompt. Report and Distance texts are sent in their actual self-test requests.'}</p>
          </section>
        </div>
      </section>
      <section id="reporting" className="settings-section">
        <div className="section-title">
          <div>
            <FileText />
            <h2>{zh ? "报告生成与导出" : "Report Generation & Export"}</h2>
          </div>
          <p>
            {zh
              ? "批准后自动生成规范 JSON、PDF 和 XLSX。"
              : "Approval automatically generates canonical JSON, PDF, and XLSX."}
          </p>
        </div>
        <div className="report-settings panel">
          <div className="report-fields">
            <label className="field">
              <span>{zh ? "报告标题" : "Report title"}</span>
              <input
                maxLength={120}
                value={draft.reporting.title}
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    reporting: {
                      ...current.reporting,
                      title: event.target.value,
                    },
                  }))
                }
              />
            </label>
            <label className="field">
              <span>{zh ? "报告语言" : "Report language"}</span>
              <select
                value={draft.reporting.language}
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    reporting: {
                      ...current.reporting,
                      language: event.target
                        .value as SystemSettings["reporting"]["language"],
                    },
                  }))
                }
              >
                <option value="en">English</option>
                <option value="zh">简体中文</option>
                <option value="bilingual">Bilingual</option>
              </select>
            </label>
            <label className="field">
              <span>{zh ? "事件排序" : "Event order"}</span>
              <select
                value={draft.reporting.event_order}
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    reporting: {
                      ...current.reporting,
                      event_order: event.target
                        .value as SystemSettings["reporting"]["event_order"],
                    },
                  }))
                }
              >
                <option value="review_priority">Review priority</option>
                <option value="time">Time</option>
                <option value="distance">Distance</option>
                <option value="probability">Probability</option>
              </select>
            </label>
            <label className="field">
              <span>{zh ? "每事件图片数" : "Frames per event"}</span>
              <input
                type="number"
                min="1"
                max="3"
                value={draft.reporting.representative_frames}
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    reporting: {
                      ...current.reporting,
                      representative_frames: Number(event.target.value),
                    },
                  }))
                }
              />
            </label>
          </div>
          <div className="report-sections">
            <strong>{zh ? "PDF 板块" : "PDF sections"}</strong>
            {Object.entries(draft.reporting.sections).map(([name, enabled]) => (
              <label key={name}>
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(event) =>
                    setDraft((current) => ({
                      ...current,
                      reporting: {
                        ...current.reporting,
                        sections: {
                          ...current.reporting.sections,
                          [name]: event.target.checked,
                        },
                      },
                    }))
                  }
                />
                <span>{name.replaceAll("_", " ")}</span>
              </label>
            ))}
          </div>
        </div>
      </section>
      <section id="review-experience" className="settings-section">
        <div className="section-title">
          <div>
            <Eye />
            <h2>{zh ? "审核体验" : "Review Experience"}</h2>
          </div>
        </div>
        <div className="review-settings panel">
          <label className="field">
            <span>
              {zh ? "循环片段前后缓冲（秒）" : "Loop clip padding (seconds)"}
            </span>
            <input
              type="number"
              min="0"
              max="10"
              step="0.5"
              value={draft.review_experience.clip_padding_s}
              onChange={(event) =>
                setDraft((current) => ({
                  ...current,
                  review_experience: {
                    ...current.review_experience,
                    clip_padding_s: Number(event.target.value),
                  },
                }))
              }
            />
          </label>
          <label className="field">
            <span>{zh ? "默认播放速度" : "Default playback speed"}</span>
            <select
              value={draft.review_experience.default_playback_rate}
              onChange={(event) =>
                setDraft((current) => ({
                  ...current,
                  review_experience: {
                    ...current.review_experience,
                    default_playback_rate: Number(event.target.value) as
                      0.5 | 1 | 2,
                  },
                }))
              }
            >
              <option value="0.5">0.5×</option>
              <option value="1">1×</option>
              <option value="2">2×</option>
            </select>
          </label>
        </div>
      </section>
    </>
  );
}

export function SettingsPage({
  settings,
  onSaved,
  labels,
}: {
  settings: SystemSettings;
  onSaved: (value: SystemSettings) => void;
  labels: Label[];
}) {
  const [draft, setDraft] = useState(settings);
  const [savedSnapshot, setSavedSnapshot] = useState(JSON.stringify(settings));
  const [showScrollTop, setShowScrollTop] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deploymentBusy, setDeploymentBusy] = useState(false);
  const [deployment, setDeployment] = useState<DeploymentStatus | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(
    null,
  );
  const [deploymentMessage, setDeploymentMessage] = useState<{
    ok: boolean;
    text: string;
  } | null>(null);
  const [activityService, setActivityService] = useState<
    ServiceName | null | undefined
  >(undefined);
  const connectedRef = useRef(false);
  const language = draft.appearance.language;
  const dirty = JSON.stringify(draft) !== savedSnapshot;

  useEffect(() => {
    const onScroll = () => setShowScrollTop(window.scrollY > 500);
    const onBeforeUnload = (event: BeforeUnloadEvent) => { if (dirty) event.preventDefault() };
    window.addEventListener('scroll', onScroll, {passive:true});
    window.addEventListener('beforeunload', onBeforeUnload);
    onScroll();
    return () => { window.removeEventListener('scroll', onScroll); window.removeEventListener('beforeunload', onBeforeUnload) };
  }, [dirty]);

  const applySettings = useCallback(
    (value: SystemSettings) => {
      const normalized: SystemSettings = {
        ...value,
        appearance: { ...value.appearance, font_scale: value.appearance.font_scale ?? settings.appearance.font_scale ?? 1.0 },
        analysis_parameters: value.analysis_parameters ?? settings.analysis_parameters,
        locks: value.locks ?? settings.locks ?? { analysis_parameters: false, active_analysis_jobs: 0 },
      };
      setDraft(normalized);
      setSavedSnapshot(JSON.stringify(normalized));
      onSaved(normalized);
    },
    [onSaved, settings.analysis_parameters, settings.appearance.font_scale, settings.locks],
  );
  const loadDeployment = useCallback(async () => {
    try {
      const next = await api.deploymentStatus();
      setDeployment(next);
      if (next.connected && !connectedRef.current)
        applySettings(await api.systemSettings());
      connectedRef.current = next.connected;
    } catch (reason) {
      setDeploymentMessage({
        ok: false,
        text:
          reason instanceof Error
            ? reason.message
            : "Unable to read model status",
      });
    }
  }, [applySettings]);
  useEffect(() => {
    let active = true;
    const load = async () => {
      if (active) await loadDeployment();
    };
    void load();
    const timer = window.setInterval(load, 2000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [loadDeployment]);

  const changeService = (name: ServiceName, value: ServiceSettings) =>
    setDraft((current) => ({
      ...current,
      services: { ...current.services, [name]: value },
    }));
  const startDeployment = async () => {
    setDeploymentBusy(true);
    setDeploymentMessage(null);
    try {
      const result = await api.startDeployment({
        base_model_path: draft.services.classifier.base_model_path,
        adapter_path: draft.services.classifier.adapter_path,
      });
      setDeployment(result);
      if (result.settings) applySettings(result.settings);
      connectedRef.current = result.connected;
      setDeploymentMessage({
        ok: true,
        text:
          language === "zh"
            ? "模型服务已就绪，分类、报告和视觉接口均已启用。"
            : result.message || "Model service started successfully.",
      });
    } catch (reason) {
      setDeploymentMessage({
        ok: false,
        text:
          reason instanceof Error
            ? reason.message
            : "Unable to start model service",
      });
    } finally {
      setDeploymentBusy(false);
    }
  };
  const stopDeployment = async () => {
    setDeploymentBusy(true);
    setDeploymentMessage(null);
    try {
      const result = await api.stopDeployment();
      setDeployment(result);
      if (result.settings) applySettings(result.settings);
      connectedRef.current = false;
      setDeploymentMessage({
        ok: true,
        text:
          language === "zh"
            ? result.process.owned
              ? "模型服务已停止。"
              : "APP 已断开连接，外部模型进程仍保持运行。"
            : result.message || "Model service disconnected.",
      });
    } catch (reason) {
      setDeploymentMessage({
        ok: false,
        text:
          reason instanceof Error
            ? reason.message
            : "Unable to stop model service",
      });
    } finally {
      setDeploymentBusy(false);
    }
  };
  const save = async () => {
    setSaving(true);
    setNotice(null);
    try {
      applySettings(await api.saveSystemSettings(draft));
      setNotice({
        ok: true,
        text:
          language === "zh"
            ? "设置已保存并应用。"
            : "Settings saved and applied.",
      });
    } catch (reason) {
      setNotice({
        ok: false,
        text:
          reason instanceof Error ? reason.message : "Unable to save settings",
      });
    } finally {
      setSaving(false);
    }
  };
  const chooseLogo = (file: File | undefined) => {
    if (!file) return;
    if (file.size > 500_000) {
      setNotice({ ok: false, text: "Logo must be smaller than 500 KB." });
      return;
    }
    const reader = new FileReader();
    reader.onload = () =>
      setDraft((current) => ({
        ...current,
        branding: { ...current.branding, logo_data_url: String(reader.result) },
      }));
    reader.readAsDataURL(file);
  };
  const resetPrompts = async (names?: string[]) => {
    const confirmed = window.confirm(
      language === "zh"
        ? names
          ? "恢复此 Prompt 的默认内容？"
          : "恢复所有 Prompt 的默认内容？"
        : names
          ? "Reset this prompt to its default?"
          : "Reset all prompts to their defaults?",
    );
    if (!confirmed) return;
    try {
      applySettings(await api.resetPrompts(names));
      setNotice({
        ok: true,
        text:
          language === "zh"
            ? "Prompt 已恢复默认并创建新配置修订。"
            : "Prompts reset and a new configuration revision was created.",
      });
    } catch (reason) {
      setNotice({
        ok: false,
        text:
          reason instanceof Error ? reason.message : "Unable to reset prompts",
      });
    }
  };

  return (
    <div className="listing-page settings-page">
      <header className="page-title">
        <div>
          {dirty?<span className="unsaved-settings-badge" role="status">{language==='zh'?'有未保存的设置':'Unsaved changes'}</span>:null}
          <p>{language === "zh" ? "系统配置" : "System Configuration"}</p>
          <h1>{language === "zh" ? "设置" : "Settings"}</h1>
          <span>
            {language === "zh"
              ? "一键启动统一模型服务，并管理接口、品牌和显示偏好。"
              : "Start the unified model service in one click, then manage APIs, branding, and display preferences."}
          </span>
        </div>
        <div>
          <button
            className="button secondary"
            onClick={() => setActivityService(null)}
          >
            <SquareActivity />
            {language === "zh" ? "全部调用情况" : "All API Activity"}
          </button>
          <button className={`button primary ${dirty?'attention':''}`} onClick={save} disabled={saving||!dirty}>
            {saving ? <LoaderCircle className="spin" /> : <Save />}
            {saving
              ? language === "zh"
                ? "保存中…"
                : "Saving…"
              : language === "zh"
                ? "保存设置"
                : "Save Settings"}
          </button>
        </div>
      </header>
      {dirty?<div className="unsaved-settings-banner" role="status"><span>{language==='zh'?'参数已修改。请点击“保存设置”，新任务才会使用这些值。':'Settings have changed. Save them before creating a new job so the new values become authoritative.'}</span><button className="text-button" onClick={save}>{language==='zh'?'立即保存':'Save now'}</button></div>:null}
      <section id="model-deployment" className="settings-section">
        <div className="section-title">
          <div>
            <Cpu />
            <h2>{language === "zh" ? "模型部署" : "Model Deployment"}</h2>
          </div>
          <p>
            {language === "zh"
              ? "分类、报告和视觉接口共享一个 Qwen3.5-2B 主干。"
              : "Classification, report, and vision APIs share one Qwen3.5-2B backbone."}
          </p>
        </div>
        <DeploymentPanel
          status={deployment}
          classifier={draft.services.classifier}
          language={language}
          busy={deploymentBusy}
          message={deploymentMessage}
          onPathChange={(value) => changeService("classifier", value)}
          onStart={startDeployment}
          onStop={stopDeployment}
          onRefresh={loadDeployment}
        />
      </section>
      <section className="settings-section">
        <div className="section-title">
          <div>
            <Network />
            <h2>{language === "zh" ? "接口能力" : "API Capabilities"}</h2>
          </div>
          <p>
            {deployment?.connected
              ? language === "zh"
                ? "统一服务已连接，可执行实际接口测试。"
                : "Unified service connected; contract tests are available."
              : language === "zh"
                ? "启动模型后可测试以下接口。"
                : "Start the model service to test these endpoints."}
          </p>
        </div>
        <div className="settings-layout">
          {(["classifier", "report", "distance"] as ServiceName[]).map(
            (service) => (
              <CapabilityCard
                key={service}
                service={service}
                value={draft.services[service]}
                connected={Boolean(deployment?.connected)}
                language={language}
                onChange={(value) => changeService(service, value)}
                onActivity={() => setActivityService(service)}
              />
            ),
          )}
        </div>
      </section>
      <EngineeringSettings
        draft={draft}
        setDraft={setDraft}
        language={language}
        onResetPrompts={resetPrompts}
        labels={labels}
      />
      <div id="appearance" className="settings-lower">
        <section className="settings-panel panel">
          <div className="section-title compact">
            <div>
              <ImagePlus />
              <h2>{language === "zh" ? "工作区品牌" : "Workspace Branding"}</h2>
            </div>
          </div>
          <label className="field">
            <span>{language === "zh" ? "应用名称" : "Application Name"}</span>
            <input
              maxLength={40}
              value={draft.branding.app_name}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  branding: { ...draft.branding, app_name: event.target.value },
                })
              }
            />
          </label>
          <div className="logo-control">
            <span className="logo-preview">
              {draft.branding.logo_data_url ? (
                <img
                  src={draft.branding.logo_data_url}
                  alt="Custom logo preview"
                />
              ) : (
                <ImagePlus />
              )}
            </span>
            <div>
              <strong>
                {language === "zh" ? "自定义 Logo" : "Custom Logo"}
              </strong>
              <p>PNG, JPEG, WebP · max 500 KB</p>
              <label className="button secondary file-button">
                <ImagePlus />
                {language === "zh" ? "选择图片" : "Choose Image"}
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={(event) => chooseLogo(event.target.files?.[0])}
                />
              </label>
              {draft.branding.logo_data_url ? (
                <button
                  className="text-button reset-logo"
                  onClick={() =>
                    setDraft({
                      ...draft,
                      branding: { ...draft.branding, logo_data_url: null },
                    })
                  }
                >
                  <RotateCcw />
                  {language === "zh" ? "恢复默认" : "Use default"}
                </button>
              ) : null}
            </div>
          </div>
          <div className="version-readout">
            <span>{language === "zh" ? "显示版本" : "Displayed Version"}</span>
            <strong>v{draft.branding.version}</strong>
          </div>
        </section>
        <section className="settings-panel panel">
          <div className="section-title compact">
            <div>
              <Eye />
              <h2>{language === "zh" ? "显示与护眼" : "Display Comfort"}</h2>
            </div>
          </div>
          <label className="field">
            <span>{language === "zh" ? "界面主题" : "Interface Theme"}</span>
            <select
              value={draft.appearance.theme}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  appearance: {
                    ...draft.appearance,
                    theme: event.target
                      .value as SystemSettings["appearance"]["theme"],
                  },
                })
              }
            >
              <option value="dark">Engineering Dark</option>
              <option value="light">
                {language === "zh" ? "明亮白底" : "Bright Light"}
              </option>
              <option value="eye-care">
                {language === "zh" ? "护眼模式" : "Eye Care"}
              </option>
              <option value="high-contrast">
                {language === "zh" ? "高对比度" : "High Contrast"}
              </option>
            </select>
          </label>
          <label className="field">
            <span>{language === "zh" ? "强调色" : "Accent Color"}</span>
            <select
              value={draft.appearance.accent}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  appearance: {
                    ...draft.appearance,
                    accent: event.target
                      .value as SystemSettings["appearance"]["accent"],
                  },
                })
              }
            >
              <option value="cyan">Cyan</option>
              <option value="teal">Teal</option>
              <option value="amber">Amber</option>
              <option value="violet">Violet</option>
            </select>
          </label>
          <label className="field">
            <span>{language === "zh" ? "界面语言" : "Interface Language"}</span>
            <select
              value={language}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  appearance: {
                    ...draft.appearance,
                    language: event.target.value as "en" | "zh",
                  },
                })
              }
            >
              <option value="en">English</option>
              <option value="zh">简体中文</option>
            </select>
          </label>
          <label className="field">
            <span>{language === "zh" ? "字体大小" : "Font Size"}</span>
            <select value={draft.appearance.font_scale ?? 1.0} onChange={(event)=>setDraft({...draft,appearance:{...draft.appearance,font_scale:Number(event.target.value) as 0.9|1|1.1|1.2}})}>
              <option value="0.9">90% · Compact</option><option value="1">100% · Standard</option><option value="1.1">110% · Recommended</option><option value="1.2">120% · Large</option>
            </select>
          </label>
          <label className="preference-toggle">
            <span>
              <Palette />
              <span>
                <strong>
                  {language === "zh" ? "减少动效" : "Reduce Motion"}
                </strong>
                <small>
                  {language === "zh"
                    ? "减少扫描和加载动画。"
                    : "Minimizes scanning and loading animations."}
                </small>
              </span>
            </span>
            <input
              type="checkbox"
              checked={draft.appearance.reduce_motion}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  appearance: {
                    ...draft.appearance,
                    reduce_motion: event.target.checked,
                  },
                })
              }
            />
          </label>
        </section>
      </div>
      {notice ? (
        <div className={`settings-toast ${notice.ok ? "success" : "failure"}`}>
          {notice.ok ? <CheckCircle2 /> : <AlertCircle />}
          {notice.text}
        </div>
      ) : null}
      {activityService !== undefined ? (
        <ActivityMonitor
          service={activityService}
          language={language}
          onClose={() => setActivityService(undefined)}
        />
      ) : null}
      <div className="settings-note">
        <ShieldCheck />
        <div>
          <strong>{language === "zh" ? "运行规则" : "Runtime Policy"}</strong>
          <p>
            {language === "zh"
              ? "分类请求启用 LoRA 与 score Head；报告和视觉请求卸载 LoRA，使用原始 LM Head。单 Worker 避免并发切换导致显存冲突。"
              : "Classification enables LoRA and the score head; report and vision requests use the original LM head. One worker prevents unsafe concurrent GPU mode changes."}
          </p>
        </div>
      </div>
      {showScrollTop?<button className="scroll-to-top" onClick={()=>window.scrollTo({top:0,behavior:draft.appearance.reduce_motion?'auto':'smooth'})} aria-label={language==='zh'?'返回顶部':'Back to top'} title={language==='zh'?'返回顶部':'Back to top'}><ArrowUp/></button>:null}
    </div>
  );
}
