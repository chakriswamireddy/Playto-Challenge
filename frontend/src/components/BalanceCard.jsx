import Card from './ui/Card'
import { formatPaise } from '../utils/currency'

function SkeletonAmount() {
  return <div className="h-9 bg-gray-100 rounded-lg animate-pulse w-36 mt-1" />
}

export default function BalanceCard({ availablePaise, heldPaise, loading }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
      <Card className="relative overflow-hidden">
        <div className="absolute top-0 right-0 w-24 h-24 bg-green-50 rounded-bl-full opacity-60" />
        <p className="text-sm font-medium text-gray-500 mb-1">Available Balance</p>
        {loading ? (
          <SkeletonAmount />
        ) : (
          <p className="text-3xl font-bold text-gray-900 tabular-nums">
            {formatPaise(availablePaise)}
          </p>
        )}
        <p className="text-xs text-gray-400 mt-2">Ready to withdraw</p>
        <div className="absolute bottom-3 right-4 w-2.5 h-2.5 rounded-full bg-green-400 shadow-sm shadow-green-200" />
      </Card>

      <Card className="relative overflow-hidden">
        <div className="absolute top-0 right-0 w-24 h-24 bg-yellow-50 rounded-bl-full opacity-60" />
        <p className="text-sm font-medium text-gray-500 mb-1">Held Balance</p>
        {loading ? (
          <SkeletonAmount />
        ) : (
          <p className="text-3xl font-bold text-yellow-600 tabular-nums">
            {formatPaise(heldPaise)}
          </p>
        )}
        <p className="text-xs text-gray-400 mt-2">Locked in pending payouts</p>
        <div className="absolute bottom-3 right-4 w-2.5 h-2.5 rounded-full bg-yellow-400 shadow-sm shadow-yellow-200" />
      </Card>
    </div>
  )
}
