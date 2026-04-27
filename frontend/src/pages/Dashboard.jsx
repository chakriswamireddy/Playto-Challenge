import { useState } from 'react'
import Card from '../components/ui/Card'
import Spinner from '../components/ui/Spinner'
import BalanceCard from '../components/BalanceCard'
import PayoutForm from '../components/PayoutForm'
import PayoutTable from '../components/PayoutTable'
import LedgerTable from '../components/LedgerTable'
import MerchantSelector from '../components/MerchantSelector'
import { useDashboard } from '../hooks/useDashboard'

function LiveIndicator() {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-gray-400">
      <span className="relative flex h-2 w-2">
        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75" />
        <span className="relative inline-flex rounded-full h-2 w-2 bg-green-400" />
      </span>
      Live
    </span>
  )
}

export default function Dashboard() {
  const [merchantId, setMerchantId] = useState(null)
  const { data, isLoading, isError, isFetching } = useDashboard(merchantId)

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white border-b border-gray-100 sticky top-0 z-10 shadow-sm/50">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 bg-sky-600 rounded-lg flex items-center justify-center shrink-0">
              <span className="text-white text-sm font-bold">P</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="font-semibold text-gray-900">Playto Pay</span>
              <span className="text-gray-300 hidden sm:inline">·</span>
              <span className="text-sm text-gray-400 hidden sm:inline">Payout Engine</span>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {isFetching && !isLoading && <LiveIndicator />}
            <MerchantSelector value={merchantId} onChange={setMerchantId} />
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 sm:px-6 py-8 space-y-6">
        {/* Empty state */}
        {!merchantId && (
          <div className="text-center py-24">
            <div className="w-16 h-16 bg-sky-50 rounded-2xl flex items-center justify-center mx-auto mb-4">
              <svg className="w-8 h-8 text-sky-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                  d="M3 10h18M7 15h1m4 0h1m-7 4h12a3 3 0 003-3V8a3 3 0 00-3-3H6a3 3 0 00-3 3v8a3 3 0 003 3z" />
              </svg>
            </div>
            <h2 className="text-xl font-semibold text-gray-700">Select a merchant</h2>
            <p className="text-sm text-gray-400 mt-1">Choose a merchant from the dropdown to view their payout dashboard</p>
          </div>
        )}

        {/* Loading state */}
        {merchantId && isLoading && (
          <div className="flex flex-col items-center justify-center py-24 gap-3">
            <Spinner size="lg" />
            <p className="text-sm text-gray-400">Loading dashboard…</p>
          </div>
        )}

        {/* Error state */}
        {merchantId && isError && (
          <div className="text-center py-24">
            <div className="w-16 h-16 bg-red-50 rounded-2xl flex items-center justify-center mx-auto mb-4">
              <svg className="w-8 h-8 text-red-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                  d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
              </svg>
            </div>
            <h2 className="text-xl font-semibold text-gray-700">Failed to load</h2>
            <p className="text-sm text-gray-400 mt-1">Could not connect to the server. Check your connection and try again.</p>
          </div>
        )}

        {/* Dashboard content */}
        {merchantId && data && (
          <>
            {/* Merchant identity */}
            <div className="flex items-center justify-between">
              <div>
                <h1 className="text-2xl font-bold text-gray-900">{data.merchant.name}</h1>
                <p className="text-sm text-gray-400">{data.merchant.email}</p>
              </div>
              <span className="text-xs text-gray-400 bg-gray-100 px-2.5 py-1 rounded-full hidden sm:block">
                Auto-refreshes every 3s
              </span>
            </div>

            {/* Balance overview */}
            <BalanceCard
              availablePaise={data.available_balance_paise}
              heldPaise={data.held_balance_paise}
              loading={isLoading}
            />

            {/* Form + Ledger */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <div className="lg:col-span-1">
                <PayoutForm
                  merchantId={merchantId}
                  availablePaise={data.available_balance_paise}
                />
              </div>
              <div className="lg:col-span-2">
                <Card className="h-full">
                  <h2 className="text-base font-semibold text-gray-900 mb-4">Recent Ledger Entries</h2>
                  <LedgerTable entries={data.recent_entries} />
                </Card>
              </div>
            </div>

            {/* Payout history */}
            <Card>
              <div className="flex items-center justify-between mb-4">
                <h2 className="text-base font-semibold text-gray-900">Payout History</h2>
                {isFetching && !isLoading && <LiveIndicator />}
              </div>
              <PayoutTable payouts={data.recent_payouts} />
            </Card>
          </>
        )}
      </main>

      {/* Footer */}
      <footer className="border-t border-gray-100 bg-white mt-12">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-4 text-center text-xs text-gray-400">
          Playto Pay · Payout Engine Dashboard
        </div>
      </footer>
    </div>
  )
}
