import { Activity, BookOpen, FileBarChart, ListVideo, Settings, Upload, Waves } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import type { ReactNode } from 'react'
import type { SystemSettings } from '../lib/types'

export function AppShell({ children, onUpload, onManual, onDeveloper, onAnalysisHome, branding, language }: { children: ReactNode; onUpload: () => void; onManual: () => void; onDeveloper: () => void; onAnalysisHome: () => void; branding: SystemSettings['branding']; language:'en'|'zh' }) {
  const navigation = [
    { to: '/', label: language==='zh'?'分析':'Analysis', icon: Activity },
    { to: '/jobs', label: language==='zh'?'任务':'Jobs', icon: ListVideo },
    { to: '/reports', label: language==='zh'?'报告':'Reports', icon: FileBarChart },
    { to: '/settings', label: language==='zh'?'设置':'Settings', icon: Settings },
  ]
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button className="brand" onClick={onDeveloper} title={language==='zh'?'查看开发者与版权信息':'View developer and copyright information'} aria-label={`${branding.app_name} ${branding.version}`}>
          <span className="brand-mark">{branding.logo_data_url ? <img src={branding.logo_data_url} alt="" /> : <Waves size={21} />}</span>
          <span className="brand-copy"><strong>{branding.app_name}</strong><small>v{branding.version}</small></span>
        </button>
        <nav aria-label="Primary navigation">
          {navigation.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === '/'} onClick={to==='/'?(event)=>{event.preventDefault();onAnalysisHome()}:undefined} className={({ isActive }) => isActive ? 'nav-item active' : 'nav-item'}>
              <Icon size={18} strokeWidth={1.8} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <button className="sidebar-upload" onClick={onUpload}><Upload size={17} /> {language==='zh'?'上传视频':'Upload Video'}</button>
        <button className="sidebar-manual" onClick={onManual}><BookOpen size={15}/><span>{language==='zh'?'用户手册':'User Manual'}</span></button>
        <div className="sidebar-foot"><span className="status-dot" /> {language==='zh'?'本地工作区':'Local Workspace'}</div>
      </aside>
      <main className="main-surface">{children}</main>
    </div>
  )
}
