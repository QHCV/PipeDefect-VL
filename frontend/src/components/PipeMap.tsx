import { Minus, Plus, TriangleAlert } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import type { Event, Frame, PipeMapLayout } from '../lib/types'

type Props={events:Event[];frames:Frame[];selectedId:string|null;endDistance:number|null;layout?:PipeMapLayout;language?:'en'|'zh';onSelect:(event:Event)=>void;onEditEndDistance?:()=>void}

function fallbackLayout(events:Event[],frames:Frame[],endDistance:number|null):PipeMapLayout {
  const bucketWidth=Math.max((endDistance??100)/80,.2)
  const grouped=new Map<string,Event[]>(); const unpositioned:string[]=[]; const conflicts:string[]=[]
  for(const event of events){
    const position=event.location_distance_m??event.start_distance_m
    if(position===null||endDistance===null){unpositioned.push(event.id);continue}
    if(position<0||position>endDistance){conflicts.push(event.id);continue}
    const key=`${event.category}-${Math.round(position/bucketWidth)}`
    grouped.set(key,[...(grouped.get(key)??[]),event])
  }
  const clusters=[...grouped.entries()].map(([id,items])=>{
    const ordered=[...items].sort((a,b)=>b.peak_probability-a.peak_probability||a.start_time_s-b.start_time_s)
    return {id,category:ordered[0].category,distance_m:items.reduce((sum,item)=>sum+(item.location_distance_m??item.start_distance_m??0),0)/items.length,primary_label_code:ordered[0].label_code,count:items.length,event_ids:ordered.map(item=>item.id),items:ordered.map(item=>({id:item.id,label_code:item.label_code,label_name:item.label_name,category:item.category,distance_m:item.location_distance_m??item.start_distance_m??0,start_time_s:item.start_time_s,peak_probability:item.peak_probability}))}
  })
  const reverse_segments:Array<{from_m:number;to_m:number}>=[]
  for(let index=1;index<frames.length;index+=1){const from=frames[index-1].distance_m,to=frames[index].distance_m;if(from!==null&&to!==null&&to<from&&(endDistance===null||from<=endDistance))reverse_segments.push({from_m:from,to_m:to})}
  return {scene_version:2,axis_start_m:0,axis_end_m:endDistance,ticks_m:endDistance===null?[0]:Array.from({length:11},(_,index)=>endDistance*index/10),clusters,unpositioned_event_ids:unpositioned,conflict_event_ids:conflicts,reverse_segments,pipe:{open_ends:true,body_y:.5,body_height:.24,tick_lane:'center'},lanes:{structural:'above',functional:'below'}}
}

export function PipeMap({events,frames,selectedId,endDistance,layout,language='en',onSelect,onEditEndDistance}:Props){
  const zh=language==='zh'; const [zoom,setZoom]=useState(1); const [height,setHeight]=useState(390); const [expanded,setExpanded]=useState<string|null>(null)
  const resizeStart=useRef<{y:number;height:number}|null>(null); const panStart=useRef<{x:number;scrollLeft:number}|null>(null); const scrollRef=useRef<HTMLDivElement|null>(null)
  const map=useMemo(()=>layout??fallbackLayout(events,frames,endDistance),[layout,events,frames,endDistance])
  const eventById=useMemo(()=>new Map(events.map(event=>[event.id,event])),[events])
  const axisEnd=map.axis_end_m??1; const xFor=(distance:number)=>100+(Math.max(0,Math.min(distance,axisEnd))/Math.max(axisEnd,.001))*900
  const unknown=map.unpositioned_event_ids.map(id=>eventById.get(id)).filter(Boolean) as Event[]
  const openCluster=map.clusters.find(cluster=>cluster.id===expanded)
  const zoomBy=(delta:number)=>setZoom(value=>Math.max(1,Math.min(4,Number((value+delta).toFixed(2)))))

  return <section className="pipe-map panel" aria-label={zh?'虚拟管道缺陷图':'Virtual pipe defect map'}>
    <div className="panel-heading"><div><h2>{zh?'距起点距离':'Distance from Start'}</h2><p>{map.axis_end_m===null?(zh?'终点距离需要审核':'End distance needs review'):`0.0 m — ${map.axis_end_m.toFixed(1)} m`}</p></div><div className="map-actions"><div className="map-legend"><span><i className="structural"/>{zh?'结构性':'Structural'}</span><span><i className="functional"/>{zh?'功能性':'Functional'}</span><span><i className="reverse"/>{zh?'反向行程':'Reverse pass'}</span></div><button className="icon-button" onClick={()=>zoomBy(-.25)} disabled={zoom<=1} aria-label={zh?'缩小':'Zoom out'}><Minus/></button><output className="map-zoom-value">{Math.round(zoom*100)}%</output><button className="icon-button" onClick={()=>zoomBy(.25)} disabled={zoom>=4} aria-label={zh?'放大':'Zoom in'}><Plus/></button></div></div>
    {map.axis_end_m===null?<div className="distance-review-banner"><TriangleAlert/><span>{zh?'末帧没有形成可靠距离共识。确认人工权威值后才显示完整距离轴。':'No reliable end-frame consensus. Confirm an authoritative value before the full distance axis is shown.'}</span>{onEditEndDistance?<button className="text-button" onClick={onEditEndDistance}>{zh?'设置终点距离':'Set end distance'}</button>:null}</div>:null}
    <div ref={scrollRef} className="pipe-scroll" onWheel={event=>{if(!event.ctrlKey&&!event.metaKey)return;event.preventDefault();zoomBy(event.deltaY<0?.2:-.2)}} onPointerDown={event=>{if(event.button!==0)return;panStart.current={x:event.clientX,scrollLeft:event.currentTarget.scrollLeft};event.currentTarget.setPointerCapture(event.pointerId)}} onPointerMove={event=>{if(panStart.current)event.currentTarget.scrollLeft=panStart.current.scrollLeft-(event.clientX-panStart.current.x)}} onPointerUp={()=>{panStart.current=null}} onPointerCancel={()=>{panStart.current=null}}>
      <div className="pipe-canvas" style={{minWidth:`${1100*zoom}px`,height:`${height}px`}}>
        <svg viewBox="0 0 1100 300" role="img" aria-label={zh?'管道距离刻度与缺陷位置':'Pipe distance scale and defect locations'}>
          <defs><linearGradient id="pipe-shell" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="var(--pipe-highlight)"/><stop offset=".48" stopColor="var(--pipe-fill)"/><stop offset="1" stopColor="var(--pipe-shadow)"/></linearGradient></defs>
          <text x="28" y="70" className="map-lane-label">{zh?'结构缺陷':'STRUCTURAL'}</text><text x="28" y="244" className="map-lane-label">{zh?'功能缺陷':'FUNCTIONAL'}</text>
          <rect x="96" y="116" width="908" height="72" fill="url(#pipe-shell)" className="pipe-body open-ended"/>
          <line x1="96" y1="116" x2="1004" y2="116" className="pipe-wall"/>
          <line x1="96" y1="188" x2="1004" y2="188" className="pipe-wall"/>
          <line x1="96" y1="123" x2="1004" y2="123" className="pipe-inner-wall"/>
          <line x1="96" y1="181" x2="1004" y2="181" className="pipe-inner-wall"/>
          <line x1="116" y1="152" x2="984" y2="152" className="pipe-centerline"/>
          {map.ticks_m.map((tick,index)=>{const x=xFor(tick);return <g key={`${tick}-${index}`}><line x1={x} y1="136" x2={x} y2="168" className="map-tick"/><text x={x} y="157" textAnchor="middle" className="map-tick-label">{tick.toFixed(index===0?0:1)} m</text></g>})}
          {map.reverse_segments.filter((_,index)=>index%Math.max(1,Math.floor(map.reverse_segments.length/14))===0).map((segment,index)=><line key={index} x1={xFor(segment.from_m)} y1="174" x2={xFor(segment.to_m)} y2="174" className="reverse-path"/>)}
          {map.clusters.map(cluster=>{const x=xFor(cluster.distance_m);const structural=cluster.category==='structural';const y=structural?68:238;const selected=cluster.event_ids.includes(selectedId??'');const activate=()=>{const selectedEvent=eventById.get(cluster.event_ids[0]);if(selectedEvent)onSelect(selectedEvent);if(cluster.count>1)setExpanded(current=>current===cluster.id?null:cluster.id);else setExpanded(null)};return <g key={cluster.id} className={`pipe-marker ${selected?'selected':''}`} role="button" tabIndex={0} aria-label={`${cluster.primary_label_code}${cluster.count>1?` times ${cluster.count}`:''} at ${cluster.distance_m.toFixed(2)} metres`} onClick={activate} onKeyDown={event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();activate()}}}>
            <line x1={x} y1={structural?y+17:188} x2={x} y2={structural?116:y-17} className={cluster.category}/><circle cx={x} cy={y} r={selected?18:16} className={cluster.category}/><text x={x} y={y+4} textAnchor="middle" className="marker-code">{cluster.primary_label_code}</text>{cluster.count>1?<g className="count-badge"><rect x={x+11} y={y-27} width="34" height="17" rx="8"/><text x={x+28} y={y-15} textAnchor="middle">×{cluster.count}</text></g>:null}
          </g>})}
          <text x="550" y="205" textAnchor="middle" className="pipe-axis-caption">{zh?'管线距离（米）':'PIPE DISTANCE (METRES)'}</text>
        </svg>
      </div>
    </div>
    {openCluster?<div className="cluster-popover" role="dialog" aria-label={zh?'重叠事件':'Overlapping events'}><strong>{openCluster.count} {zh?'个重叠显示事件':'overlapping display events'} · {openCluster.distance_m.toFixed(2)} m</strong><div>{openCluster.items.map(item=><button key={item.id} onClick={()=>{const selectedEvent=eventById.get(item.id);if(selectedEvent)onSelect(selectedEvent);setExpanded(null)}}><b>{item.label_code}</b><span>{item.label_name}</span><output>{(item.peak_probability*100).toFixed(1)}%</output></button>)}</div><button className="text-button" onClick={()=>setExpanded(null)}>{zh?'关闭':'Close'}</button></div>:null}
    <div className="map-resize-handle" role="separator" tabIndex={0} aria-orientation="horizontal" aria-label={zh?'拖动调整可视化高度':'Drag to resize map height'} onPointerDown={event=>{resizeStart.current={y:event.clientY,height};event.currentTarget.setPointerCapture(event.pointerId)}} onPointerMove={event=>{if(resizeStart.current)setHeight(Math.max(300,Math.min(680,resizeStart.current.height+event.clientY-resizeStart.current.y)))}} onPointerUp={()=>{resizeStart.current=null}} onKeyDown={event=>{if(event.key==='ArrowUp')setHeight(value=>Math.max(300,value-20));if(event.key==='ArrowDown')setHeight(value=>Math.min(680,value+20))}}><span>{zh?'拖动调整高度 · 拖动画布平移 · Ctrl + 滚轮缩放':'Drag to resize · drag canvas to pan · Ctrl + wheel to zoom'}</span></div>
    {map.conflict_event_ids.length?<div className="map-conflicts"><TriangleAlert/>{zh?`${map.conflict_event_ids.length} 个距离读数与末端锚点冲突。`:`${map.conflict_event_ids.length} readings conflict with the end anchor.`}</div>:null}
    <div className="unpositioned-events"><strong>{zh?'未定位事件':'Unpositioned events'} <b>{unknown.length}</b></strong>{unknown.length?<div>{unknown.map(event=><button key={event.id} className={event.id===selectedId?'selected':''} onClick={()=>onSelect(event)}>{event.label_code}</button>)}</div>:<span>{zh?'所有事件均已定位':'All events are positioned'}</span>}</div>
  </section>
}
