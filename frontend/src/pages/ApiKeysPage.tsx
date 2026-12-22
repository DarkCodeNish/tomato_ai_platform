import { useEffect, useState } from 'react'
import { Banner, EmptyState, LoadingState, PageCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

interface KeyItem {
  key_id: string
  team_id: string
  key_prefix: string
  key_hash: string
  rpm_limit: number
  status: string
}

export default function ApiKeysPage() {
  const [keys, setKeys] = useState<KeyItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      setKeys(await apiRequest<KeyItem[]>(`${ENDPOINTS.controlPlane}/v1/api-keys`))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load API keys')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const revoke = async (keyHash: string) => {
    setError(null)
    setNotice(null)
    try {
      await apiRequest(`${ENDPOINTS.controlPlane}/v1/api-keys/${keyHash}/revoke`, {
        method: 'POST',
      })
      setNotice('API key revoked.')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to revoke key')
    }
  }

  return (
    <PageCard
      title="API Key Management"
      description="Raw keys are displayed only once at creation time. Only SHA-256 hashes are stored."
    >
      {error && <Banner kind="error" message={error} />}
      {notice && <Banner kind="success" message={notice} />}
      {loading ? (
        <LoadingState />
      ) : keys.length === 0 ? (
        <EmptyState message="No API keys yet. Create a team in Teams Management to issue a key." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2 pr-4">Prefix</th>
                <th className="py-2 pr-4">Team ID</th>
                <th className="py-2 pr-4">RPM Limit</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2">Action</th>
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.key_id} className="border-b border-slate-800/60">
                  <td className="py-2 pr-4 font-mono text-xs">{k.key_prefix}...</td>
                  <td className="py-2 pr-4 font-mono text-xs text-slate-400">{k.team_id.slice(0, 8)}</td>
                  <td className="py-2 pr-4">{k.rpm_limit}</td>
                  <td className="py-2 pr-4">
                    <span
                      className={`text-xs px-2 py-0.5 rounded border ${
                        k.status === 'active'
                          ? 'bg-emerald-950 text-emerald-300 border-emerald-800'
                          : 'bg-rose-950 text-rose-300 border-rose-800'
                      }`}
                    >
                      {k.status}
                    </span>
                  </td>
                  <td className="py-2">
                    {k.status === 'active' && (
                      <button
                        onClick={() => void revoke(k.key_hash)}
                        className="text-xs text-rose-300 hover:underline"
                      >
                        Revoke
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </PageCard>
  )
}
