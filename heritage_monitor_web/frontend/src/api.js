const BASE = ''

export async function api(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...options.headers },
    ...options,
  })
  const data = await res.json()
  if (!res.ok) throw new Error(data.error || data.detail || 'Request failed')
  return data
}

export const buildingsApi = {
  list: () => api('/api/buildings'),
  create: (data) => api('/api/buildings', { method: 'POST', body: JSON.stringify(data) }),
  delete: (id) => api(`/api/buildings/${id}`, { method: 'DELETE' }),
}

export const inspectionsApi = {
  list: (params = {}) => {
    const qs = new URLSearchParams(params).toString()
    return api(`/api/inspections${qs ? '?' + qs : ''}`)
  },
  get: (id) => api(`/api/inspections/${id}`),
  delete: (id) => api(`/api/inspections/${id}`, { method: 'DELETE' }),
  generateTestData: () => api('/api/generate-test-data', { method: 'POST' }),
}

export const readingsApi = {
  getReadings: (sid, params = {}) => {
    const qs = new URLSearchParams(params).toString()
    return api(`/api/readings/${sid}${qs ? '?' + qs : ''}`)
  },
  getTimeSeries: (sid) => api(`/api/readings/${sid}/timeseries`),
}

export const reportsApi = {
  list: () => api('/api/reports'),
  get: (id) => api(`/api/reports/${id}`),
  delete: (id) => api(`/api/reports/${id}`, { method: 'DELETE' }),
  generate: (data) => api('/api/reports/generate', { method: 'POST', body: JSON.stringify(data) }),
}
