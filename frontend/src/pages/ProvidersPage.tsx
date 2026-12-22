import { useEffect, useState } from 'react'
import { Banner, LoadingState, PageCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

type ProviderHealthMap = Record<string, { configured: boolean; available: boolean }>

export default function ProvidersPage() {
  const [health, setHealth] = useState<ProviderHealthMap | null>(null)
  const [registered, setRegistered] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const [h, r] = await Promise.all([
        apiRequest<ProviderHealthMap>(`${ENDPOINTS.gateway}/v1/providers/health`),
        apiRequest<{ providers: string[] }>(`${ENDPOINTS.gateway}/api/eval/providers`),
      ])
      setHealth(h)
      setRegistered(r.providers)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load provider status')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  return (
    <PageCard
      title="Provider Management"
      description="Live provider configuration, health status, and registered routing targets."
    >
      {error && <Banner kind="error" message={error} />}
      {loading ? (
        <LoadingState />
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {health &&
              Object.entries(health).map(([name, st]) => (
                <div key={name} className="rounded-lg border border-slate-800 bg-slate-950 p-4">
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold capitalize">{name}</h3>
                    <span
                      className={`text-xs px-2 py-0.5 rounded border ${
                        st.available
                          ? 'bg-emerald-950 text-emerald-300 border-emerald-800'
                          : 'bg-amber-950 text-amber-300 border-amber-800'
                      }`}
                    >
                      {st.available ? 'Available' : st.configured ? 'Unavailable' : 'Not Configured'}
                    </span>
                  </div>
                </div>
              ))}
          </div>
          <p className="text-xs text-slate-400">
            Active chaos/eval provider IDs: {registered.length ? registered.join(', ') : 'none'}
          </p>
        </div>
      )}
    </PageCard>
  )
}
