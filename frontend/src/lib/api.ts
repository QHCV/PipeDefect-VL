import type { ApiActivity, AppConfig, DeploymentStatus, DistanceRetryResult, Event, HealthContract, Job, JobActivityPage, ModelStatus, Parameters, ServiceName, ServiceSettings, SystemSettings } from './types'

const API = import.meta.env.VITE_API_URL ?? '/api'
let activeFeatures = new Set<string>()
let activeContractVersion = 0

export class ApiError extends Error {
  status: number
  code: string
  details: Record<string, unknown>
  constructor(status: number, message: string, code='HTTP_ERROR', details: Record<string, unknown>={}) { super(message); this.name='ApiError'; this.status=status; this.code=code; this.details=details }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, init)
  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: response.statusText }))
    const detail = payload.detail
    if (detail && typeof detail === 'object') throw new ApiError(response.status, String(detail.message ?? response.statusText), String(detail.code ?? 'HTTP_ERROR'), detail.details ?? {})
    throw new ApiError(response.status, String(detail ?? response.statusText))
  }
  return response.json() as Promise<T>
}

export const api = {
  setContract: (health: HealthContract) => { activeFeatures = new Set(health.features ?? []); activeContractVersion = health.api_contract_version ?? 0 },
  supports: (feature: string) => activeContractVersion >= 3 && activeFeatures.has(feature),
  config: () => request<AppConfig>('/config'),
  health: () => request<HealthContract>('/health'),
  systemSettings: () => request<SystemSettings>('/system/settings'),
  saveSystemSettings: (value: SystemSettings) => request<SystemSettings>('/system/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) }),
  resetPrompts: (names?: string[]) => request<SystemSettings>('/system/prompts/reset', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(names?{names}:{}) }),
  testApi: (service: ServiceName, draft: ServiceSettings) =>
    request<{ ok: boolean; service: string; message: string; latency_ms: number | null; model: string; details: Record<string, unknown> }>(`/system/test-api/${service}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(draft) }),
  validateModel: (service: ServiceName, draft: ServiceSettings) => request<{ok:boolean;service:string;errors:string[]}>(`/system/models/${service}/validate`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(draft) }),
  enableModel: (service: ServiceName, draft: ServiceSettings) => request<{ok:boolean;service:string;settings:ServiceSettings;remote:Record<string,unknown>}>(`/system/models/${service}/enable`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(draft) }),
  disableModel: (service: ServiceName) => request<{ok:boolean;service:string;settings:ServiceSettings;warning:string}>(`/system/models/${service}/disable`, { method:'POST' }),
  modelStatus: () => request<ModelStatus>('/system/models/status'),
  deploymentStatus: () => request<DeploymentStatus>('/system/model-deployment/status'),
  startDeployment: (value: { base_model_path: string; adapter_path: string }) => request<DeploymentStatus>('/system/model-deployment/start', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(value) }),
  stopDeployment: () => request<DeploymentStatus>('/system/model-deployment/stop', { method:'POST' }),
  deploymentLogs: () => request<{lines:string[];path:string}>('/system/model-deployment/logs'),
  apiActivity: (limit=100) => request<ApiActivity[]>(`/system/api-activity?limit=${limit}`),
  jobs: () => request<Job[]>('/jobs'),
  job: (id: string) => request<Job>(`/jobs/${id}`),
  jobActivity: (id:string, limit=200, beforeId?:number|null) => request<JobActivityPage>(`/jobs/${id}/activity?limit=${limit}${beforeId?`&before_id=${beforeId}`:''}`),
  createJob: (video: File, metadata: Record<string, string>, parameters: Parameters) => {
    const form = new FormData()
    form.append('video', video)
    form.append('metadata', JSON.stringify(metadata))
    form.append('parameters', JSON.stringify(parameters))
    return request<Job>('/jobs', { method: 'POST', body: form })
  },
  cancel: (id: string) => request<Job>(`/jobs/${id}/cancel`, { method: 'POST' }),
  cancelAndDelete: (id: string) => request<{id:string;status:'deleted'|'deletion_pending';job?:Job;removed?:string[]}>(`/jobs/${id}/cancel-and-delete`, { method: 'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({confirmed:true}) }),
  deleteJob: (id: string) => request<{ deleted: boolean; id: string }>(`/jobs/${id}`, { method: 'DELETE' }),
  patchEvent: (jobId: string, eventId: string, patch: Partial<Event>) =>
    request<Event>(`/jobs/${jobId}/events/${eventId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),
  approve: (id: string) => request<{job:Job;export:{status:'ready'|'failed'|'not_requested';downloads:Record<string,string>;error?:string}}>(`/jobs/${id}/approve`, { method: 'POST' }),
  acceptAiReview: (id: string, operator='') => request<{job:Job;export:{status:'ready'|'failed'|'not_requested';downloads:Record<string,string>;error?:string}}>(`/jobs/${id}/accept-ai-review`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({risk_acknowledged:true,operator}) }),
  reanalyze: (id: string) => request<Job>(`/jobs/${id}/reanalyze`, {method:'POST'}),
  revisions: (id: string) => request<Array<Record<string,unknown>>>(`/jobs/${id}/revisions`),
  patchEndDistance: (id:string,distance_m:number,operator='') => request<Job>(`/jobs/${id}/end-distance`, {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({distance_m,operator})}),
  retryDistance: (jobId:string,eventId:string) => request<DistanceRetryResult>(`/jobs/${jobId}/events/${eventId}/retry-distance`, {method:'POST'}),
  retryUnknownDistances: (jobId:string) => request<{retried:number;job:Job}>(`/jobs/${jobId}/retry-distances`, {method:'POST'}),
  revealExports: (jobId:string) => request<{opened:boolean;directory:string}>(`/jobs/${jobId}/exports/reveal`, {method:'POST'}),
  createExports: (id: string) =>
    request<{ job: Job; downloads: Record<string, string> }>(`/jobs/${id}/exports`, { method: 'POST' }),
  videoUrl: (id: string) => `${API}/jobs/${id}/video`,
  frameUrl: (id: string, frameId: string) => `${API}/jobs/${id}/frames/${frameId}`,
  exportUrl: (id: string, kind: string) => `${API}/jobs/${id}/exports/${kind}`,
  exportBundleUrl: (id: string) => `${API}/jobs/${id}/exports/bundle`,
  processingLogUrl: (id: string) => `${API}/jobs/${id}/exports/processing-log`,
  progressUrl: (id: string) => `${API}/jobs/${id}/progress`,
  manualUrl: (language: 'en' | 'zh') => `${API}/manuals/${language}`,
}
