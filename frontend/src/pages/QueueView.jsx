import React, { useState } from 'react'
import { Search, Upload, AlertTriangle, RefreshCw, Database } from 'lucide-react'
import { api } from '../api'
import {
  DecisionBadge,
  ClaimTypeBadge,
  RulesVersionBadge,
  StatusPill,
  formatINR,
} from '../components/Badges'

export default function QueueView({ claims, onSelectClaim, onRefresh, onOpenUpload }) {
  const [search, setSearch] = useState('')
  const [decisionFilter, setDecisionFilter] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [fraudOnly, setFraudOnly] = useState(false)
  const [seeding, setSeeding] = useState(false)

  const STATUS_RANK = { ready: 0, processing: 1, queued: 2, failed: 3 }

  const filtered = (claims || [])
    .filter((c) => {
      if (decisionFilter && c.decision !== decisionFilter) return false
      if (typeFilter && c.claim_type !== typeFilter) return false
      if (fraudOnly && !(c.fraud_flags && c.fraud_flags.length > 0)) return false
      if (search) {
        const q = search.toLowerCase()
        const hit =
          (c.claim_id || '').toLowerCase().includes(q) ||
          (c.patient_name || '').toLowerCase().includes(q) ||
          (c.policy_number || '').toLowerCase().includes(q) ||
          (c.diagnosis || '').toLowerCase().includes(q)
        if (!hit) return false
      }
      return true
    })
    .sort((a, b) => {
      const ra = STATUS_RANK[a.status] ?? 4
      const rb = STATUS_RANK[b.status] ?? 4
      if (ra !== rb) return ra - rb
      return String(a.claim_id || '').localeCompare(String(b.claim_id || ''))
    })

  const handleSeed = async () => {
    setSeeding(true)
    try {
      await api.seedClaims(10)
      onRefresh?.()
    } catch (err) {
      alert(err.message)
    } finally {
      setSeeding(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">Claims Queue</h1>
          <p className="text-sm text-slate-500">{filtered.length} of {claims.length} claims shown</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
          <button
            onClick={handleSeed}
            disabled={seeding}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <Database className="h-3.5 w-3.5" /> {seeding ? 'Seeding...' : 'Load Sample Batch'}
          </button>
          <button
            onClick={onOpenUpload}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700"
          >
            <Upload className="h-3.5 w-3.5" /> Upload Claim
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-xs">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search claim ID, patient, policy, diagnosis..."
            className="w-full rounded-lg border border-slate-200 bg-slate-50 py-2 pl-9 pr-3 text-xs outline-none focus:border-indigo-500 focus:bg-white focus:ring-2 focus:ring-indigo-100"
          />
        </div>
        <select
          value={decisionFilter}
          onChange={(e) => setDecisionFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 outline-none focus:border-indigo-500"
        >
          <option value="">All decisions</option>
          <option value="approve">Approve</option>
          <option value="partial">Partial</option>
          <option value="query">Query</option>
          <option value="reject">Reject</option>
        </select>
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 outline-none focus:border-indigo-500"
        >
          <option value="">All types</option>
          <option value="inpatient">Inpatient</option>
          <option value="daycare">Day-care</option>
        </select>
        <button
          onClick={() => setFraudOnly((v) => !v)}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition ${
            fraudOnly
              ? 'border-rose-300 bg-rose-50 text-rose-700'
              : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
          }`}
        >
          <AlertTriangle className="h-3.5 w-3.5" /> Fraud flags only
        </button>
      </div>

      {/* Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3">Claim / Policy</th>
                <th className="px-4 py-3">Patient & Diagnosis</th>
                <th className="px-4 py-3">Type / Rules</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Billed</th>
                <th className="px-4 py-3 text-right">Payable</th>
                <th className="px-4 py-3">Decision</th>
                <th className="px-4 py-3">Signals</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-sm text-slate-500">
                    No claims match your filters. Upload a claim or click &ldquo;Load Sample Batch&rdquo;.
                  </td>
                </tr>
              ) : (
                filtered.map((c) => (
                  <tr
                    key={c.claim_id}
                    onClick={() => onSelectClaim(c.claim_id)}
                    className="cursor-pointer transition hover:bg-indigo-50/40"
                  >
                    <td className="px-4 py-3">
                      <div className="font-mono font-semibold text-indigo-700">{c.claim_id}</div>
                      <div className="font-mono text-[11px] text-slate-500">{c.policy_number || '—'}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-900">{c.patient_name || '—'}</div>
                      <div className="text-[11px] text-slate-500">
                        {c.diagnosis || c.current_step}
                        {c.admission_date ? ` · ${c.admission_date}` : ''}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-col items-start gap-1">
                        {c.claim_type ? <ClaimTypeBadge claimType={c.claim_type} /> : <span className="text-slate-400">—</span>}
                        {c.rules_version && <RulesVersionBadge version={c.rules_version} />}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <StatusPill status={c.status} progress={c.progress} />
                      {c.soap_status && (
                        <div className="mt-1 font-mono text-[10px] text-emerald-700">SOAP: {c.soap_status}</div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-slate-600">
                      {c.total_billed != null ? formatINR(c.total_billed) : '—'}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-semibold tabular-nums text-slate-900">
                      {c.payable_amount != null ? formatINR(c.payable_amount) : '—'}
                      {c.overridden && <div className="font-sans text-[10px] font-medium text-violet-600">Overridden</div>}
                    </td>
                    <td className="px-4 py-3">
                      <DecisionBadge decision={c.decision} />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1">
                        {(c.fraud_flags || []).map((ff) => (
                          <span
                            key={ff.code}
                            className="inline-flex items-center gap-1 rounded bg-rose-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-rose-700 ring-1 ring-inset ring-rose-600/20"
                          >
                            {ff.code}
                          </span>
                        ))}
                        {c.network === false && (
                          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-700 ring-1 ring-inset ring-amber-600/20">
                            non-net
                          </span>
                        )}
                        {(!c.fraud_flags || c.fraud_flags.length === 0) && c.network !== false && (
                          <span className="text-[11px] text-slate-400">Clean</span>
                        )}
                      </div>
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
