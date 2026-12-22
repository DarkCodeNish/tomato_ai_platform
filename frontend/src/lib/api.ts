/** Typed API client connecting all Admin Dashboard screens to live backend services. */

export const ENDPOINTS = {
  gateway: import.meta.env.VITE_GATEWAY_URL || 'http://localhost:8000',
  controlPlane: import.meta.env.VITE_CONTROL_PLANE_URL || 'http://localhost:8001',
  traceWorker: import.meta.env.VITE_TRACE_WORKER_URL || 'http://localhost:8002',
  evalRunner: import.meta.env.VITE_EVAL_RUNNER_URL || 'http://localhost:8003',
  refundAgent: import.meta.env.VITE_REFUND_AGENT_URL || 'http://localhost:8004',
}

let adminToken = ''

export function setAdminToken(token: string) {
  adminToken = token
}

export async function apiRequest<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init.headers as Record<string, string>) || {}),
  }
  if (adminToken) {
    headers['X-Admin-Token'] = adminToken
  }
  const resp = await fetch(url, { ...init, headers })
  if (!resp.ok) {
    const text = await resp.text()
    throw new Error(`${resp.status}: ${text || resp.statusText}`)
  }
  return resp.json() as Promise<T>
}
