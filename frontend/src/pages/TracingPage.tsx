import { useEffect, useState } from 'react'
import { Banner, EmptyState, LoadingState, PageCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

interface TraceRow {
  trace_id: string
  team_id: string
  provider: string
  model: string
  input_tokens: number
  output_tokens: number
  latency_ms: number
  cache_status: string
  fallback_events: string[]
  error_status: number | null
}

export default function TracingPage() {
  const [traces, setTraces] = useState<TraceRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      setTraces(await apiRequest<TraceRow[]>(`${ENDPOINTS.traceWorker}/v1/traces`))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load traces')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  return (
    <PageCard
      title="Tracing Dashboard"
      description="PII-safe asynchronous request traces from Redis Streams → Trace Worker → PostgreSQL."
    >
      <button
        onClick={() => void load()}
        className="rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs hover:bg-slate-700"
      >
        Refresh Traces
      </button>
      {error && <Banner kind="error" message={error} />}
      {loading ? (
        <LoadingState />
      ) : traces.length === 0 ? (
        <EmptyState message="No traces recorded yet. Send a request to POST /v1/chat/completions." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2 pr-3">Trace ID</th>
                <th className="py-2 pr-3">Provider / Model</th>
                <th className="py-2 pr-3">Tokens (in/out)</th>
                <th className="py-2 pr-3">Latency</th>
                <th className="py-2 pr-3">Cache</th>
                <th className="py-2 pr-3">Fallbacks</th>
                <th className="py-2">Error</th>
              </tr>
            </thead>
            <tbody>
              {traces.map((t) => (
                <tr key={t.trace_id} className="border-b border-slate-800/60">
                  <td className="py-2 pr-3 font-mono">{t.trace_id.slice(0, 14)}</td>
                  <td className="py-2 pr-3">
                    {t.provider} / {t.model}
                  </td>
                  <td className="py-2 pr-3">
                    {t.input_tokens}/{t.output_tokens}
                  </td>
                  <td className="py-2 pr-3">{t.latency_ms} ms</td>
                  <td className="py-2 pr-3">{t.cache_status}</td>
                  <td className="py-2 pr-3">{t.fallback_events.length}</td>
                  <td className="py-2">{t.error_status ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </PageCard>
  )
}
