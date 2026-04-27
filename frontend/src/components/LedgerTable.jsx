import { formatPaise } from '../utils/currency'

const ENTRY_META = {
  credit:         { label: 'Customer Payment', color: 'text-green-700 bg-green-50', sign: '+' },
  debit_held:     { label: 'Payout Held',      color: 'text-yellow-700 bg-yellow-50', sign: '-' },
  debit_settled:  { label: 'Payout Settled',   color: 'text-red-700 bg-red-50', sign: '-' },
  debit_returned: { label: 'Payout Returned',  color: 'text-sky-700 bg-sky-50', sign: '+' },
}

function EmptyState() {
  return (
    <div className="text-center py-10 text-sm text-gray-400">
      No ledger entries found
    </div>
  )
}

export default function LedgerTable({ entries = [] }) {
  if (!entries.length) return <EmptyState />

  return (
    <div className="overflow-x-auto -mx-6 px-6">
      <table className="w-full text-sm min-w-[500px]">
        <thead>
          <tr className="border-b border-gray-100">
            {['Type', 'Description', 'Amount', 'Date'].map((h) => (
              <th
                key={h}
                className={`py-3 px-3 text-xs font-semibold text-gray-400 uppercase tracking-wide ${h === 'Amount' ? 'text-right' : 'text-left'}`}
              >
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-50">
          {entries.map((e) => {
            const meta = ENTRY_META[e.entry_type] || { label: e.entry_type, color: 'text-gray-600 bg-gray-50', sign: '' }
            const isPositive = e.entry_type === 'credit' || e.entry_type === 'debit_returned'
            return (
              <tr key={e.id} className="hover:bg-gray-50/70 transition-colors">
                <td className="py-3 px-3">
                  <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${meta.color}`}>
                    {meta.label}
                  </span>
                </td>
                <td className="py-3 px-3 text-gray-500 max-w-xs truncate text-xs">
                  {e.description || '—'}
                </td>
                <td className={`py-3 px-3 text-right font-semibold tabular-nums ${isPositive ? 'text-green-600' : 'text-red-600'}`}>
                  {isPositive ? '+' : '-'}{formatPaise(Math.abs(e.amount_paise))}
                </td>
                <td className="py-3 px-3 text-gray-400 text-xs whitespace-nowrap">
                  {new Date(e.created_at).toLocaleString('en-IN', {
                    day: '2-digit',
                    month: 'short',
                    hour: '2-digit',
                    minute: '2-digit',
                  })}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
