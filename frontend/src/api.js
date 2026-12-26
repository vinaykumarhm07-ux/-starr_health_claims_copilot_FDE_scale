const API_BASE = ''

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, options)
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try {
      const data = await res.json()
      msg = data.detail || data.error || msg
    } catch {
      msg = await res.text().catch(() => msg)
    }
    throw new Error(msg)
  }
  return res.json()
}

export const api = {
  health: () => request('/api/health'),
  dashboard: () => request('/api/dashboard'),
  listClaims: (params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    })
    const q = qs.toString()
    return request(`/api/claims${q ? `?${q}` : ''}`)
  },
  getClaim: (claimId) => request(`/api/claims/${encodeURIComponent(claimId)}`),
  pageImageUrl: (claimId, pageId) =>
    `/api/claims/${encodeURIComponent(claimId)}/pages/${encodeURIComponent(pageId)}/image`,
  uploadClaim: (formData) =>
    request('/api/claims/upload', { method: 'POST', body: formData }),
  updateNetwork: (claimId, network) =>
    request(`/api/claims/${encodeURIComponent(claimId)}/network`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ network }),
    }),
  overrideDecision: (claimId, payload) =>
    request(`/api/claims/${encodeURIComponent(claimId)}/override`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  pushToSoap: (claimId, payload = {}) =>
    request(`/api/claims/${encodeURIComponent(claimId)}/soap/push`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  reconcileSoap: (claimId) =>
    request(`/api/claims/${encodeURIComponent(claimId)}/soap/reconcile`, {
      method: 'POST',
    }),
  askChat: (claimId, question) =>
    request(`/api/claims/${encodeURIComponent(claimId)}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
    }),
  seedStatus: (batchSize = 10) =>
    request(`/api/claims/seed/status?batch_size=${encodeURIComponent(batchSize)}`),
  seedClaims: (limit = 10, claim_ids = null, skip_existing = true) =>
    request('/api/claims/seed', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ limit, claim_ids, skip_existing }),
    }),
  listAudit: (claimId = null) =>
    request(`/api/audit${claimId ? `?claim_id=${encodeURIComponent(claimId)}` : ''}`),
  listEvals: () => request('/api/evals'),
}
