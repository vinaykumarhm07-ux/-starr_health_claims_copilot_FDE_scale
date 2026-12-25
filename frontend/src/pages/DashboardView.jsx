import React from 'react'
import {
  Clock,
  ShieldAlert,
  CheckCircle2,
  FileStack,
  Server,
  Globe2,
  GitBranch,
  TrendingDown,
  ArrowRight,
  IndianRupee,
} from 'lucide-react'
import { formatINR } from '../components/Badges'

export default function DashboardView({ data, onNavigate }) {
  const m = data?.metrics || {}
  const soap = data?.soap || {}
  const evalM = data?.latest_eval?.metrics || null
  const byDec = m.by_decision || {}
  const total = m.total_claims || 0
  const byType = m.by_claim_type || {}
  const byVer = m.by_rules_version || {}

  const decisionBar = [
    { key: 'approve', label: 'Approve', color: 'bg-emerald-500', count: byDec.approve || 0 },
    { key: 'partial', label: 'Partial', color: 'bg-amber-500', count: byDec.partial || 0 },
    { key: 'query', label: 'Query (Officer Review)', color: 'bg-indigo-500', count: byDec.query || 0 },
    { key: 'reject', label: 'Reject', color: 'bg-rose-500', count: byDec.reject || 0 },
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">Operations & Turnaround Overview</h1>
          <p className="mt-1 text-sm text-slate-500">
            Starr Health Claims Copilot · Target: cut 4-day turnaround to under 2 hours with full clause traceability.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-700">
            <Globe2 className="h-3.5 w-3.5" />
            Residency: {data?.data_residency || 'ap-south-1 (India)'}
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-violet-200 bg-violet-50 px-3 py-1.5 text-xs font-medium text-violet-700">
            <GitBranch className="h-3.5 w-3.5" />
            Rules: v2026.1 / v2027.1 (1 Jan 2027)
          </span>
        </div>
      </div>

      {/* KPI Row */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Processed Claims"
          value={total}
          sub={`${m.by_status?.ready || 0} ready · ${(m.by_status?.queued || 0) + (m.by_status?.processing || 0)} active`}
          icon={FileStack}
          tone="slate"
        />
        <KpiCard
          title="Copilot Processing Time"
          value={m.avg_processing_sec ? `${m.avg_processing_sec}s` : '—'}
          sub="vs 4.0 days manual baseline"
          icon={Clock}
          tone="emerald"
        />
        <KpiCard
          title="Fraud Signals Caught"
          value={m.fraud_flagged_claims || 0}
          sub={`${m.overridden_claims || 0} officer overrides logged`}
          icon={ShieldAlert}
          tone="indigo"
        />
        <KpiCard
          title="Total Approved Payable"
          value={formatINR(m.total_payable_inr || 0)}
          sub={`of ${formatINR(m.total_billed_inr || 0)} billed`}
          icon={IndianRupee}
          tone="amber"
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Decision distribution */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-2">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Adjudication Breakdown</h2>
              <p className="text-xs text-slate-500">Live decisions across queued and evaluated claims</p>
            </div>
            <button
              onClick={() => onNavigate('queue')}
              className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              Open queue <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="mb-4 flex h-3 w-full overflow-hidden rounded-full bg-slate-100">
            {total > 0 &&
              decisionBar.map((d) =>
                d.count > 0 ? (
                  <div
                    key={d.key}
                    className={`${d.color} transition-all`}
                    style={{ width: `${(d.count / total) * 100}%` }}
                    title={`${d.label}: ${d.count}`}
                  />
                ) : null,
              )}
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {decisionBar.map((d) => (
              <div key={d.key} className="rounded-lg border border-slate-100 bg-slate-50/70 p-3">
                <div className="flex items-center gap-2 text-xs font-medium text-slate-600">
                  <span className={`h-2 w-2 rounded-full ${d.color}`} />
                  {d.label}
                </div>
                <div className="mt-1.5 text-lg font-bold tabular-nums text-slate-900">{d.count}</div>
                <div className="text-[11px] text-slate-500">
                  {total > 0 ? `${Math.round((d.count / total) * 100)}%` : '0%'} of queue
                </div>
              </div>
            ))}
          </div>

          <div className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 text-xs">
            <div className="flex items-center justify-between rounded-lg bg-sky-50/60 px-3 py-2">
              <span className="text-slate-600">Claim types</span>
              <span className="font-semibold text-slate-900 tabular-nums">
                {byType.inpatient || 0} inpatient · {byType.daycare || 0} day-care
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-violet-50/60 px-3 py-2">
              <span className="text-slate-600">Rules version split</span>
              <span className="font-mono font-semibold text-slate-900">
                {byVer['v2026.1'] || 0} v26 · {byVer['v2027.1'] || 0} v27
              </span>
            </div>
          </div>
        </div>

        {/* Core & Eval Status */}
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="mb-3 flex items-center gap-2">
              <Server className="h-4 w-4 text-indigo-600" />
              <h2 className="text-sm font-semibold text-slate-900">Legacy SOAP Core Adapter</h2>
            </div>
            <dl className="space-y-2 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Endpoint</dt>
                <dd className="max-w-[180px] truncate font-mono text-slate-700" title={soap.endpoint}>
                  /core (SOAP 1.1)
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Session</dt>
                <dd className={`font-medium ${soap.has_active_session ? 'text-emerald-600' : 'text-slate-600'}`}>
                  {soap.has_active_session ? `Active (${soap.calls_on_current_session || 0}/22 calls)` : 'Lazy (login on demand)'}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Policies cached</dt>
                <dd className="font-semibold tabular-nums text-slate-900">{soap.cached_policies || 0}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Total calls / retries</dt>
                <dd className="font-mono text-slate-700">
                  {soap.total_calls || 0} / {soap.retries || 0}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Avg cost / claim</dt>
                <dd className="font-mono font-medium text-emerald-700">
                  ₹{Number(m.avg_cost_per_claim_inr || 0).toFixed(2)} (local OCR)
                </dd>
              </div>
            </dl>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="mb-2 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                <h2 className="text-sm font-semibold text-slate-900">Latest Gold Evaluation</h2>
              </div>
              <button onClick={() => onNavigate('evals')} className="text-xs font-medium text-indigo-600 hover:underline">
                Details
              </button>
            </div>
            {evalM ? (
              <div className="grid grid-cols-2 gap-2.5 pt-1 text-xs">
                <div className="rounded-lg bg-slate-50 p-2.5">
                  <div className="text-slate-500">Field F1</div>
                  <div className="mt-0.5 text-base font-bold tabular-nums text-slate-900">
                    {(evalM.macro_field_f1 * 100).toFixed(1)}%
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2.5">
                  <div className="text-slate-500">Decision Acc</div>
                  <div className="mt-0.5 text-base font-bold tabular-nums text-slate-900">
                    {(evalM.decision_accuracy * 100).toFixed(1)}%
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2.5">
                  <div className="text-slate-500">Payable MAE</div>
                  <div className="mt-0.5 text-base font-bold tabular-nums text-slate-900">
                    {formatINR(evalM.payable_mae_inr)}
                  </div>
                </div>
                <div className="rounded-lg bg-violet-50 p-2.5">
                  <div className="text-violet-600">M7 v2027 Acc</div>
                  <div className="mt-0.5 text-base font-bold tabular-nums text-violet-900">
                    {evalM.m7_after_v2027 ? `${(evalM.m7_after_v2027.exact_payable_rate * 100).toFixed(0)}%` : '—'}
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-xs text-slate-500">Run <code className="rounded bg-slate-100 px-1 py-0.5">evals/run_eval.py</code> to record benchmark scores.</p>
            )}
          </div>
        </div>
      </div>

      {/* M7 Rollout banner */}
      <div className="rounded-xl border border-indigo-200 bg-gradient-to-r from-indigo-50 via-white to-violet-50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <TrendingDown className="mt-0.5 h-5 w-5 text-indigo-600" />
            <div>
              <h3 className="text-sm font-semibold text-slate-900">M7 Policy Year 2027 Change Request — Active & Date-Versioned</h3>
              <p className="mt-0.5 text-xs text-slate-600">
                Admissions <span className="font-mono font-medium">&lt; 2027-01-01</span> stay on <span className="font-mono font-semibold">v2026.1</span>.
                Admissions <span className="font-mono font-medium">&gt;= 2027-01-01</span> automatically apply <span className="font-mono font-semibold">v2027.1</span>:
                day-care room-rent cap waiver + 15% non-network co-pay (capped at 30% total with age co-pay).
              </p>
            </div>
          </div>
          <button
            onClick={() => onNavigate('evals')}
            className="rounded-lg border border-indigo-200 bg-white px-3 py-1.5 text-xs font-semibold text-indigo-700 shadow-xs hover:bg-indigo-50"
          >
            View Before / After
          </button>
        </div>
      </div>
    </div>
  )
}

function KpiCard({ title, value, sub, icon: Icon, tone }) {
  const iconTone = {
    slate: 'bg-slate-100 text-slate-700',
    emerald: 'bg-emerald-50 text-emerald-600',
    indigo: 'bg-indigo-50 text-indigo-600',
    amber: 'bg-amber-50 text-amber-600',
  }[tone] || 'bg-slate-100 text-slate-700'

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-slate-500">{title}</span>
        <span className={`rounded-lg p-1.5 ${iconTone}`}>
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <div className="mt-2 text-2xl font-bold tracking-tight tabular-nums text-slate-900">{value}</div>
      <div className="mt-1 text-xs text-slate-500">{sub}</div>
    </div>
  )
}
