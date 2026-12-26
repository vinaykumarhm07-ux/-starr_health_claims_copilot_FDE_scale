import React, { useEffect, useState } from 'react'
import {
  LayoutDashboard,
  ClipboardList,
  History,
  BarChart3,
  ShieldCheck,
  Upload,
} from 'lucide-react'
import { api } from './api'
import DashboardView from './pages/DashboardView'
import QueueView from './pages/QueueView'
import ClaimDetailView from './pages/ClaimDetailView'
import AuditView from './pages/AuditView'
import EvalsView from './pages/EvalsView'
import UploadModal from './components/UploadModal'

export default function App() {
  const [view, setView] = useState('dashboard')
  const [selectedClaimId, setSelectedClaimId] = useState(null)
  const [dashboardData, setDashboardData] = useState(null)
  const [claims, setClaims] = useState([])
  const [showUpload, setShowUpload] = useState(false)

  const refreshAll = async () => {
    try {
      const [d, c] = await Promise.all([api.dashboard(), api.listClaims()])
      setDashboardData(d)
      setClaims(c.claims || [])
    } catch (err) {
      console.error('Failed to refresh data:', err)
    }
  }

  useEffect(() => {
    refreshAll()
    const timer = setInterval(refreshAll, 6000)
    return () => clearInterval(timer)
  }, [])

  const openClaim = (claimId) => {
    setSelectedClaimId(claimId)
    setView('detail')
  }

  const navItems = [
    { id: 'dashboard', label: 'Overview', icon: LayoutDashboard },
    { id: 'queue', label: 'Claims Queue', icon: ClipboardList, badge: claims.length },
    { id: 'audit', label: 'Audit Trail', icon: History },
    { id: 'evals', label: 'Evals & M7', icon: BarChart3 },
  ]

  return (
    <div className="flex min-h-screen bg-[#f4f6f9]">
      {/* Sidebar */}
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-slate-900 text-slate-100 md:flex">
        <div className="flex items-center gap-2.5 border-b border-slate-800 px-5 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-bold leading-tight tracking-tight text-white">Starr Copilot</div>
            <div className="text-[10px] font-medium text-slate-400">Claims Adjudication Desk</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {navItems.map((item) => {
            const Icon = item.icon
            const active = view === item.id || (view === 'detail' && item.id === 'queue')
            return (
              <button
                key={item.id}
                onClick={() => { setView(item.id); if (item.id !== 'detail') setSelectedClaimId(null) }}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-xs font-medium transition ${
                  active
                    ? 'bg-indigo-600 text-white shadow-xs'
                    : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                {item.badge > 0 && (
                  <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${active ? 'bg-indigo-500 text-white' : 'bg-slate-800 text-slate-300'}`}>
                    {item.badge}
                  </span>
                )}
              </button>
            )
          })}
        </nav>

        <div className="border-t border-slate-800 p-3">
          <button
            onClick={() => setShowUpload(true)}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-400"
          >
            <Upload className="h-3.5 w-3.5" /> Upload Claim
          </button>
          <div className="mt-3 rounded-lg bg-slate-800/80 p-2.5 text-[10px] text-slate-400">
            <div className="font-semibold text-slate-200">India Data Residency</div>
            <div className="mt-0.5">Local OCR + deterministic rules · v2026.1 / v2027.1</div>
          </div>
        </div>
      </aside>

      {/* Main content */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile header */}
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 md:hidden">
          <div className="flex items-center gap-2 font-bold text-slate-900">
            <ShieldCheck className="h-5 w-5 text-indigo-600" /> Starr Copilot
          </div>
          <div className="flex gap-2">
            {navItems.map((it) => (
              <button
                key={it.id}
                onClick={() => setView(it.id)}
                className={`rounded px-2 py-1 text-xs font-medium ${view === it.id ? 'bg-indigo-600 text-white' : 'bg-slate-100 text-slate-700'}`}
              >
                {it.label.split(' ')[0]}
              </button>
            ))}
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 p-5 md:p-6">
          {view === 'dashboard' && <DashboardView data={dashboardData} onNavigate={setView} />}
          {view === 'queue' && (
            <QueueView
              claims={claims}
              seedStatus={dashboardData?.seed_status}
              persistence={dashboardData?.persistence}
              onSelectClaim={openClaim}
              onRefresh={refreshAll}
              onOpenUpload={() => setShowUpload(true)}
            />
          )}
          {view === 'detail' && selectedClaimId && (
            <ClaimDetailView
              claimId={selectedClaimId}
              onBack={() => setView('queue')}
              onUpdated={refreshAll}
            />
          )}
          {view === 'audit' && <AuditView onSelectClaim={openClaim} />}
          {view === 'evals' && <EvalsView onSelectClaim={openClaim} />}
        </main>
      </div>

      {showUpload && (
        <UploadModal
          onClose={() => setShowUpload(false)}
          onUploaded={(res) => {
            refreshAll()
            if (res?.claim_id) openClaim(res.claim_id)
          }}
        />
      )}
    </div>
  )
}
