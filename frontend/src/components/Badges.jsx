import React from 'react'

export function formatINR(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '₹0'
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(Number(value))
}

const DECISION_STYLES = {
  approve: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  partial: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  reject: 'bg-rose-50 text-rose-700 ring-rose-600/20',
  query: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20',
}

export function DecisionBadge({ decision }) {
  const key = (decision || '').toLowerCase()
  const cls = DECISION_STYLES[key] || 'bg-slate-100 text-slate-600 ring-slate-500/20'
  return (
    <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-semibold uppercase tracking-wide ring-1 ring-inset ${cls}`}>
      {key || 'pending'}
    </span>
  )
}

export function ClaimTypeBadge({ claimType }) {
  const isDC = claimType === 'daycare'
  return (
    <span
      className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${
        isDC
          ? 'bg-sky-50 text-sky-700 ring-sky-600/20'
          : 'bg-slate-100 text-slate-600 ring-slate-500/15'
      }`}
    >
      {isDC ? 'Day-care' : 'Inpatient'}
    </span>
  )
}

export function RulesVersionBadge({ version }) {
  const is27 = version === 'v2027.1'
  return (
    <span
      className={`inline-flex items-center rounded-md px-1.5 py-0.5 font-mono text-[11px] font-medium ring-1 ring-inset ${
        is27
          ? 'bg-violet-50 text-violet-700 ring-violet-600/20'
          : 'bg-slate-100 text-slate-600 ring-slate-400/25'
      }`}
    >
      {version || 'v2026.1'}
    </span>
  )
}

const PAGE_TYPE_STYLES = {
  bill: 'bg-blue-50 text-blue-700 ring-blue-600/20',
  discharge: 'bg-teal-50 text-teal-700 ring-teal-600/20',
  prescription: 'bg-purple-50 text-purple-700 ring-purple-600/20',
  id: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  lab: 'bg-cyan-50 text-cyan-700 ring-cyan-600/20',
  other: 'bg-slate-100 text-slate-600 ring-slate-500/20',
}

export function PageTypeBadge({ type }) {
  const cls = PAGE_TYPE_STYLES[type] || PAGE_TYPE_STYLES.other
  return (
    <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ring-1 ring-inset ${cls}`}>
      {type || 'other'}
    </span>
  )
}

export function StatusPill({ status, progress }) {
  if (status === 'ready') {
    return <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700"><span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />Ready</span>
  }
  if (status === 'failed') {
    return <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-700"><span className="h-1.5 w-1.5 rounded-full bg-rose-500" />Failed</span>
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-700">
      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-blue-500" />
      {status === 'processing' ? `Processing ${progress || 0}%` : 'Queued'}
    </span>
  )
}
