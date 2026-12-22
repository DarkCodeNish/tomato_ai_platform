import { useEffect, useState } from 'react'
import { Banner, LoadingState, PageCard, StatCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

interface Metrics {
  total_requests: number
  successful_requests: number
  error_rate: number
  p50_latency_ms: number
  p95_latency_ms: number
  spend_by_team: Record<string, number>
  cache_hit_rate: number
  fallback_count: number
}

export default function OverviewPage() {
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await apiRequest<Metrics>(`${ENDPOINTS.gateway}/v1/metrics`)
      setMetrics(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load metrics')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const totalSpend = metrics
    ? Object.values(metrics.spend_by_team).reduce((a, b) => a + b, 0)
    : 0

  return (
    <div className="space-y-4">
      <PageCard
        title="Overview Dashboard"
        description="Live metrics computed from stored gateway traces (zero hardcoded numbers)."
      >
        <button
          onClick={() => void load()}
          className="rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs hover:bg-slate-700"
        >
          Refresh Metrics
        </button>
        {error && <Banner kind="error" message={`Gateway metrics error: ${error}`} />}
        {loading ? (
          <LoadingState />
        ) : metrics ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard label="Total Requests" value={String(metrics.total_requests)} />
            <StatCard label="Successful Requests" value={String(metrics.successful_requests)} />
            <StatCard label="Error Rate" value={`${(metrics.error_rate * 100).toFixed(2)}%`} />
            <StatCard label="Cache Hit Rate" value={`${(metrics.cache_hit_rate * 100).toFixed(1)}%`} />
            <StatCard label="p50 Latency" value={`${metrics.p50_latency_ms} ms`} />
            <StatCard label="p95 Latency" value={`${metrics.p95_latency_ms} ms`} />
            <StatCard label="Total Spend" value={`₹${totalSpend.toFixed(4)}`} />
            <StatCard label="Fallback Events" value={String(metrics.fallback_count)} />
          </div>
        ) : null}
      </PageCard>
    </div>
  )
}
