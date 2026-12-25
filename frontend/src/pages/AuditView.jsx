import React, { useEffect, useState } from 'react'
import { History, RefreshCw } from 'lucide-react'
import { api } from '../api'

export default function AuditView({ onSelectClaim }) {
  const [events, setEvents] = useState([])
  const [loading, setLoading] = useState(true)

  const load = async () => {
    setLoading(true)
    try {
      const res = await api.listAudit()
      setEvents(res.events || [])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">Immutable Audit Trail</h1>
          <p className="text-sm text-slate-500">Every automated adjudication, network update, officer override, and SOAP core sync.</p>
        </div>
        <button
          onClick={load}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3 text-left">Timestamp (UTC)</th>
                <th className="px-4 py-3 text-left">Claim</th>
                <th className="px-4 py-3 text-left">Event</th>
                <th className="px-4 py-3 text-left">Actor</th>
                <th className="px-4 py-3 text-left">Summary / Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr><td colSpan={5} className="px-4 py-8 text-center text-slate-400">Loading audit events...</td></tr>
              ) : events.length === 0 ? (
                <tr><td colSpan={5} className="px-4 py-8 text-center text-slate-400">No audit events recorded yet.</td></tr>
              ) : (
                events.map((ev) => (
                  <tr key={ev.id} className="hover:bg-slate-50">
                    <td className="whitespace-nowrap px-4 py-2.5 font-mono text-[11px] text-slate-500">
                      {(ev.created_at || '').replace('T', ' ').slice(0, 19)}
                    </td>
                    <td className="px-4 py-2.5">
                      {ev.claim_id ? (
                        <button onClick={() => onSelectClaim(ev.claim_id)} className="font-mono font-semibold text-indigo-700 hover:underline">
                          {ev.claim_id}
                        </button>
                      ) : '—'}
                    </td>
                    <td className="px-4 py-2.5">
                      <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                        ev.role === 'officer'
                          ? 'bg-violet-50 text-violet-700 ring-1 ring-violet-600/20'
                          : 'bg-slate-100 text-slate-700'
                      }`}>
                        <History className="h-2.5 w-2.5" /> {ev.event_type}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{ev.actor}</td>
                    <td className="px-4 py-2.5 text-slate-800">
                      <div>{ev.summary}</div>
                      {ev.reason && <div className="mt-0.5 text-[11px] text-slate-500">Reason: {ev.reason}</div>}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
