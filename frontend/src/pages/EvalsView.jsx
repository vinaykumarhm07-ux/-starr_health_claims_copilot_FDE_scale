import React, { useEffect, useState } from 'react'
import { CheckCircle2, BarChart3, ArrowRight } from 'lucide-react'
import { api } from '../api'
import { formatINR } from '../components/Badges'

export default function EvalsView({ onSelectClaim }) {
  const [runs, setRuns] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.listEvals()
      .then((res) => setRuns(res.runs || []))
      .finally(() => setLoading(false))
  }, [])

  const latest = runs[0]
  const m = latest?.metrics
  const before = m?.m7_before_v2026
  const after = m?.m7_after_v2027

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">Reproducible Evaluations & M7 Benchmark</h1>
        <p className="text-sm text-slate-500">
          20-claim gold set metrics + 6 new M7 test cases (day-care, non-network, combined, 30% co-pay cap).
        </p>
      </div>

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">Loading evaluation runs...</div>
      ) : !latest ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          No evaluation runs recorded yet. Run <code className="rounded bg-slate-100 px-1.5 py-0.5">python3 evals/run_eval.py</code>.
        </div>
      ) : (
        <>
          {/* Headline metrics */}
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
            <MetricBox label="Macro Field F1" value={`${(m.macro_field_f1 * 100).toFixed(1)}%`} />
            <MetricBox label="Decision Accuracy" value={`${(m.decision_accuracy * 100).toFixed(1)}%`} />
            <MetricBox label="Exact Payable" value={`${(m.exact_payable_rate * 100).toFixed(1)}%`} />
            <MetricBox label="Payable MAE" value={`₹${Number(m.payable_mae_inr || 0).toFixed(2)}`} />
            <MetricBox label="Cost / Claim" value={`₹${Number(m.avg_cost_per_claim_inr).toFixed(2)}`} />
          </div>

          {/* M7 Before vs After */}
          {before && after && (
            <div className="rounded-xl border border-violet-200 bg-white p-5 shadow-xs">
              <div className="mb-4 flex items-center gap-2">
                <BarChart3 className="h-4 w-4 text-violet-600" />
                <h2 className="text-sm font-semibold text-slate-900">M7 Change Request — Before (v2026.1) vs After (v2027.1)</h2>
              </div>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <div className="font-mono text-xs font-semibold text-slate-500">BEFORE · v2026.1</div>
                  <div className="mt-2 space-y-1 text-xs">
                    <div className="flex justify-between"><span>Decision Acc</span><span className="font-mono font-semibold">{(before.decision_accuracy * 100).toFixed(1)}%</span></div>
                    <div className="flex justify-between"><span>Exact Payable</span><span className="font-mono font-semibold">{(before.exact_payable_rate * 100).toFixed(1)}%</span></div>
                    <div className="flex justify-between"><span>Payable MAE</span><span className="font-mono font-semibold text-rose-600">{formatINR(before.payable_mae_inr)}</span></div>
                  </div>
                </div>
                <div className="hidden items-center justify-center md:flex">
                  <ArrowRight className="h-6 w-6 text-violet-500" />
                </div>
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-4">
                  <div className="font-mono text-xs font-semibold text-emerald-700">AFTER · v2027.1</div>
                  <div className="mt-2 space-y-1 text-xs">
                    <div className="flex justify-between"><span>Decision Acc</span><span className="font-mono font-bold text-emerald-800">{(after.decision_accuracy * 100).toFixed(1)}%</span></div>
                    <div className="flex justify-between"><span>Exact Payable</span><span className="font-mono font-bold text-emerald-800">{(after.exact_payable_rate * 100).toFixed(1)}%</span></div>
                    <div className="flex justify-between"><span>Payable MAE</span><span className="font-mono font-bold text-emerald-800">{formatINR(after.payable_mae_inr)}</span></div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Field F1 + Latency */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">Field-level F1 (Gold Set)</h2>
              <div className="space-y-2.5">
                {Object.entries(m.field_f1 || {}).map(([field, score]) => (
                  <div key={field}>
                    <div className="mb-1 flex justify-between text-xs">
                      <span className="font-mono text-slate-700">{field}</span>
                      <span className="font-mono font-semibold text-slate-900">{(score * 100).toFixed(1)}%</span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div className="h-full bg-indigo-600" style={{ width: `${score * 100}%` }} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">Latency per Step</h2>
              <table className="min-w-full text-xs">
                <thead className="text-[11px] uppercase text-slate-500">
                  <tr>
                    <th className="py-1.5 text-left">Pipeline Step</th>
                    <th className="py-1.5 text-right">p50 (ms)</th>
                    <th className="py-1.5 text-right">Avg (ms)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono">
                  {Object.entries(m.latency_per_step || {}).map(([k, v]) => (
                    <tr key={k}>
                      <td className="py-1.5 text-slate-700">{k}</td>
                      <td className="py-1.5 text-right text-slate-600">{v.p50_ms}</td>
                      <td className="py-1.5 text-right font-semibold text-slate-900">{v.avg_ms}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Per-claim gold table */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
            <div className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-slate-900">Gold Set Breakdown (20 Claims)</div>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-xs">
                <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-2 text-left">Claim</th>
                    <th className="px-4 py-2 text-left">Decision</th>
                    <th className="px-4 py-2 text-right">Expected</th>
                    <th className="px-4 py-2 text-right">Predicted</th>
                    <th className="px-4 py-2 text-right">Error</th>
                    <th className="px-4 py-2 text-left">Flags</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(latest.details || []).map((d) => (
                    <tr key={d.claim_id} className="hover:bg-slate-50">
                      <td className="px-4 py-2">
                        <button onClick={() => onSelectClaim(d.claim_id)} className="font-mono font-semibold text-indigo-700 hover:underline">
                          {d.claim_id}
                        </button>
                      </td>
                      <td className="px-4 py-2">
                        <span className={d.decision_ok ? 'text-emerald-700 font-medium' : 'text-rose-600 font-semibold'}>
                          {d.decision_pred} {d.decision_ok ? <CheckCircle2 className="inline h-3 w-3" /> : `(exp ${d.decision_expected})`}
                        </span>
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums">{formatINR(d.payable_expected)}</td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums">{formatINR(d.payable_pred)}</td>
                      <td className={`px-4 py-2 text-right font-mono font-semibold ${d.payable_error === 0 ? 'text-emerald-600' : 'text-amber-700'}`}>
                        {formatINR(d.payable_error)}
                      </td>
                      <td className="px-4 py-2 font-mono text-[10px] text-rose-700">{(d.fraud_flags || []).join(', ') || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

function MetricBox({ label, value }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
      <div className="text-[11px] font-medium text-slate-500">{label}</div>
      <div className="mt-1 text-xl font-bold tabular-nums text-slate-900">{value}</div>
    </div>
  )
}
