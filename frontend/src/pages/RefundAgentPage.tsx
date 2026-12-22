import { useState } from 'react'

interface Message {
  role: 'user' | 'assistant'
  text: string
  meta?: string
}

export default function RefundAgentPage() {
  const [sessionId] = useState(() => `sess-${crypto.randomUUID().slice(0, 8)}`)
  const [input, setInput] = useState('I want a refund for order ORD-1001')
  const [confirmed, setConfirmed] = useState(false)
  const [messages, setMessages] = useState<Message[]>([])

  const sendMessage = async () => {
    if (!input.trim()) return
    const text = input.trim()
    setMessages((prev) => [...prev, { role: 'user', text }])
    setInput('')
    try {
      const resp = await fetch('http://localhost:8004/v1/refunds/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, message: text, confirmed }),
      })
      const data = await resp.json()
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: data.reply || data.status,
          meta: `model=${data.model || 'n/a'} | trace=${data.trace_id || 'n/a'} | latency=${data.latency_ms ?? 0}ms`,
        },
      ])
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: 'Could not reach Refund Agent service at http://localhost:8004.',
        },
      ])
    }
  }

  return (
    <section className="space-y-4">
      <div className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-2">
        <h2 className="text-lg font-semibold text-slate-100">Refund Resolution Agent (Demo)</h2>
        <p className="text-sm text-slate-400">
          All LLM requests route exclusively through{' '}
          <code className="text-rose-300">POST /v1/chat/completions</code>. Refunds are simulated.
          Try orders: <code>ORD-1001</code> (eligible), <code>ORD-1002</code> (expired),{' '}
          <code>ORD-1003</code> (in transit), <code>ORD-1004</code> (already refunded).
        </p>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3 min-h-[220px]">
        {messages.map((m, i) => (
          <div
            key={i}
            className={`p-3 rounded text-sm ${
              m.role === 'user' ? 'bg-slate-800 ml-12' : 'bg-slate-950 border border-slate-800 mr-12'
            }`}
          >
            <p className="font-medium text-xs text-slate-400 mb-1 uppercase">{m.role}</p>
            <p>{m.text}</p>
            {m.meta && <p className="text-[11px] text-rose-300 mt-1">{m.meta}</p>}
          </div>
        ))}
        {messages.length === 0 && (
          <p className="text-sm text-slate-500">Send a refund request below to start.</p>
        )}
      </div>

      <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
          placeholder="Ask for a refund..."
        />
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
          />
          Customer Confirmed
        </label>
        <button
          onClick={sendMessage}
          className="rounded bg-rose-600 px-4 py-2 text-sm font-medium hover:bg-rose-500"
        >
          Send
        </button>
      </div>
    </section>
  )
}
