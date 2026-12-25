import React, { useState } from 'react'
import { Upload, X, FileText, Loader2 } from 'lucide-react'
import { api } from '../api'

export default function UploadModal({ onClose, onUploaded }) {
  const [policyNumber, setPolicyNumber] = useState('')
  const [claimId, setClaimId] = useState('')
  const [network, setNetwork] = useState('unknown')
  const [files, setFiles] = useState([])
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const handleFiles = (fileList) => {
    setFiles(Array.from(fileList || []))
  }

  const submit = async (e) => {
    e.preventDefault()
    if (!files.length) {
      setError('Please select at least one PDF or image file.')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const fd = new FormData()
      fd.append('policy_number', policyNumber)
      fd.append('claim_id', claimId)
      fd.append('network', network)
      files.forEach((f) => fd.append('files', f))
      const res = await api.uploadClaim(fd)
      onUploaded?.(res)
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-xl border border-slate-200 bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Upload Claim Package</h2>
            <p className="text-xs text-slate-500">Multi-file PDF & image ingestion with async OCR + adjudication</p>
          </div>
          <button onClick={onClose} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
            <X className="h-4 w-4" />
          </button>
        </div>
        <form onSubmit={submit} className="space-y-4 p-5">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Policy Number</label>
              <input
                value={policyNumber}
                onChange={(e) => setPolicyNumber(e.target.value)}
                placeholder="e.g. STH2400074 (optional)"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Claim ID (optional)</label>
              <input
                value={claimId}
                onChange={(e) => setClaimId(e.target.value)}
                placeholder="Auto-generated"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">Hospital Network Status (M7 v2027.1)</label>
            <div className="grid grid-cols-3 gap-2">
              {[
                { val: 'true', label: 'Network (0% extra)' },
                { val: 'false', label: 'Non-network (+15%)' },
                { val: 'unknown', label: 'Unknown (set later)' },
              ].map((opt) => (
                <button
                  type="button"
                  key={opt.val}
                  onClick={() => setNetwork(opt.val)}
                  className={`rounded-lg border px-2.5 py-2 text-xs font-medium transition ${
                    network === opt.val
                      ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                      : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">Claim Documents (PDF, JPG, PNG)</label>
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center transition hover:border-indigo-400 hover:bg-indigo-50/30">
              <Upload className="mb-2 h-6 w-6 text-slate-400" />
              <span className="text-sm font-medium text-slate-700">Click to select files</span>
              <span className="mt-0.5 text-xs text-slate-500">Bills, discharge summary, prescriptions (EN/HI), member ID, lab reports</span>
              <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.webp" className="hidden" onChange={(e) => handleFiles(e.target.files)} />
            </label>
            {files.length > 0 && (
              <ul className="mt-2 max-h-28 space-y-1 overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-2">
                {files.map((f, i) => (
                  <li key={i} className="flex items-center gap-2 text-xs text-slate-700">
                    <FileText className="h-3.5 w-3.5 text-slate-400" />
                    <span className="truncate font-medium">{f.name}</span>
                    <span className="ml-auto text-slate-400">{Math.round(f.size / 1024)} KB</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {error && <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50">
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Queue & Process Claim
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
