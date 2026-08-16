import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Label, Parameters } from '../lib/types'
import { ParameterDrawer } from './ParameterDrawer'

afterEach(cleanup)

const codes=['AJ','BJ','BX','CJ','CK','CQ','CR','FS','FZ','JG','PL','QF','SG','SL','TJ','TL','ZW']
const labels:Label[]=codes.map((code,id)=>({id,code,name:`${code} defect`,category:id%2?'functional':'structural',description:''}))
const profile={entry_window_s:2,min_positive_hits:2,min_event_duration_s:.5,min_hit_ratio:.4,release_gap_s:1,merge_gap_s:1.5}
const parameters:Parameters={sampling_fps:2,batch_size:4,global_threshold:.5,enabled_classes:[...codes],class_thresholds:Object.fromEntries(codes.map(code=>[code,.5])),thresholds_calibrated:false,exit_delta:.1,high_confidence_gate:.85,temporal_profiles:{localized:profile,persistent:profile,intermittent:profile},class_temporal_profiles:Object.fromEntries(codes.map(code=>[code,'localized'])),temporal_mode:'class_profiles',unified_temporal_profile:profile,representative_frames:3,representative_min_separation_s:1,distance_vlm:{enabled:true,mode:'hybrid',ocr_enabled:true,profile:'meters',custom_regex:'',min_confidence:.6,ocr_min_confidence:.7,vlm_min_confidence:.6,cross_engine_tolerance_m:.1,max_frames_per_event:3,min_consensus_frames:2,consensus_tolerance_m:.2,end_anchor_frames:5,attempts_per_frame:3,additional_candidate_frames:2,retry_unknown:true,ocr_device:'gpu:0',ocr_model:'PP-OCRv6_medium',ocr_batch_size:4,ocr_timeout_s:120,cpu_fallback:true,single_engine_consensus_frames:3,max_crawler_speed_mps:3,image_variants:['original']},config_revision:1,performance:{classifier_batch_size:4,distance_batch_size:4,preprocessing_workers:4,prefetch_batches:2,automatic_oom_backoff:true,connection_retry_attempts:4},prompts:{classifier:'',distance:''},prompt_protocols:{classifier:'',distance:''},prompt_hashes:{},reporting:{language:'en',title:'Report',event_order:'review_priority',representative_frames:3,auto_export:true,sections:{}},review_experience:{clip_padding_s:2,default_playback_rate:1},classifier_contract_hash:''}

describe('ParameterDrawer',()=>{
  it('shows all 17 classes and synchronizes checkbox and numeric threshold inputs',()=>{
    const onChange=vi.fn()
    render(<ParameterDrawer open labels={labels} value={parameters} onChange={onChange} onClose={()=>undefined}/>)
    expect(screen.getAllByRole('checkbox').filter(node=>codes.some(code=>node.getAttribute('aria-label')?.includes(code))||node.parentElement?.textContent?.includes('defect')).length).toBeGreaterThanOrEqual(17)
    fireEvent.change(screen.getByLabelText('AJ threshold'),{target:{value:'0.73'}})
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({class_thresholds:expect.objectContaining({AJ:.73})}))
  })

  it('switches to one unified temporal profile',()=>{
    const onChange=vi.fn()
    render(<ParameterDrawer open labels={labels} value={parameters} onChange={onChange} onClose={()=>undefined}/>)
    fireEvent.click(screen.getByRole('button',{name:'Unified profile'}))
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({temporal_mode:'unified'}))
  })
})
