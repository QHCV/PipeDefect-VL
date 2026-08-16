import { CircleHelp, SlidersHorizontal, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { Label, Parameters } from '../lib/types'
import { ParameterGuide } from './ParameterGuide'

type Props = {
  open: boolean
  labels: Label[]
  value: Parameters
  onChange: (value: Parameters) => void
  onClose: () => void
  readOnly?: boolean
  language?: 'en'|'zh'
}

type TemporalProfile = Parameters['temporal_profiles'][string]

function NumberField({ label, value, min, max, step, onChange, disabled }: { label: string; value: number; min: number; max: number; step: number; onChange: (value: number) => void; disabled?: boolean }) {
  return <label className="field compact"><span>{label}</span><input type="number" value={value} min={min} max={max} step={step} onChange={(e) => onChange(Number(e.target.value))} disabled={disabled} /></label>
}

export function ParameterDrawer({ open, labels, value, onChange, onClose, readOnly, language='en' }: Props) {
  const [guide,setGuide]=useState(false)
  useEffect(()=>{if(open)return;const timer=window.setTimeout(()=>setGuide(false),0);return()=>window.clearTimeout(timer)},[open])
  const zh=language==='zh'
  const t=(en:string,cn:string)=>zh?cn:en
  const imageVariants = value.distance_vlm.image_variants ?? ['original','subtitle_roi','clahe','sharpen_upscale']
  const update = (patch: Partial<Parameters>) => onChange({ ...value, ...patch })
  const updateProfile = (name: string, patch: Partial<TemporalProfile>) => update({ temporal_profiles: { ...value.temporal_profiles, [name]: { ...value.temporal_profiles[name], ...patch } } })
  const enabledClasses = value.enabled_classes ?? labels.map((label) => label.code)
  const setClassEnabled = (code: string, enabled: boolean) => {
    const next = enabled ? [...enabledClasses, code] : enabledClasses.filter((item) => item !== code)
    if (next.length) update({ enabled_classes: labels.map((item) => item.code).filter((item) => next.includes(item)) })
  }
  return (
    <aside className={`parameter-drawer ${open ? 'open' : ''}`} aria-hidden={!open}>
      <header><div><SlidersHorizontal size={18} /><strong>{zh?'分析参数':'Analysis parameters'}</strong></div><div className="drawer-header-actions"><button className="icon-button" onClick={()=>setGuide(true)} title={zh?'查看参数详细说明':'Open parameter guide'} aria-label={zh?'参数说明':'Parameter guide'}><CircleHelp size={18}/></button><button className="icon-button" onClick={onClose} aria-label={zh?'关闭参数':'Close parameters'}><X size={18} /></button></div></header>
      {readOnly && <div className="info-strip">{t('Parameters are locked after upload.','参数在上传后锁定。')}</div>}
      <section>
        <h3>{t('Frame Sampling','视频帧采样')}</h3>
        <div className="field-grid">
          <NumberField label={t('Sampling FPS','采样 FPS')} value={value.sampling_fps} min={0.5} max={10} step={0.5} disabled={readOnly} onChange={(sampling_fps) => update({ sampling_fps })} />
          <NumberField label={t('API batch size','API 批量大小')} value={value.batch_size} min={1} max={16} step={1} disabled={readOnly} onChange={(batch_size) => update({ batch_size })} />
        </div>
      </section>
      <section>
        <h3>{t('Detection Thresholds','检测阈值')}</h3>
        <div className="field-grid">
          <NumberField label={t('Global threshold','全局阈值')} value={value.global_threshold} min={0} max={1} step={0.01} disabled={readOnly} onChange={(global_threshold) => update({ global_threshold, class_thresholds: Object.fromEntries(labels.map((item) => [item.code, global_threshold])) })} />
          <NumberField label={t('Exit hysteresis delta','退出滞回差值')} value={value.exit_delta} min={0} max={0.5} step={0.01} disabled={readOnly} onChange={(exit_delta) => update({ exit_delta })} />
          <NumberField label={t('High-confidence gate','高置信度门限')} value={value.high_confidence_gate} min={0} max={1} step={0.01} disabled={readOnly} onChange={(high_confidence_gate) => update({ high_confidence_gate })} />
        </div>
        <div className="threshold-list">
          <div className="class-selection-toolbar"><strong>{t(`${enabledClasses.length} of ${labels.length} enabled`,`${enabledClasses.length}/${labels.length} 个类别已启用`)}</strong><button type="button" className="text-button" disabled={readOnly||enabledClasses.length===labels.length} onClick={()=>update({enabled_classes:labels.map(item=>item.code)})}>{t('Select all','全选')}</button></div>
          {labels.map((label) => { const enabled=enabledClasses.includes(label.code); const threshold=value.class_thresholds[label.code]; return <div className={`threshold-row ${enabled?'enabled':'disabled'}`} key={label.code}>
            <label className="class-enable"><input type="checkbox" checked={enabled} disabled={readOnly||(enabled&&enabledClasses.length===1)} onChange={(e)=>setClassEnabled(label.code,e.target.checked)}/><span>{label.code}</span><small>{label.name}</small></label>
            <input aria-label={`${label.code} threshold slider`} type="range" min="0" max="1" step="0.01" value={threshold} disabled={readOnly||!enabled} onChange={(e) => update({ class_thresholds: { ...value.class_thresholds, [label.code]: Number(e.target.value) } })} />
            <input aria-label={`${label.code} threshold`} className="threshold-number" type="number" min="0" max="1" step="0.01" value={threshold} disabled={readOnly||!enabled} onChange={(e)=>update({class_thresholds:{...value.class_thresholds,[label.code]:Math.min(1,Math.max(0,Number(e.target.value)))}})}/>
          </div>})}
        </div>
        <p className="drawer-copy">{t('The model still returns all 17 sigmoid outputs. Disabled classes are excluded from thresholding, temporal confirmation, events and reports.','模型仍返回完整 17 维 sigmoid。未启用类别不会进入阈值判定、时间域确认、事件或报告。')}</p>
      </section>
      <section>
        <h3>{t('Time-domain Confirmation','时间域多帧确认')}</h3>
        <p className="drawer-copy">{t('Distance never affects confirmation or merging. Every profile requires repeated hits, so an isolated one-frame spike is rejected.','Distance 不参与缺陷确认或合并。所有配置均要求重复命中，因此会过滤单帧突发误判。')}</p>
        <div className="temporal-mode-selector" role="group" aria-label={t('Temporal mode','时间域模式')}><button type="button" className={value.temporal_mode==='unified'?'active':''} disabled={readOnly} onClick={()=>update({temporal_mode:'unified'})}>{t('Unified profile','统一参数')}</button><button type="button" className={value.temporal_mode!=='unified'?'active':''} disabled={readOnly} onClick={()=>update({temporal_mode:'class_profiles'})}>{t('Three profiles','三类参数')}</button></div>
        {value.temporal_mode==='unified' ? <div className="temporal-profile"><strong>{t('Unified · all enabled classes','统一 · 所有启用类别')}</strong><div className="field-grid">
          <NumberField label={t('Evidence window (s)','证据窗口（秒）')} value={value.unified_temporal_profile.entry_window_s} min={0.1} max={30} step={0.1} disabled={readOnly} onChange={(entry_window_s)=>update({unified_temporal_profile:{...value.unified_temporal_profile,entry_window_s}})}/>
          <NumberField label={t('Minimum positive frames','最少阳性帧数')} value={value.unified_temporal_profile.min_positive_hits} min={2} max={20} step={1} disabled={readOnly} onChange={(min_positive_hits)=>update({unified_temporal_profile:{...value.unified_temporal_profile,min_positive_hits}})}/>
          <NumberField label={t('Minimum duration (s)','最短持续时间（秒）')} value={value.unified_temporal_profile.min_event_duration_s} min={0} max={30} step={0.05} disabled={readOnly} onChange={(min_event_duration_s)=>update({unified_temporal_profile:{...value.unified_temporal_profile,min_event_duration_s}})}/>
          <NumberField label={t('Minimum time support','最小时间支持率')} value={value.unified_temporal_profile.min_hit_ratio} min={0.01} max={1} step={0.05} disabled={readOnly} onChange={(min_hit_ratio)=>update({unified_temporal_profile:{...value.unified_temporal_profile,min_hit_ratio}})}/>
          <NumberField label={t('Release gap (s)','释放间隔（秒）')} value={value.unified_temporal_profile.release_gap_s} min={0.05} max={30} step={0.05} disabled={readOnly} onChange={(release_gap_s)=>update({unified_temporal_profile:{...value.unified_temporal_profile,release_gap_s}})}/>
          <NumberField label={t('Same-class merge gap (s)','同类合并间隔（秒）')} value={value.unified_temporal_profile.merge_gap_s} min={0} max={60} step={0.1} disabled={readOnly} onChange={(merge_gap_s)=>update({unified_temporal_profile:{...value.unified_temporal_profile,merge_gap_s}})}/>
        </div></div> : <>{Object.entries(value.temporal_profiles).map(([name, profile]) => <div className="temporal-profile" key={name}>
          <strong>{name}</strong>
          <div className="field-grid">
            <NumberField label={t('Evidence window (s)','证据窗口（秒）')} value={profile.entry_window_s} min={0.1} max={30} step={0.1} disabled={readOnly} onChange={(entry_window_s) => updateProfile(name, { entry_window_s })} />
            <NumberField label={t('Minimum positive frames','最少阳性帧数')} value={profile.min_positive_hits} min={2} max={20} step={1} disabled={readOnly} onChange={(min_positive_hits) => updateProfile(name, { min_positive_hits })} />
            <NumberField label={t('Minimum duration (s)','最短持续时间（秒）')} value={profile.min_event_duration_s} min={0} max={30} step={0.05} disabled={readOnly} onChange={(min_event_duration_s) => updateProfile(name, { min_event_duration_s })} />
            <NumberField label={t('Minimum time support','最小时间支持率')} value={profile.min_hit_ratio} min={0.01} max={1} step={0.05} disabled={readOnly} onChange={(min_hit_ratio) => updateProfile(name, { min_hit_ratio })} />
            <NumberField label={t('Release gap (s)','释放间隔（秒）')} value={profile.release_gap_s} min={0.05} max={30} step={0.05} disabled={readOnly} onChange={(release_gap_s) => updateProfile(name, { release_gap_s })} />
            <NumberField label={t('Same-class merge gap (s)','同类合并间隔（秒）')} value={profile.merge_gap_s} min={0} max={60} step={0.1} disabled={readOnly} onChange={(merge_gap_s) => updateProfile(name, { merge_gap_s })} />
          </div>
        </div>)}
        <div className="class-profile-grid">
          {labels.map((label) => <label key={label.code}><span>{label.code}</span><select value={value.class_temporal_profiles[label.code]} disabled={readOnly} onChange={(e) => update({ class_temporal_profiles: { ...value.class_temporal_profiles, [label.code]: e.target.value } })}>{Object.keys(value.temporal_profiles).map((profile) => <option value={profile} key={profile}>{profile}</option>)}</select></label>)}
        </div></>}
        <p className="drawer-warning">{t('Uncalibrated engineering defaults. Validate per class on held-out CCTV sequences before production use.','当前为未校准的工程默认值；投入生产前须使用独立 CCTV 序列逐类验证。')}</p>
      </section>
      <section>
        <h3>{t('Representative Frames','代表帧')}</h3>
        <div className="field-grid">
          <NumberField label={t('Frames per event','每事件代表帧')} value={value.representative_frames} min={1} max={6} step={1} disabled={readOnly} onChange={(representative_frames)=>update({representative_frames})}/>
          <NumberField label={t('Minimum separation (s)','最小时间间隔（秒）')} value={value.representative_min_separation_s} min={0} max={30} step={0.1} disabled={readOnly} onChange={(representative_min_separation_s)=>update({representative_min_separation_s})}/>
        </div>
      </section>
      <section>
        <h3>{t('Distance Vision Model','Distance 视觉模型')}</h3>
        <label className="switch-row"><span>{t('Read distance on confirmed event frames','仅在已确认事件帧读取距离')}</span><input type="checkbox" checked={value.distance_vlm.enabled} disabled={readOnly} onChange={(e) => update({ distance_vlm: { ...value.distance_vlm, enabled: e.target.checked } })} /></label>
        <label className="field"><span>{t('Recognition mode','识别模式')}</span><select value={value.distance_vlm.mode??'hybrid'} disabled={readOnly} onChange={(e)=>update({distance_vlm:{...value.distance_vlm,mode:e.target.value as Parameters['distance_vlm']['mode']}})}><option value="hybrid">{t('Hybrid OCR + VLM','OCR + VLM 混合')}</option><option value="vlm">VLM only</option><option value="ocr">OCR only</option></select></label>
        <label className="switch-row"><span>{t('Enable PP-OCRv6','启用 PP-OCRv6')}</span><input type="checkbox" checked={value.distance_vlm.ocr_enabled??true} disabled={readOnly||value.distance_vlm.mode==='vlm'} onChange={(e)=>update({distance_vlm:{...value.distance_vlm,ocr_enabled:e.target.checked}})}/></label>
        <div className="field-grid">
          <label className="field"><span>{t('OCR device','OCR 设备')}</span><select value={value.distance_vlm.ocr_device} disabled={readOnly} onChange={(e)=>update({distance_vlm:{...value.distance_vlm,ocr_device:e.target.value as 'gpu:0'|'cpu'}})}><option value="gpu:0">GPU 0</option><option value="cpu">CPU ({t('degraded','降级')})</option></select></label>
          <label className="field"><span>{t('OCR model','OCR 模型')}</span><input value={value.distance_vlm.ocr_model} readOnly /></label>
          <NumberField label={t('OCR batch','OCR 批量')} value={value.distance_vlm.ocr_batch_size} min={1} max={16} step={1} disabled={readOnly} onChange={(ocr_batch_size)=>update({distance_vlm:{...value.distance_vlm,ocr_batch_size}})}/>
          <NumberField label={t('OCR timeout (s)','OCR 超时（秒）')} value={value.distance_vlm.ocr_timeout_s} min={10} max={600} step={10} disabled={readOnly} onChange={(ocr_timeout_s)=>update({distance_vlm:{...value.distance_vlm,ocr_timeout_s}})}/>
        </div>
        <label className="switch-row"><span>{t('Allow explicit CPU fallback','允许明确的 CPU 降级')}</span><input type="checkbox" checked={value.distance_vlm.cpu_fallback} disabled={readOnly} onChange={(event)=>update({distance_vlm:{...value.distance_vlm,cpu_fallback:event.target.checked}})}/></label>
        <label className="field"><span>{t('Parsing profile','解析配置')}</span><select value={value.distance_vlm.profile} disabled={readOnly} onChange={(e) => update({ distance_vlm: { ...value.distance_vlm, profile: e.target.value as Parameters['distance_vlm']['profile'] } })}><option value="meters">{t('Decimal meters','十进制米')}</option><option value="chainage">{t('Chainage','桩号')}</option><option value="custom">{t('Custom regex','自定义正则')}</option></select></label>
        {value.distance_vlm.profile === 'custom' && <label className="field"><span>{t('Custom regex','自定义正则')}</span><input value={value.distance_vlm.custom_regex} disabled={readOnly} placeholder={'Distance:\\s*(?<distance>\\d+\\.\\d+)'} onChange={(e) => update({ distance_vlm: { ...value.distance_vlm, custom_regex: e.target.value } })} /></label>}
        <div className="field-grid">
          <NumberField label={t('Minimum OCR confidence','最低 OCR 置信度')} value={value.distance_vlm.ocr_min_confidence??0.7} min={0} max={1} step={0.01} disabled={readOnly} onChange={(ocr_min_confidence) => update({ distance_vlm: { ...value.distance_vlm, ocr_min_confidence } })} />
          <NumberField label={t('Minimum VLM confidence','最低 VLM 置信度')} value={value.distance_vlm.vlm_min_confidence??value.distance_vlm.min_confidence} min={0} max={1} step={0.01} disabled={readOnly} onChange={(vlm_min_confidence) => update({ distance_vlm: { ...value.distance_vlm, min_confidence:vlm_min_confidence, vlm_min_confidence } })} />
          <NumberField label={t('Cross-engine tolerance (m)','跨引擎容差（米）')} value={value.distance_vlm.cross_engine_tolerance_m??0.1} min={0.01} max={5} step={0.01} disabled={readOnly} onChange={(cross_engine_tolerance_m)=>update({distance_vlm:{...value.distance_vlm,cross_engine_tolerance_m}})}/>
          <NumberField label={t('Frames per event','每事件读取帧数')} value={value.distance_vlm.max_frames_per_event} min={1} max={6} step={1} disabled={readOnly} onChange={(max_frames_per_event) => update({ distance_vlm: { ...value.distance_vlm, max_frames_per_event } })} />
          <NumberField label={t('Attempts per frame','每帧尝试次数')} value={value.distance_vlm.attempts_per_frame} min={1} max={3} step={1} disabled={readOnly} onChange={(attempts_per_frame)=>update({distance_vlm:{...value.distance_vlm,attempts_per_frame}})}/>
          <NumberField label={t('Additional candidate frames','备用候选帧')} value={value.distance_vlm.additional_candidate_frames} min={0} max={5} step={1} disabled={readOnly} onChange={(additional_candidate_frames)=>update({distance_vlm:{...value.distance_vlm,additional_candidate_frames}})}/>
          <NumberField label={t('Consensus frames','共识帧数')} value={value.distance_vlm.min_consensus_frames} min={1} max={6} step={1} disabled={readOnly} onChange={(min_consensus_frames)=>update({distance_vlm:{...value.distance_vlm,min_consensus_frames}})}/>
          <NumberField label={t('Single-engine consensus frames','单引擎共识帧数')} value={value.distance_vlm.single_engine_consensus_frames} min={2} max={8} step={1} disabled={readOnly} onChange={(single_engine_consensus_frames)=>update({distance_vlm:{...value.distance_vlm,single_engine_consensus_frames}})}/>
          <NumberField label={t('Consensus tolerance (m)','共识容差（米）')} value={value.distance_vlm.consensus_tolerance_m} min={0.01} max={5} step={0.01} disabled={readOnly} onChange={(consensus_tolerance_m)=>update({distance_vlm:{...value.distance_vlm,consensus_tolerance_m}})}/>
          <NumberField label={t('Maximum crawler speed (m/s)','最大爬行器速度（米/秒）')} value={value.distance_vlm.max_crawler_speed_mps??3} min={0.1} max={20} step={0.1} disabled={readOnly} onChange={(max_crawler_speed_mps)=>update({distance_vlm:{...value.distance_vlm,max_crawler_speed_mps}})}/>
          <NumberField label={t('End anchor frames','末端锚点帧')} value={value.distance_vlm.end_anchor_frames} min={1} max={10} step={1} disabled={readOnly} onChange={(end_anchor_frames)=>update({distance_vlm:{...value.distance_vlm,end_anchor_frames}})}/>
        </div>
        <div className="variant-options"><strong>{t('Non-destructive OCR variants','非破坏性 OCR 变体')}</strong>{(['original','subtitle_roi','clahe','sharpen_upscale'] as const).map(variant=><label key={variant}><input type="checkbox" checked={imageVariants.includes(variant)} disabled={readOnly} onChange={(event)=>{const image_variants=event.target.checked?[...imageVariants,variant]:imageVariants.filter(item=>item!==variant);update({distance_vlm:{...value.distance_vlm,image_variants}})}}/>{variant}</label>)}</div>
        <label className="switch-row"><span>{t('Retry unknown distances','自动重试未知距离')}</span><input type="checkbox" checked={value.distance_vlm.retry_unknown} disabled={readOnly} onChange={(event)=>update({distance_vlm:{...value.distance_vlm,retry_unknown:event.target.checked}})}/></label>
        <p className="drawer-copy">{t('The model reads the earliest, peak, and latest confirmed defect frames only. It is not called on normal frames.','模型只读取已确认缺陷事件的起始、峰值和末端候选帧，不对正常帧调用。')}</p>
      </section>
      {guide?<ParameterGuide language={language} onClose={()=>setGuide(false)}/>:null}
    </aside>
  )
}
