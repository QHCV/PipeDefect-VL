export type Label = {
  id: number
  code: string
  name: string
  category: 'structural' | 'functional'
  description: string
}

export type Parameters = {
  sampling_fps: number
  batch_size: number
  global_threshold: number
  enabled_classes: string[]
  class_thresholds: Record<string, number>
  thresholds_calibrated: boolean
  exit_delta: number
  high_confidence_gate: number
  temporal_profiles: Record<string, {
    entry_window_s: number
    min_positive_hits: number
    min_event_duration_s: number
    min_hit_ratio: number
    release_gap_s: number
    merge_gap_s: number
  }>
  class_temporal_profiles: Record<string, string>
  temporal_mode: 'class_profiles'|'unified'
  unified_temporal_profile: Parameters['temporal_profiles'][string]
  representative_frames: number
  representative_min_separation_s: number
  distance_vlm: {
    enabled: boolean
    mode: 'hybrid' | 'vlm' | 'ocr'
    ocr_enabled: boolean
    profile: 'meters' | 'chainage' | 'custom'
    custom_regex: string
    min_confidence: number
    ocr_min_confidence: number
    vlm_min_confidence: number
    cross_engine_tolerance_m: number
    max_frames_per_event: number
    min_consensus_frames: number
    consensus_tolerance_m: number
    end_anchor_frames: number
    attempts_per_frame: number
    additional_candidate_frames: number
    retry_unknown: boolean
    ocr_device: 'gpu:0'|'cpu'
    ocr_model: string
    ocr_batch_size: number
    ocr_timeout_s: number
    cpu_fallback: boolean
    single_engine_consensus_frames: number
    max_crawler_speed_mps: number
    image_variants: string[]
  }
  config_revision: number
  performance: PerformanceSettings
  prompts: PromptSettings
  prompt_protocols: PromptSettings
  prompt_hashes: Record<string, string>
  reporting: ReportingSettings
  review_experience: ReviewExperienceSettings
  classifier_contract_hash: string
}

export type PerformanceSettings = { classifier_batch_size: number; distance_batch_size: number; preprocessing_workers: number; prefetch_batches: number; automatic_oom_backoff: boolean; connection_retry_attempts: number }
export type PromptSettings = { classifier: string; distance: string }
export type ReportingSettings = { language: 'en'|'zh'|'bilingual'; title: string; event_order: 'review_priority'|'time'|'distance'|'probability'; representative_frames: number; auto_export: boolean; sections: Record<string, boolean> }
export type ReviewExperienceSettings = { clip_padding_s: number; default_playback_rate: 0.5|1|2 }
export type AnalysisDefaults = Pick<Parameters, 'sampling_fps'|'batch_size'|'global_threshold'|'enabled_classes'|'class_thresholds'|'thresholds_calibrated'|'exit_delta'|'high_confidence_gate'|'temporal_profiles'|'class_temporal_profiles'|'temporal_mode'|'unified_temporal_profile'|'representative_frames'|'representative_min_separation_s'|'distance_vlm'>

export type AppConfig = {
  labels: Label[]
  default_parameters: Parameters
  models: {
    classifier: Array<{ id: string; name: string; warning: string | null }>
    report: Array<{ id: string; name: string }>
    distance: Array<{ id: string; name: string }>
  }
  accepted_video_types: string[]
}

export type ServiceName = 'classifier' | 'report' | 'distance'
export type ServiceSettings = { url: string; model: string; token_configured: boolean; token?: string; clear_token?: boolean; enabled: boolean; provider: 'native' | 'external'; base_model_path: string; adapter_path: string }
export type SystemSettings = {
  config_revision: number
  services: Record<ServiceName, ServiceSettings>
  branding: { app_name: string; logo_data_url: string | null; version: string }
  appearance: { theme: 'dark' | 'eye-care' | 'high-contrast' | 'light'; accent: 'cyan' | 'teal' | 'amber' | 'violet'; reduce_motion: boolean; language: 'en' | 'zh'; font_scale: 0.9|1|1.1|1.2 }
  analysis_parameters: AnalysisDefaults
  performance: PerformanceSettings
  prompts: PromptSettings
  prompt_protocols: PromptSettings
  self_test_prompts: { classifier: string; report: string; distance: string }
  reporting: ReportingSettings
  review_experience: ReviewExperienceSettings
  classifier_contract: { hash: string; locked: true; system_prompt: string; user_prompt: string }
  locks?: { analysis_parameters: boolean; active_analysis_jobs: number }
}
export type ModelStatus = Record<ServiceName, { enabled: boolean; provider: string; reachable: boolean; remote: null | { loaded_family?: string | null; enabled?: string[]; cuda_available?: boolean; last_error?: string | null } }>
export type DeploymentStatus = {
  url: string
  state: 'offline' | 'available' | 'starting' | 'ready' | 'error'
  reachable: boolean
  contract_valid: boolean
  ready: boolean
  connected: boolean
  models: string[]
  endpoints: string[]
  required_endpoints: string[]
  error: string
  last_error: string
  health: null | { architecture?: string; gpu?: string; cuda_available?: boolean; loaded_family?: string; gpu_memory_allocated_gb?: number; classification_labels?: number }
  process: { owned: boolean; pid: number | null; running: boolean; exit_code: number | null; launcher?: 'windows' | 'wsl' | null }
  message?: string
  settings?: SystemSettings
}
export type ApiActivity = { id: number; service: ServiceName | 'deployment'; operation: string; status: 'success' | 'warning' | 'error'; latency_ms: number | null; message: string; created_at: string }

export type Frame = {
  id: string
  index: number
  time_s: number
  image_url: string
  probabilities: Record<string, number>
  distance_m: number | null
  distance_confidence: number | null
}

export type Event = {
  id: string
  label_code: string
  label_name: string
  category: 'structural' | 'functional'
  start_time_s: number
  end_time_s: number
  start_distance_m: number | null
  end_distance_m: number | null
  location_distance_m?: number | null
  distance_range_m?: [number, number] | null
  distance_resolution_level?: 'verified_hybrid'|'verified_ocr'|'verified_vlm'|'provisional_vlm_best'|'unresolved'
  peak_probability: number
  peak_frame_id?: string|null
  peak_time_s?: number
  temporal_profile: string
  observation_ids: string[]
  representative_frame_ids: string[]
  distance_frame_ids: string[]
  distance_confidence: number | null
  distance_readings: Array<Record<string, unknown>>
  description: string
  visual_evidence: string
  notes: string
  reviewed: boolean
  distance_status?: 'confirmed'|'unknown'|'conflict'
  review_priority_score: number
  review_priority: 'high'|'medium'|'standard'
  review_reasons: string[]
  disposition?: 'defect'|'normal'
  model_label_code?: string
  disposition_reason?: string
  disposition_audit?: Array<Record<string, unknown>>
  description_source?: string
}

export type CategoryStatistic = { code:string; name:string; category:'structural'|'functional'; count:number; share:number; average_peak_probability:number; maximum_peak_probability:number }
export type CategoryStatistics = { effective_event_count:number; structural_event_count:number; functional_event_count:number; excluded_normal_count:number; categories:CategoryStatistic[] }
export type JobActivity = { id:number; job_id:string; stage:string; subtask:string; status:string; message:string; created_at:string; details?:Record<string,unknown> }
export type JobActivityPage = { items:JobActivity[]; total:number; next_before_id:number|null }

export type PipeMapLayout = {
  scene_version?: number
  axis_start_m: number
  axis_end_m: number|null
  ticks_m: number[]
  clusters: Array<{ id:string; category:'structural'|'functional'; distance_m:number; primary_label_code:string; count:number; event_ids:string[]; items:Array<{id:string;label_code:string;label_name:string;category:'structural'|'functional';distance_m:number;start_time_s:number;peak_probability:number}> }>
  unpositioned_event_ids: string[]
  conflict_event_ids: string[]
  reverse_segments: Array<{from_m:number;to_m:number}>
  pipe?: {open_ends:boolean;body_y:number;body_height:number;tick_lane:string}
  lanes?: {structural:string;functional:string}
}

export type HealthContract = {
  status: string
  version: string
  app_version?: string
  api_contract_version?: number
  instance_id?: string
  features?: string[]
}

export type DistanceRetryResult = {
  event: Event
  audit: Record<string, unknown>
  attempt_id: string
  new_candidate_frames: string[]
  ocr_attempts: number
  vlm_image_requests: number
  vlm_text_requests: number
  vlm_fusion_requests: number
  candidate_values: number[]
  trajectory: Record<string, unknown>
  resolution_level: string
  final_distance_m: number | null
  review_warning: string | null
  consensus: { status: string; frame_ids: string[]; distance_m: number | null; confidence: number | null; rejection_reasons: string[] }
}

export type Job = {
  id: string
  name: string
  state: string
  progress: number
  stage_message: string
  progress_detail: null | {
    stage?: string; subtask?: string; status?: string; message?: string
    completed?: number; total?: number; percent?: number; eta_s?: number|null; throughput?: number|null
    requested_batch?: number; actual_batch?: number; oom_backoff_count?: number
    ocr_attempts?: number; vlm_requests?: number; current_frame?: string; current_event?: string
    gpu_utilization_percent?: number|null; gpu_memory_used_mb?: number|null; loaded_model_family?: string
    elapsed_s?: number; total_elapsed_s?: number; stage_elapsed_s?: number; processing_started_at?: string
    last_checkpoint?: string; updated_at?: string; recent_activity?: Array<{at?:string;message?:string}>
  }
  delete_after_cancel?: boolean
  deletion_requested_at?: string|null
  parameter_usage?: Array<{path:string;stage:string;value:unknown}>
  source_filename: string
  source_checksum: string
  metadata: Record<string, string>
  parameters: Parameters
  analysis: null | {
    schema_version: string
    video: { duration_s: number; source_fps: number; sampled_frames: number; width: number; height: number; end_distance_m?: number|null; end_distance_confidence?: number|null; end_distance_status?: string; end_distance_source?: string }
    frames: Frame[]
    distance_readings: Array<Record<string, unknown>>
    temporal_rejections: Array<Record<string, unknown>>
    observations: Array<Record<string, unknown>>
    events: Event[]
    warnings: string[]
    pipe_map?: PipeMapLayout
    statistics?: CategoryStatistics
  }
  provenance: Record<string, unknown>
  error: string | null
  failure_report: null | { code: string; stage: string; service: string; message: string; exception_type: string; recoverable: boolean; occurred_at: string; checkpoint_available: boolean; suggestions: string[]; technical_trace: string }
  created_at: string
  updated_at: string
  approved_at: string | null
  processing_started_at?: string | null
  processing_finished_at?: string | null
  total_elapsed_s?: number | null
}
