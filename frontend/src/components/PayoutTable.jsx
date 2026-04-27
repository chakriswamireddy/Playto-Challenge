import Badge from './ui/Badge'
import { formatPaise } from '../utils/currency'

function EmptyState() {
  return (
    <div className="text-center py-12">
      <div className="w-12 h-12 bg-gray-100 rounded-full flex items-center justify-center mx-auto mb-3">
        <svg className="w-6 h-6 text-gray-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
            d="M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
        </svg>
      </div>
      <p className="text-sm text-gray-400">No payouts yet</p>
      <p className="text-xs text-gray-300 mt-1">Request your first payout above</p>
    </div>
  )
}

export default function PayoutTable({ payouts = [] }) {
  if (!payouts.length) return <EmptyState />

  return (
    <div className="overflow-x-auto -mx-6 px-6">
      <table className="w-full text-sm min-w-[600px]">
        <thead>
          <tr className="border-b border-gray-100">
            {['Payout ID', 'Amount', 'Bank Account', 'Status', 'Attempts', 'Date'].map((h) => (
              <th key={h} className="text-left py-3 px-3 text-xs font-semibold text-gray-400 uppercase tracking-wide">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-50">
          {payouts.map((p) => (
            <tr key={p.id} className="hover:bg-gray-50/70 transition-colors group">
              <td className="py-3 px-3 font-mono text-xs text-gray-400 group-hover:text-gray-600">
                <span title={p.id}>{p.id.slice(0, 8)}…</span>
              </td>
              <td className="py-3 px-3 font-semibold text-gray-900 tabular-nums">
                {formatPaise(p.amount_paise)}
              </td>
              <td className="py-3 px-3 text-gray-600 font-mono text-xs">{p.bank_account_id}</td>
              <td className="py-3 px-3">
                <Badge status={p.status} />
              </td>
              <td className="py-3 px-3 text-center text-gray-500 text-xs">
                {p.attempt_count ?? 1}
              </td>
              <td className="py-3 px-3 text-gray-400 text-xs whitespace-nowrap">
                {new Date(p.created_at).toLocaleString('en-IN', {
                  day: '2-digit',
                  month: 'short',
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
