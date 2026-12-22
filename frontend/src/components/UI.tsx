import type { ReactNode } from 'react'

export function StatCard({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4">
      <p className="text-xs uppercase tracking-wide text-slate-400">{label}</p>
      <p className="mt-1 text-2xl font-semibold text-slate-100">{value}</p>
      {sub && <p className="mt-1 text-xs text-slate-500">{sub}</p>}
    </div>
  )
}

export function Banner({ kind, message }: { kind: 'error' | 'success'; message: string }) {
  const styles =
    kind === 'error'
      ? 'border-rose-800 bg-rose-950/60 text-rose-200'
      : 'border-emerald-800 bg-emerald-950/60 text-emerald-200'
  return <div className={`rounded-lg border px-4 py-2 text-sm ${styles}`}>{message}</div>
}

export function EmptyState({ message }: { message: string }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-8 text-center text-sm text-slate-400">
      {message}
    </div>
  )
}

export function LoadingState({ label = 'Loading live data...' }: { label?: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-8 text-center text-sm text-slate-400 animate-pulse">
      {label}
    </div>
  )
}

export function PageCard({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/80 p-5 space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-100">{title}</h2>
        {description && <p className="text-sm text-slate-400 mt-0.5">{description}</p>}
      </div>
      {children}
    </section>
  )
}
