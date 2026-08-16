import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CategoryStatistics } from './CategoryStatistics'

afterEach(cleanup)
const statistics={effective_event_count:3,structural_event_count:2,functional_event_count:1,excluded_normal_count:1,categories:[
  {code:'AJ',name:'Lateral Branch Connection',category:'structural' as const,count:2,share:2/3,average_peak_probability:.7,maximum_peak_probability:.8},
  {code:'BJ',name:'Deformed Pipe (Ovality)',category:'functional' as const,count:1,share:1/3,average_peak_probability:.6,maximum_peak_probability:.6},
  {code:'BX',name:'Pipe Deformation by Compression',category:'structural' as const,count:0,share:0,average_peak_probability:0,maximum_peak_probability:0},
]}

describe('CategoryStatistics',()=>{
  it('uses direct labels and applies a category filter',()=>{const onSelect=vi.fn();render(<CategoryStatistics statistics={statistics} enabledClasses={['AJ','BJ','BX']} selectedCode={null} language="en" onSelect={onSelect}/>);expect(screen.getByText('Lateral Branch Connection')).toBeTruthy();expect(screen.queryByText('Pipe Deformation by Compression')).toBeNull();fireEvent.click(screen.getByRole('button',{name:/AJ/}));expect(onSelect).toHaveBeenCalledWith('AJ')})
  it('reveals enabled zero-result categories',()=>{render(<CategoryStatistics statistics={statistics} enabledClasses={['AJ','BJ','BX']} selectedCode={null} language="en" onSelect={()=>undefined}/>);fireEvent.click(screen.getByText('Show enabled zero-result classes'));expect(screen.getByText('Pipe Deformation by Compression')).toBeTruthy()})
})
