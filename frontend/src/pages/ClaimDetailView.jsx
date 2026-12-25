import React, { useEffect, useState } from 'react'
import {
  ArrowLeft,
  AlertTriangle,
  CheckCircle2,
  FileSearch,
  MessageSquare,
  Send,
  RefreshCw,
  ZoomIn,
  ZoomOut,
  Eye,
  ShieldCheck,
  Loader2,
  BookOpen,
} from 'lucide-react'
import { api } from '../api'
import {
  DecisionBadge,
  ClaimTypeBadge,
  RulesVersionBadge,
  PageTypeBadge,
  StatusPill,
  formatINR,
} from '../components/Badges'

export default function ClaimDetailView({ claimId, onBack, onUpdated }) {
  const [claim, setClaim] = useState(null)
  const [loading, setLoading] = useState(true)
  const [selectedPageId, setSelectedPageId] = useState(null)
  const [highlightSnippet, setHighlightSnippet] = useState('')
  const [showOcr, setShowOcr] = useState(false)
  const [zoom, setZoom] = useState(1)
  const [activeTab, setActiveTab] = useState('overview')

  // Override state
  const [overrideDec, setOverrideDec] = useState('approve')
  const [overrideAmt, setOverrideAmt] = useState(0)
  const [overrideReason, setOverrideReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [soapBusy, setSoapBusy] = useState(false)
  const [networkBusy, setNetworkBusy] = useState(false)
  const [toast, setToast] = useState(null)

  // Chat state
  const [chatInput, setChatInput] = useState('')
  const [chatLog, setChatLog] = useState([])
  const [chatBusy, setChatBusy] = useState(false)

  const load = async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const data = await api.getClaim(claimId)
      setClaim(data)
      if (!selectedPageId && data.pages?.length) {
        const bill = data.pages.find((p) => p.page_type === 'bill') || data.pages[0]
        setSelectedPageId(bill.page_id)
      }
      setOverrideDec(data.decision || 'approve')
      setOverrideAmt(data.payable_amount ?? 0)
    } catch (err) {
      setToast({ type: 'error', msg: err.message })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setSelectedPageId(null)
    setChatLog([])
    load()
  }, [claimId])

  useEffect(() => {
    if (!claim || claim.status === 'ready' || claim.status === 'failed') return
    const t = setInterval(() => load(true), 2000)
    return () => clearInterval(t)
  }, [claim?.status, claimId])

  const jumpToPage = (pageId, snippet = '') => {
    if (!pageId) return
    setSelectedPageId(pageId)
    setHighlightSnippet(snippet)
    if (snippet) setShowOcr(true)
  }

  const handleNetworkChange = async (netVal) => {
    setNetworkBusy(true)
    try {
      const updated = await api.updateNetwork(claimId, netVal)
      setClaim(updated)
      setOverrideDec(updated.decision)
      setOverrideAmt(updated.payable_amount ?? 0)
      setToast({ type: 'ok', msg: `Hospital network updated — payable recalculated to ${formatINR(updated.payable_amount)}.` })
      onUpdated?.()
    } catch (err) {
      setToast({ type: 'error', msg: err.message })
    } finally {
      setNetworkBusy(false)
    }
  }

  const handleOverride = async (e) => {
    e.preventDefault()
    if (!overrideReason.trim()) {
      setToast({ type: 'error', msg: 'Please provide an override reason (required for audit log).' })
      return
    }
    setSaving(true)
    try {
      const updated = await api.overrideDecision(claimId, {
        decision: overrideDec,
        payable_amount: Number(overrideAmt) || 0,
        reason: overrideReason.trim(),
      })
      setClaim(updated)
      setOverrideReason('')
      setToast({ type: 'ok', msg: 'Override saved and recorded in immutable audit trail.' })
      onUpdated?.()
    } catch (err) {
      setToast({ type: 'error', msg: err.message })
    } finally {
      setSaving(false)
    }
  }

  const handleSoapPush = async () => {
    setSoapBusy(true)
    try {
      const res = await api.pushToSoap(claimId, {})
      setClaim(res.claim)
      setToast({ type: 'ok', msg: `Synced to SOAP core (${res.soap.status}, ref ${res.soap.reference_number || 'N/A'}).` })
      onUpdated?.()
    } catch (err) {
      setToast({ type: 'error', msg: err.message })
    } finally {
      setSoapBusy(false)
    }
  }

  const handleSoapReconcile = async () => {
    setSoapBusy(true)
    try {
      const res = await api.reconcileSoap(claimId)
      setClaim(res.claim)
      setToast({ type: 'ok', msg: `Reconciled SOAP status: ${res.soap.status}` })
    } catch (err) {
      setToast({ type: 'error', msg: err.message })
    } finally {
      setSoapBusy(false)
    }
  }

  const sendChat = async (e) => {
    e?.preventDefault()
    const q = chatInput.trim()
    if (!q) return
    setChatInput('')
    setChatLog((prev) => [...prev, { role: 'user', text: q }])
    setChatBusy(true)
    try {
      const res = await api.askChat(claimId, q)
      setChatLog((prev) => [...prev, { role: 'assistant', text: res.answer, citations: res.citations || [] }])
    } catch (err) {
      setChatLog((prev) => [...prev, { role: 'assistant', text: `Error: ${err.message}`, citations: [] }])
    } finally {
      setChatBusy(false)
    }
  }

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-slate-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading claim {claimId}...
      </div>
    )
  }
  if (!claim) return <div className="text-sm text-rose-600">Claim not found.</div>

  const pages = claim.pages || []
  const activePage = pages.find((p) => p.page_id === selectedPageId) || pages[0]
  const adj = claim.adjudication || {}
  const ext = claim.extracted || {}
  const fields = ext.fields || {}
  const prov = ext.provenance || {}
  const fraudFlags = claim.fraud_flags || []
  const policy = claim.policy || {}
  const copay = adj.copay || {}

  return (
    <div className="space-y-4">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-xs">
        <div className="flex flex-wrap items-center gap-3">
          <button
            onClick={onBack}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Queue
          </button>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-base font-bold text-slate-900">{claim.claim_id}</span>
              <DecisionBadge decision={claim.decision} />
              <ClaimTypeBadge claimType={claim.claim_type} />
              <RulesVersionBadge version={claim.rules_version} />
              <StatusPill status={claim.status} progress={claim.progress} />
              {claim.overridden && (
                <span className="rounded bg-violet-100 px-2 py-0.5 text-[11px] font-semibold text-violet-800">
                  Officer Overridden
                </span>
              )}
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              {claim.patient_name || 'Processing...'} · Policy <span className="font-mono">{claim.policy_number || '—'}</span> · {policy.Plan || ''}
              {claim.soap_ref ? ` · SOAP Ref ${claim.soap_ref}` : ''}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-5 text-right">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Billed</div>
            <div className="font-mono text-sm font-semibold tabular-nums text-slate-700">{formatINR(claim.total_billed)}</div>
          </div>
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Payable</div>
            <div className="font-mono text-lg font-bold tabular-nums text-emerald-700">{formatINR(claim.payable_amount)}</div>
          </div>
        </div>
      </div>

      {toast && (
        <div
          className={`flex items-center justify-between rounded-lg px-4 py-2 text-xs font-medium ${
            toast.type === 'error' ? 'bg-rose-50 text-rose-700 ring-1 ring-rose-200' : 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
          }`}
        >
          <span>{toast.msg}</span>
          <button onClick={() => setToast(null)} className="ml-4 font-bold opacity-70 hover:opacity-100">×</button>
        </div>
      )}

      {/* Split Pane */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* LEFT: Document Viewer */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs lg:col-span-6" style={{ minHeight: '640px' }}>
          {/* Page strip */}
          <div className="flex items-center gap-1.5 overflow-x-auto border-b border-slate-200 bg-slate-50 p-2">
            {pages.length === 0 ? (
              <span className="px-2 py-1 text-xs text-slate-500">Documents are being ingested...</span>
            ) : (
              pages.map((p) => {
                const active = activePage?.page_id === p.page_id
                return (
                  <button
                    key={p.page_id}
                    onClick={() => { setSelectedPageId(p.page_id); setHighlightSnippet('') }}
                    className={`flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-left text-[11px] transition ${
                      active
                        ? 'border-indigo-500 bg-white font-semibold text-indigo-700 shadow-xs'
                        : 'border-transparent text-slate-600 hover:border-slate-200 hover:bg-white'
                    }`}
                  >
                    <PageTypeBadge type={p.page_type} />
                    <span className="max-w-[90px] truncate">{p.filename}</span>
                    {p.language !== 'eng' && (
                      <span className="rounded bg-orange-100 px-1 text-[9px] font-bold uppercase text-orange-700">{p.language}</span>
                    )}
                  </button>
                )
              })
            )}
          </div>

          {/* Toolbar */}
          {activePage && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2 text-[11px] text-slate-500">
              <div className="flex items-center gap-2">
                <span className="font-mono font-medium text-slate-700">{activePage.filename}</span>
                <span>p.{activePage.page_number}</span>
                <span>OCR conf: <strong className="text-slate-700">{Math.round((activePage.ocr_confidence || 0) * 100)}%</strong></span>
                <span className="uppercase">Lang: {activePage.language}</span>
              </div>
              <div className="flex items-center gap-1">
                <button
                  onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.2).toFixed(1)))}
                  className="rounded p-1 hover:bg-slate-100"
                  title="Zoom out"
                >
                  <ZoomOut className="h-3.5 w-3.5" />
                </button>
                <span className="w-10 text-center font-mono">{Math.round(zoom * 100)}%</span>
                <button
                  onClick={() => setZoom((z) => Math.min(2.2, +(z + 0.2).toFixed(1)))}
                  className="rounded p-1 hover:bg-slate-100"
                  title="Zoom in"
                >
                  <ZoomIn className="h-3.5 w-3.5" />
                </button>
                <button
                  onClick={() => setShowOcr((v) => !v)}
                  className={`ml-1 inline-flex items-center gap-1 rounded px-2 py-1 font-medium ${
                    showOcr ? 'bg-indigo-100 text-indigo-700' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                  }`}
                >
                  <Eye className="h-3 w-3" /> {showOcr ? 'Hide OCR' : 'OCR Text'}
                </button>
              </div>
            </div>
          )}

          {/* Image Canvas */}
          <div className="flex-1 overflow-auto bg-slate-100 p-4">
            {activePage ? (
              <div className="mx-auto flex flex-col items-center gap-4">
                <img
                  src={api.pageImageUrl(claim.claim_id, activePage.page_id)}
                  alt={activePage.filename}
                  style={{ width: `${zoom * 100}%`, maxWidth: 'none' }}
                  className="rounded-lg border border-slate-300 bg-white shadow-sm transition-all"
                />
              </div>
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-slate-400">
                No rendered pages yet
              </div>
            )}
          </div>

          {/* Highlighted OCR Text Drawer */}
          {showOcr && activePage && (
            <div className="max-h-52 overflow-auto border-t border-slate-200 bg-slate-900 p-3 font-mono text-[11px] leading-relaxed text-slate-100">
              {highlightSnippet && (
                <div className="mb-2 rounded bg-amber-400/20 px-2 py-1 text-amber-200">
                  Source highlight: <span className="font-semibold">{highlightSnippet}</span>
                </div>
              )}
              <pre className="whitespace-pre-wrap">{activePage.ocr_text || '(empty OCR text)'}</pre>
            </div>
          )}
        </div>

        {/* RIGHT: Tabbed Officer Workbench */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs lg:col-span-6">
          <div className="flex flex-wrap gap-0.5 border-b border-slate-200 bg-slate-50 px-2 pt-2">
            {[
              { id: 'overview', label: 'Fields', icon: FileSearch },
              { id: 'adjudication', label: 'Adjudication', icon: BookOpen },
              { id: 'fraud', label: `Fraud (${fraudFlags.length})`, icon: AlertTriangle },
              { id: 'decision', label: 'Decision', icon: ShieldCheck },
              { id: 'chat', label: 'Copilot', icon: MessageSquare },
            ].map((t) => {
              const Icon = t.icon
              const active = activeTab === t.id
              return (
                <button
                  key={t.id}
                  onClick={() => setActiveTab(t.id)}
                  className={`inline-flex shrink-0 items-center gap-1 rounded-t-lg border-x border-t px-2.5 py-2 text-[11px] font-medium transition ${
                    active
                      ? 'border-slate-200 bg-white text-indigo-700'
                      : 'border-transparent text-slate-500 hover:text-slate-800'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" /> {t.label}
                </button>
              )
            })}
          </div>

          <div className="flex-1 overflow-auto p-4 text-xs" style={{ maxHeight: '590px' }}>
            {activeTab === 'overview' && (
              <div className="space-y-4">
                {/* Network hospital selector (M7) */}
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-semibold text-slate-800">Hospital Network Status (M7)</div>
                      <div className="text-[11px] text-slate-500">
                        {claim.rules_version === 'v2027.1'
                          ? 'Non-network adds +15% co-pay after deductions (total co-pay capped at 30%).'
                          : 'Admission is before 2027-01-01 (v2026.1); non-network surcharge does not apply.'}
                      </div>
                    </div>
                    <div className="flex items-center gap-1">
                      {[
                        { val: true, label: 'Network' },
                        { val: false, label: 'Non-network' },
                        { val: null, label: 'Unknown' },
                      ].map((opt) => (
                        <button
                          key={String(opt.val)}
                          disabled={networkBusy}
                          onClick={() => handleNetworkChange(opt.val)}
                          className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                            claim.network === opt.val
                              ? 'border-indigo-600 bg-indigo-600 text-white'
                              : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                {/* Extracted fields with clickable source provenance */}
                <div>
                  <h3 className="mb-2 font-semibold text-slate-900">Extracted Fields (click source to highlight)</h3>
                  <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                    {[
                      ['patient_name', 'Patient Name', fields.patient_name],
                      ['admission_date', 'Admission Date', fields.admission_date],
                      ['discharge_date', 'Discharge Date', fields.discharge_date],
                      ['diagnosis', 'Diagnosis', fields.diagnosis],
                      ['total_billed', 'Total Billed (line sum)', formatINR(fields.total_billed)],
                      ['procedure', 'Procedure', ext.extended?.procedure],
                      ['hospital_name', 'Hospital', ext.extended?.hospital_name],
                      ['bill_no', 'Bill / Invoice No', ext.extended?.bill_no],
                    ].map(([key, label, val]) => {
                      const pv = prov[key]
                      return (
                        <div key={key} className="flex items-center justify-between gap-3 px-3 py-2.5">
                          <span className="text-slate-500">{label}</span>
                          <div className="flex items-center gap-2 text-right">
                            <span className="font-medium text-slate-900">{val || '—'}</span>
                            {pv && (
                              <button
                                onClick={() => jumpToPage(pv.page_id, pv.snippet)}
                                className="inline-flex items-center gap-1 rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-indigo-700 hover:bg-indigo-100"
                                title={pv.snippet}
                              >
                                {pv.filename} p.{pv.page_number}
                              </button>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>

                {/* SOAP Core Policy Record */}
                <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                  <div className="mb-1.5 font-semibold text-slate-800">Core System Policy Record (SOAP)</div>
                  <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px]">
                    <div><span className="text-slate-500">Plan:</span> <span className="font-medium">{policy.Plan || '—'}</span></div>
                    <div><span className="text-slate-500">Sum Insured:</span> <span className="font-mono font-medium">{formatINR(policy.SumInsured)}</span></div>
                    <div><span className="text-slate-500">Member:</span> <span className="font-medium">{policy.MemberName || '—'}</span></div>
                    <div><span className="text-slate-500">DOB / Age:</span> <span className="font-mono">{policy.DateOfBirth || '—'} ({policy.Age ?? '—'} yrs)</span></div>
                    <div className="col-span-2"><span className="text-slate-500">First Policy Start:</span> <span className="font-mono">{policy.FirstPolicyStartDate || '—'}</span></div>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'adjudication' && (
              <div className="space-y-4">
                {/* Summary Narrative */}
                <div className="rounded-lg border border-indigo-200 bg-indigo-50/60 p-3">
                  <div className="mb-1 flex items-center justify-between">
                    <span className="font-semibold text-indigo-900">Decision Reason & Rules Trace</span>
                    <RulesVersionBadge version={adj.rules_version} />
                  </div>
                  <p className="text-[11px] leading-relaxed text-indigo-950">{adj.reason || 'Pending adjudication'}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                    <ClaimTypeBadge claimType={adj.claim_type} />
                    <span className="text-indigo-800">{adj.claim_type_reason}</span>
                  </div>
                </div>

                {/* Co-pay Cap Meter (M7) */}
                {(copay.effective_rate > 0 || adj.rules_version === 'v2027.1') && (
                  <div className="rounded-lg border border-slate-200 p-3">
                    <div className="mb-1.5 flex items-center justify-between">
                      <span className="font-semibold text-slate-800">Co-pay Breakdown (30% cap enforced)</span>
                      <span className="font-mono font-bold text-slate-900">
                        {Math.round((copay.effective_rate || 0) * 100)}% = {formatINR(copay.amount || 0)}
                        {copay.capped_at_30 ? ' (CAPPED)' : ''}
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className={`h-full ${copay.capped_at_30 ? 'bg-violet-600' : 'bg-indigo-500'}`}
                        style={{ width: `${Math.min(100, ((copay.effective_rate || 0) / 0.3) * 100)}%` }}
                      />
                    </div>
                    <div className="mt-1.5 flex justify-between text-[11px] text-slate-500">
                      <span>Age co-pay (6.1): {Math.round((copay.age_rate || 0) * 100)}%</span>
                      <span>Non-network (6.2): {Math.round((copay.non_network_rate || 0) * 100)}%</span>
                      <span>Max cap: 30%</span>
                    </div>
                  </div>
                )}

                {/* Line-by-line Ledger */}
                <div>
                  <h3 className="mb-2 font-semibold text-slate-900">Line-by-Line Payable Ledger</h3>
                  <div className="overflow-x-auto rounded-lg border border-slate-200">
                    <table className="min-w-full divide-y divide-slate-200 text-[11px]">
                      <thead className="bg-slate-50 text-slate-500">
                        <tr>
                          <th className="px-2.5 py-2 text-left">Item</th>
                          <th className="px-2 py-2 text-right">Billed</th>
                          <th className="px-2 py-2 text-right">Payable</th>
                          <th className="px-2 py-2 text-left">Clause</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(claim.lines || []).map((ln) => (
                          <tr key={ln.id || ln.line_order}>
                            <td className="px-2.5 py-2">
                              <div className="font-medium text-slate-900">{ln.description}</div>
                              <div className="text-[10px] text-slate-500">{ln.reason}</div>
                            </td>
                            <td className="px-2 py-2 text-right font-mono tabular-nums text-slate-600">{formatINR(ln.billed_amount)}</td>
                            <td className="px-2 py-2 text-right font-mono font-semibold tabular-nums text-slate-900">{formatINR(ln.payable_amount)}</td>
                            <td className="px-2 py-2 font-mono text-indigo-700">{ln.clause}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Cited Policy Clauses */}
                {(adj.citations || []).length > 0 && (
                  <div>
                    <h3 className="mb-2 font-semibold text-slate-900">Cited Policy Wordings</h3>
                    <div className="space-y-2">
                      {adj.citations.map((c) => (
                        <div key={c.clause} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                          <div className="font-mono text-[11px] font-semibold text-indigo-700">Clause {c.clause}</div>
                          <p className="mt-0.5 text-[11px] leading-relaxed text-slate-700">{c.text}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {activeTab === 'fraud' && (
              <div className="space-y-3">
                {fraudFlags.length === 0 ? (
                  <div className="flex flex-col items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50/50 py-10 text-center">
                    <CheckCircle2 className="mb-2 h-8 w-8 text-emerald-600" />
                    <div className="text-sm font-semibold text-emerald-900">No Fraud or Quality Signals Triggered</div>
                    <p className="mt-1 max-w-sm text-xs text-emerald-700">
                      Bill totals match line items, admission/discharge dates are consistent, no cross-claim duplicate bills found, and patient identity matches policy records.
                    </p>
                  </div>
                ) : (
                  fraudFlags.map((ff) => (
                    <div key={ff.code} className="rounded-xl border border-rose-200 bg-rose-50/60 p-4">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <AlertTriangle className="h-4 w-4 text-rose-600" />
                          <span className="font-semibold text-rose-900">{ff.title}</span>
                        </div>
                        <span className="rounded bg-rose-100 px-2 py-0.5 font-mono text-[10px] font-semibold text-rose-800">
                          {ff.code} · Clause {ff.clause}
                        </span>
                      </div>
                      <p className="mt-1.5 text-xs text-rose-800">{ff.explanation}</p>
                      {(ff.evidence || []).length > 0 && (
                        <ul className="mt-2 list-disc space-y-0.5 pl-4 font-mono text-[11px] text-rose-900">
                          {ff.evidence.map((ev, i) => <li key={i}>{ev}</li>)}
                        </ul>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {activeTab === 'decision' && (
              <div className="space-y-5">
                {/* Override form */}
                <form onSubmit={handleOverride} className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900">Approve / Override Decision</h3>
                    <p className="text-[11px] text-slate-500">Every human override requires a reason and is written to the immutable audit trail.</p>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="mb-1 block text-[11px] font-medium text-slate-700">Decision</label>
                      <select
                        value={overrideDec}
                        onChange={(e) => setOverrideDec(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs font-medium outline-none focus:border-indigo-500"
                      >
                        <option value="approve">APPROVE</option>
                        <option value="partial">PARTIAL</option>
                        <option value="query">QUERY</option>
                        <option value="reject">REJECT</option>
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block text-[11px] font-medium text-slate-700">Payable Amount (INR)</label>
                      <input
                        type="number"
                        min="0"
                        value={overrideAmt}
                        onChange={(e) => setOverrideAmt(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 font-mono text-xs outline-none focus:border-indigo-500"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-700">Reason (mandatory)</label>
                    <textarea
                      rows={2}
                      value={overrideReason}
                      onChange={(e) => setOverrideReason(e.target.value)}
                      placeholder="e.g. Verified original hospital invoice; approved payable amount."
                      className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs outline-none focus:border-indigo-500"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={saving}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Save Decision & Log Audit
                  </button>
                </form>

                {/* SOAP Core Sync */}
                <div className="space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-900">Legacy SOAP Core Sync</h3>
                      <p className="text-[11px] text-slate-500">Idempotent RequestId + auto session refresh + retries</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={handleSoapReconcile}
                        disabled={soapBusy}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        <RefreshCw className="h-3.5 w-3.5" /> Reconcile
                      </button>
                      <button
                        onClick={handleSoapPush}
                        disabled={soapBusy || claim.status !== 'ready'}
                        className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                      >
                        {soapBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                        Push Decision
                      </button>
                    </div>
                  </div>
                  {(claim.soap_history || []).length > 0 && (
                    <div className="space-y-1.5 pt-2">
                      {claim.soap_history.map((s) => (
                        <div key={s.id} className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-[10px]">
                          <div>
                            <span className="font-semibold text-slate-800">{s.action}</span> · reqId={s.request_id}
                            {s.error && <div className="text-rose-600">{s.error}</div>}
                          </div>
                          <div className="text-right">
                            <span className={s.error ? 'text-rose-600' : 'text-emerald-700 font-semibold'}>{s.status}</span>
                            {s.reference_number && <div className="text-slate-500">ref {s.reference_number}</div>}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Claim Audit Trail */}
                <div>
                  <h3 className="mb-2 font-semibold text-slate-900">Claim Audit Trail</h3>
                  <div className="space-y-1.5">
                    {(claim.audit_log || []).map((a) => (
                      <div key={a.id} className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-[11px]">
                        <div className="flex justify-between text-slate-500">
                          <span className="font-mono font-semibold text-slate-700">{a.event_type}</span>
                          <span>{a.actor}</span>
                        </div>
                        <div className="mt-0.5 text-slate-800">{a.summary}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'chat' && (
              <div className="flex h-[500px] flex-col">
                <div className="mb-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
                  Grounded strictly in <strong>{claim.claim_id}</strong>&apos;s documents, extracted ledger, and applicable policy clauses.
                </div>
                <div className="mb-2 flex flex-wrap gap-1.5">
                  {[
                    'Why is the payable amount lower than billed?',
                    'Are there any fraud flags?',
                    'What non-payable items were deducted?',
                    'Does day-care or non-network co-pay apply?',
                  ].map((q) => (
                    <button
                      key={q}
                      onClick={() => setChatInput(q)}
                      className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] text-slate-600 hover:border-indigo-300 hover:text-indigo-700"
                    >
                      {q}
                    </button>
                  ))}
                </div>
                <div className="flex-1 space-y-3 overflow-auto rounded-lg border border-slate-200 bg-slate-50/50 p-3">
                  {chatLog.length === 0 && (
                    <div className="py-8 text-center text-xs text-slate-400">
                      Ask anything about this claim&apos;s bills, deductions, citations, or red flags.
                    </div>
                  )}
                  {chatLog.map((msg, i) => (
                    <div key={i} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                      <div
                        className={`max-w-[88%] rounded-xl px-3 py-2 text-xs leading-relaxed ${
                          msg.role === 'user'
                            ? 'bg-indigo-600 text-white'
                            : 'border border-slate-200 bg-white text-slate-800'
                        }`}
                      >
                        <div className="whitespace-pre-wrap">{msg.text}</div>
                        {msg.citations?.length > 0 && (
                          <div className="mt-2 flex flex-wrap gap-1 border-t border-slate-100 pt-1.5">
                            {msg.citations.map((c, j) => (
                              <button
                                key={j}
                                onClick={() => c.page_id && jumpToPage(c.page_id, c.detail)}
                                className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-700 hover:bg-indigo-100"
                              >
                                {c.label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                  {chatBusy && <div className="text-xs text-slate-400">Thinking...</div>}
                </div>
                <form onSubmit={sendChat} className="mt-2 flex gap-2">
                  <input
                    value={chatInput}
                    onChange={(e) => setChatInput(e.target.value)}
                    placeholder="Ask a question grounded on this claim..."
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs outline-none focus:border-indigo-500"
                  />
                  <button
                    type="submit"
                    disabled={chatBusy}
                    className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    Ask
                  </button>
                </form>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
