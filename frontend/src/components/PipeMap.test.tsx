import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Event } from '../lib/types'
import { PipeMap } from './PipeMap'

afterEach(cleanup)

const event = (id:string, distance:number|null):Event => ({ id, label_code:'PL', label_name:'Pipe Fracture / Crack', category:'structural', start_time_s:1, end_time_s:2, start_distance_m:distance, end_distance_m:distance, peak_probability:.72, temporal_profile:'transient', observation_ids:[], representative_frame_ids:[], distance_frame_ids:[], distance_confidence:distance===null?null:.9, distance_readings:[], description:'', visual_evidence:'', notes:'', reviewed:false, distance_status:distance===null?'unknown':'confirmed', review_priority_score:40, review_priority:'medium', review_reasons:['Distance needs review'] })

describe('PipeMap', () => {
  it('uses a zero-to-end axis and keeps unknown events outside the pipe', () => {
    render(<PipeMap events={[event('a',47.1),event('b',null)]} frames={[]} selectedId={null} endDistance={94.2} onSelect={()=>undefined}/>)
    expect(screen.getByText('0.0 m — 94.2 m')).toBeInTheDocument()
    expect(screen.getByText('Unpositioned events')).toBeInTheDocument()
    expect(screen.getByRole('button',{name:'PL'})).toBeInTheDocument()
  })

  it('supports keyboard event selection', () => {
    const onSelect=vi.fn(); render(<PipeMap events={[event('a',10)]} frames={[]} selectedId={null} endDistance={20} onSelect={onSelect}/>)
    fireEvent.keyDown(screen.getByRole('button',{name:/PL at 10.00 metres/}),{key:'Enter'})
    expect(onSelect).toHaveBeenCalledOnce()
  })

  it('supports accessible height resizing and ctrl-wheel zoom', () => {
    render(<PipeMap events={[event('a',10)]} frames={[]} selectedId={null} endDistance={20} onSelect={()=>undefined}/>)
    const resize=screen.getByRole('separator',{name:/resize map height/})
    fireEvent.keyDown(resize,{key:'ArrowDown'})
    const canvas=screen.getByRole('img',{name:/pipe distance scale/i}).parentElement
    expect(canvas).toHaveStyle({height:'410px'})
    const scroll=canvas?.parentElement as HTMLElement
    fireEvent.wheel(scroll,{ctrlKey:true,deltaY:-100})
    expect(canvas).toHaveStyle({minWidth:'1320px'})
  })

  it('keeps the primary defect code visible and renders count as an independent badge', () => {
    const second={...event('b',10.01),label_code:'CK',label_name:'Joint Misalignment (Lateral)',peak_probability:.6}
    render(<PipeMap events={[event('a',10),second]} frames={[]} selectedId={null} endDistance={20} onSelect={()=>undefined}/>)
    expect(screen.getByText('PL')).toBeInTheDocument()
    expect(screen.getByText('×2')).toBeInTheDocument()
    expect(screen.queryByText(/^2$/)).not.toBeInTheDocument()
  })

  it('selects and seeks through the primary event when a cluster is activated', () => {
    const onSelect=vi.fn()
    const second={...event('b',10.01),label_code:'CK',label_name:'Joint Misalignment (Lateral)',peak_probability:.6}
    render(<PipeMap events={[event('a',10),second]} frames={[]} selectedId={null} endDistance={20} onSelect={onSelect}/>)
    fireEvent.click(screen.getByRole('button',{name:/PL times 2 at 10.00 metres/}))
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({id:'a'}))
    expect(screen.getByRole('dialog',{name:'Overlapping events'})).toBeInTheDocument()
  })
})
