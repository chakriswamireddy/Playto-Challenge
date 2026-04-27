# Playto Payout Engine — Frontend Implementation Plan

> Stack: React 18 · Vite · Tailwind CSS · TanStack Query · Axios · React Router v6

---

## Project Structure

```
playto-frontend/
├── public/
│   └── favicon.ico
├── src/
│   ├── api/
│   │   ├── client.js          # Axios instance with base URL
│   │   ├── merchants.js       # Merchant API calls
│   │   └── payouts.js         # Payout API calls
│   ├── components/
│   │   ├── ui/
│   │   │   ├── Badge.jsx      # Status badge (pending/processing/etc)
│   │   │   ├── Card.jsx
│   │   │   ├── Button.jsx
│   │   │   └── Spinner.jsx
│   │   ├── BalanceCard.jsx    # Available + held balance display
│   │   ├── LedgerTable.jsx    # Credits and debits history
│   │   ├── PayoutForm.jsx     # Request payout form
│   │   ├── PayoutTable.jsx    # Payout history with live status
│   │   └── MerchantSelector.jsx
│   ├── hooks/
│   │   ├── useDashboard.js    # TanStack Query for dashboard data
│   │   └── usePayoutMutation.js
│   ├── pages/
│   │   └── Dashboard.jsx      # Main page
│   ├── utils/
│   │   ├── currency.js        # paise → ₹ formatting
│   │   └── idempotency.js     # UUID v4 generator
│   ├── App.jsx
│   ├── main.jsx
│   └── index.css
├── .env.example
├── .env.local
├── index.html
├── tailwind.config.js
├── vite.config.js
└── package.json
```

---

## Environment Setup

### 1. Prerequisites

```bash
node --version   # 18+
npm --version    # 9+
```

### 2. Create Project

```bash
npm create vite@latest playto-frontend -- --template react
cd playto-frontend
npm install
```

### 3. Install Dependencies

```bash
# Core dependencies
npm install \
  @tanstack/react-query \
  axios \
  react-router-dom \
  uuid

# Tailwind
npm install -D tailwindcss postcss autoprefixer
npx tailwindcss init -p
```

**package.json (final dependencies)**
```json
{
  "dependencies": {
    "@tanstack/react-query": "^5.28.0",
    "@tanstack/react-query-devtools": "^5.28.0",
    "axios": "^1.6.8",
    "react": "^18.2.0",
    "react-dom": "^18.2.0",
    "react-router-dom": "^6.22.3",
    "uuid": "^9.0.0"
  },
  "devDependencies": {
    "@vitejs/plugin-react": "^4.2.1",
    "autoprefixer": "^10.4.18",
    "postcss": "^8.4.35",
    "tailwindcss": "^3.4.1",
    "vite": "^5.1.6"
  }
}
```

### 4. Tailwind Config

```js
// tailwind.config.js
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50:  '#f0f9ff',
          500: '#0ea5e9',
          600: '#0284c7',
          700: '#0369a1',
        }
      }
    }
  },
  plugins: [],
}
```

```css
/* src/index.css */
@tailwind base;
@tailwind components;
@tailwind utilities;

@layer base {
  body {
    @apply bg-gray-50 text-gray-900 antialiased;
  }
}
```

### 5. Environment Variables

```bash
cp .env.example .env.local
```

**.env.local**
```
VITE_API_BASE_URL=http://localhost:8000/api/v1
VITE_POLLING_INTERVAL_MS=3000
```

### 6. Vite Config

```js
// vite.config.js
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      }
    }
  }
})
```

### 7. Run Dev Server

```bash
npm run dev    # http://localhost:3000
```

---

## Phase 1 — API Layer

**Goal:** All backend calls in one place, easy to swap base URL.

### 1.1 Axios Client

```js
// src/api/client.js
import axios from 'axios'

const client = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL,
  headers: { 'Content-Type': 'application/json' },
  timeout: 10_000,
})

// Global error interceptor
client.interceptors.response.use(
  (res) => res,
  (err) => {
    console.error('[API Error]', err.response?.data || err.message)
    return Promise.reject(err)
  }
)

export default client
```

### 1.2 Merchant API

```js
// src/api/merchants.js
import client from './client'

export const fetchDashboard = (merchantId) =>
  client.get(`/merchants/${merchantId}/dashboard/`).then((r) => r.data)

export const fetchMerchants = () =>
  client.get('/merchants/').then((r) => r.data)
```

### 1.3 Payout API

```js
// src/api/payouts.js
import { v4 as uuidv4 } from 'uuid'
import client from './client'

export const createPayout = ({ merchantId, amountPaise, bankAccountId }) => {
  const idempotencyKey = uuidv4()   // fresh UUID per genuine attempt

  return client.post(
    '/payouts/',
    {
      merchant_id: merchantId,
      amount_paise: amountPaise,
      bank_account_id: bankAccountId,
    },
    {
      headers: { 'Idempotency-Key': idempotencyKey },
    }
  ).then((r) => r.data)
}

export const fetchPayout = (payoutId) =>
  client.get(`/payouts/${payoutId}/`).then((r) => r.data)
```

---

## Phase 2 — Utility Functions

### 2.1 Currency Formatting

```js
// src/utils/currency.js

/**
 * Convert paise (integer) to formatted Indian Rupees string.
 * 100_000 paise → "₹1,000.00"
 * Never use floating point arithmetic. Divide by 100 only for display.
 */
export function formatPaise(paise) {
  if (paise === null || paise === undefined) return '₹—'
  const rupees = paise / 100   // display-only division, not stored
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 2,
  }).format(rupees)
}

/**
 * Parse rupee string input to paise integer for API calls.
 * "1000.50" → 100050
 */
export function rupeesToPaise(rupeesStr) {
  const rupees = parseFloat(rupeesStr)
  if (isNaN(rupees) || rupees <= 0) return null
  return Math.round(rupees * 100)   // round to avoid float precision issues
}
```

---

## Phase 3 — Reusable UI Components

### 3.1 Status Badge

```jsx
// src/components/ui/Badge.jsx
const STATUS_STYLES = {
  pending:    'bg-yellow-100 text-yellow-800 border border-yellow-200',
  processing: 'bg-blue-100   text-blue-800   border border-blue-200',
  completed:  'bg-green-100  text-green-800  border border-green-200',
  failed:     'bg-red-100    text-red-800    border border-red-200',
}

const STATUS_LABELS = {
  pending:    '⏳ Pending',
  processing: '⚙️ Processing',
  completed:  '✅ Completed',
  failed:     '❌ Failed',
}

export default function Badge({ status }) {
  return (
    <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_STYLES[status] || ''}`}>
      {STATUS_LABELS[status] || status}
    </span>
  )
}
```

### 3.2 Card

```jsx
// src/components/ui/Card.jsx
export default function Card({ children, className = '' }) {
  return (
    <div className={`bg-white rounded-xl shadow-sm border border-gray-100 p-6 ${className}`}>
      {children}
    </div>
  )
}
```

### 3.3 Spinner

```jsx
// src/components/ui/Spinner.jsx
export default function Spinner({ size = 'md' }) {
  const sizeClass = size === 'sm' ? 'h-4 w-4' : 'h-8 w-8'
  return (
    <div className={`animate-spin rounded-full border-2 border-gray-300 border-t-brand-500 ${sizeClass}`} />
  )
}
```

---

## Phase 4 — Data Fetching Hooks

### 4.1 Dashboard Hook (with polling)

```js
// src/hooks/useDashboard.js
import { useQuery } from '@tanstack/react-query'
import { fetchDashboard } from '../api/merchants'

export function useDashboard(merchantId) {
  return useQuery({
    queryKey: ['dashboard', merchantId],
    queryFn: () => fetchDashboard(merchantId),
    enabled: !!merchantId,
    refetchInterval: parseInt(import.meta.env.VITE_POLLING_INTERVAL_MS) || 3000,
    staleTime: 1000,
  })
}
```

**Why polling:** SQS + Lambda processing is async. The payout status changes
in the background. Polling every 3 seconds gives live updates without needing WebSockets.

### 4.2 Payout Mutation Hook

```js
// src/hooks/usePayoutMutation.js
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { createPayout } from '../api/payouts'

export function usePayoutMutation(merchantId) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: createPayout,
    onSuccess: () => {
      // Immediately refetch dashboard to show updated balance + new payout
      queryClient.invalidateQueries({ queryKey: ['dashboard', merchantId] })
    },
  })
}
```

---

## Phase 5 — Feature Components

### 5.1 Balance Card

```jsx
// src/components/BalanceCard.jsx
import Card from './ui/Card'
import { formatPaise } from '../utils/currency'

export default function BalanceCard({ availablePaise, heldPaise, loading }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
      <Card>
        <p className="text-sm text-gray-500 mb-1">Available Balance</p>
        {loading ? (
          <div className="h-8 bg-gray-100 rounded animate-pulse w-32" />
        ) : (
          <p className="text-3xl font-bold text-gray-900">
            {formatPaise(availablePaise)}
          </p>
        )}
        <p className="text-xs text-gray-400 mt-2">Ready to withdraw</p>
      </Card>

      <Card>
        <p className="text-sm text-gray-500 mb-1">Held Balance</p>
        {loading ? (
          <div className="h-8 bg-gray-100 rounded animate-pulse w-32" />
        ) : (
          <p className="text-3xl font-bold text-yellow-600">
            {formatPaise(heldPaise)}
          </p>
        )}
        <p className="text-xs text-gray-400 mt-2">Locked in pending payouts</p>
      </Card>
    </div>
  )
}
```

### 5.2 Payout Request Form

```jsx
// src/components/PayoutForm.jsx
import { useState } from 'react'
import Card from './ui/Card'
import Spinner from './ui/Spinner'
import { rupeesToPaise, formatPaise } from '../utils/currency'
import { usePayoutMutation } from '../hooks/usePayoutMutation'

export default function PayoutForm({ merchantId, availablePaise }) {
  const [rupees, setRupees] = useState('')
  const [bankAccount, setBankAccount] = useState('')
  const [successMsg, setSuccessMsg] = useState(null)
  const [errorMsg, setErrorMsg] = useState(null)

  const mutation = usePayoutMutation(merchantId)

  const handleSubmit = async () => {
    setSuccessMsg(null)
    setErrorMsg(null)

    const amountPaise = rupeesToPaise(rupees)
    if (!amountPaise) {
      setErrorMsg('Enter a valid amount in rupees')
      return
    }
    if (!bankAccount.trim()) {
      setErrorMsg('Bank account ID is required')
      return
    }
    if (amountPaise > availablePaise) {
      setErrorMsg(`Insufficient balance. Available: ${formatPaise(availablePaise)}`)
      return
    }

    try {
      const result = await mutation.mutateAsync({
        merchantId,
        amountPaise,
        bankAccountId: bankAccount.trim(),
      })
      setSuccessMsg(`Payout requested! ID: ${result.id}`)
      setRupees('')
      setBankAccount('')
    } catch (err) {
      const msg = err.response?.data?.error || 'Payout request failed'
      setErrorMsg(msg)
    }
  }

  return (
    <Card>
      <h2 className="text-lg font-semibold text-gray-900 mb-4">Request Payout</h2>

      <div className="space-y-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Amount (₹)
          </label>
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400 font-medium">₹</span>
            <input
              type="number"
              min="1"
              step="0.01"
              value={rupees}
              onChange={(e) => setRupees(e.target.value)}
              placeholder="0.00"
              className="w-full pl-8 pr-4 py-2.5 border border-gray-200 rounded-lg text-sm
                         focus:outline-none focus:ring-2 focus:ring-brand-500 focus:border-transparent"
            />
          </div>
          {rupees && (
            <p className="text-xs text-gray-400 mt-1">
              = {rupeesToPaise(rupees)?.toLocaleString('en-IN')} paise
            </p>
          )}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Bank Account ID
          </label>
          <input
            type="text"
            value={bankAccount}
            onChange={(e) => setBankAccount(e.target.value)}
            placeholder="e.g. HDFC0001234"
            className="w-full px-3 py-2.5 border border-gray-200 rounded-lg text-sm
                       focus:outline-none focus:ring-2 focus:ring-brand-500 focus:border-transparent"
          />
        </div>

        {errorMsg && (
          <div className="text-sm text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">
            {errorMsg}
          </div>
        )}

        {successMsg && (
          <div className="text-sm text-green-700 bg-green-50 border border-green-100 rounded-lg px-3 py-2">
            {successMsg}
          </div>
        )}

        <button
          onClick={handleSubmit}
          disabled={mutation.isPending}
          className="w-full flex items-center justify-center gap-2 bg-brand-600 hover:bg-brand-700
                     text-white font-medium py-2.5 rounded-lg transition-colors
                     disabled:opacity-60 disabled:cursor-not-allowed"
        >
          {mutation.isPending ? (
            <><Spinner size="sm" /> Processing…</>
          ) : (
            'Request Payout'
          )}
        </button>
      </div>
    </Card>
  )
}
```

### 5.3 Payout History Table

```jsx
// src/components/PayoutTable.jsx
import Badge from './ui/Badge'
import { formatPaise } from '../utils/currency'

export default function PayoutTable({ payouts = [] }) {
  if (!payouts.length) {
    return (
      <div className="text-center py-10 text-gray-400 text-sm">
        No payouts yet. Request your first payout above.
      </div>
    )
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-gray-100">
            <th className="text-left py-3 px-4 font-medium text-gray-500">Payout ID</th>
            <th className="text-left py-3 px-4 font-medium text-gray-500">Amount</th>
            <th className="text-left py-3 px-4 font-medium text-gray-500">Bank Account</th>
            <th className="text-left py-3 px-4 font-medium text-gray-500">Status</th>
            <th className="text-left py-3 px-4 font-medium text-gray-500">Attempts</th>
            <th className="text-left py-3 px-4 font-medium text-gray-500">Date</th>
          </tr>
        </thead>
        <tbody>
          {payouts.map((p) => (
            <tr key={p.id} className="border-b border-gray-50 hover:bg-gray-50 transition-colors">
              <td className="py-3 px-4 font-mono text-xs text-gray-500">
                {p.id.slice(0, 8)}…
              </td>
              <td className="py-3 px-4 font-medium text-gray-900">
                {formatPaise(p.amount_paise)}
              </td>
              <td className="py-3 px-4 text-gray-600">{p.bank_account_id}</td>
              <td className="py-3 px-4">
                <Badge status={p.status} />
              </td>
              <td className="py-3 px-4 text-gray-500">{p.attempt_count || 1}</td>
              <td className="py-3 px-4 text-gray-400">
                {new Date(p.created_at).toLocaleString('en-IN', {
                  day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'
                })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
```

### 5.4 Ledger Table

```jsx
// src/components/LedgerTable.jsx
import { formatPaise } from '../utils/currency'

const ENTRY_LABELS = {
  credit:          { label: 'Customer Payment',   color: 'text-green-600' },
  debit_held:      { label: 'Payout Held',        color: 'text-yellow-600' },
  debit_settled:   { label: 'Payout Settled',     color: 'text-red-600' },
  debit_returned:  { label: 'Payout Returned',    color: 'text-blue-600' },
}

export default function LedgerTable({ entries = [] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-gray-100">
            <th className="text-left py-3 px-4 font-medium text-gray-500">Type</th>
            <th className="text-left py-3 px-4 font-medium text-gray-500">Description</th>
            <th className="text-right py-3 px-4 font-medium text-gray-500">Amount</th>
            <th className="text-left py-3 px-4 font-medium text-gray-500">Date</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((e) => {
            const meta = ENTRY_LABELS[e.entry_type] || { label: e.entry_type, color: 'text-gray-600' }
            const isPositive = e.amount_paise > 0
            return (
              <tr key={e.id} className="border-b border-gray-50 hover:bg-gray-50 transition-colors">
                <td className="py-3 px-4">
                  <span className={`text-xs font-medium ${meta.color}`}>{meta.label}</span>
                </td>
                <td className="py-3 px-4 text-gray-600 max-w-xs truncate">{e.description}</td>
                <td className={`py-3 px-4 text-right font-medium ${isPositive ? 'text-green-600' : 'text-red-600'}`}>
                  {isPositive ? '+' : ''}{formatPaise(e.amount_paise)}
                </td>
                <td className="py-3 px-4 text-gray-400 text-xs">
                  {new Date(e.created_at).toLocaleString('en-IN', {
                    day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'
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
```

### 5.5 Merchant Selector

```jsx
// src/components/MerchantSelector.jsx
import { useQuery } from '@tanstack/react-query'
import { fetchMerchants } from '../api/merchants'

export default function MerchantSelector({ value, onChange }) {
  const { data: merchants = [], isLoading } = useQuery({
    queryKey: ['merchants'],
    queryFn: fetchMerchants,
  })

  return (
    <select
      value={value || ''}
      onChange={(e) => onChange(e.target.value)}
      className="px-3 py-2 border border-gray-200 rounded-lg text-sm bg-white
                 focus:outline-none focus:ring-2 focus:ring-brand-500"
    >
      <option value="" disabled>{isLoading ? 'Loading…' : 'Select merchant'}</option>
      {merchants.map((m) => (
        <option key={m.id} value={m.id}>{m.name}</option>
      ))}
    </select>
  )
}
```

---

## Phase 6 — Dashboard Page

```jsx
// src/pages/Dashboard.jsx
import { useState } from 'react'
import Card from '../components/ui/Card'
import BalanceCard from '../components/BalanceCard'
import PayoutForm from '../components/PayoutForm'
import PayoutTable from '../components/PayoutTable'
import LedgerTable from '../components/LedgerTable'
import MerchantSelector from '../components/MerchantSelector'
import Spinner from '../components/ui/Spinner'
import { useDashboard } from '../hooks/useDashboard'

export default function Dashboard() {
  const [merchantId, setMerchantId] = useState(null)
  const { data, isLoading, isError, isFetching } = useDashboard(merchantId)

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white border-b border-gray-100 sticky top-0 z-10">
        <div className="max-w-6xl mx-auto px-4 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 bg-brand-600 rounded-lg flex items-center justify-center">
              <span className="text-white text-sm font-bold">P</span>
            </div>
            <span className="font-semibold text-gray-900">Playto Pay</span>
            <span className="text-gray-300">·</span>
            <span className="text-sm text-gray-500">Payout Engine</span>
          </div>

          <div className="flex items-center gap-3">
            {isFetching && !isLoading && (
              <div className="flex items-center gap-1.5 text-xs text-gray-400">
                <Spinner size="sm" /> Live
              </div>
            )}
            <MerchantSelector value={merchantId} onChange={setMerchantId} />
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 py-8 space-y-6">
        {!merchantId && (
          <div className="text-center py-20 text-gray-400">
            <p className="text-lg">Select a merchant to view their dashboard</p>
          </div>
        )}

        {merchantId && isLoading && (
          <div className="flex justify-center py-20">
            <Spinner />
          </div>
        )}

        {merchantId && isError && (
          <div className="text-center py-20 text-red-500">
            Failed to load dashboard. Check your connection.
          </div>
        )}

        {merchantId && data && (
          <>
            {/* Merchant Name */}
            <div>
              <h1 className="text-2xl font-bold text-gray-900">{data.merchant.name}</h1>
              <p className="text-sm text-gray-400">{data.merchant.email}</p>
            </div>

            {/* Balance Cards */}
            <BalanceCard
              availablePaise={data.available_balance_paise}
              heldPaise={data.held_balance_paise}
              loading={isLoading}
            />

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              {/* Payout Form */}
              <div className="lg:col-span-1">
                <PayoutForm
                  merchantId={merchantId}
                  availablePaise={data.available_balance_paise}
                />
              </div>

              {/* Ledger */}
              <div className="lg:col-span-2">
                <Card>
                  <h2 className="text-lg font-semibold text-gray-900 mb-4">
                    Recent Ledger Entries
                  </h2>
                  <LedgerTable entries={data.recent_entries} />
                </Card>
              </div>
            </div>

            {/* Payout History */}
            <Card>
              <div className="flex items-center justify-between mb-4">
                <h2 className="text-lg font-semibold text-gray-900">Payout History</h2>
                <span className="text-xs text-gray-400 bg-gray-100 px-2 py-1 rounded-full">
                  Auto-refreshes every 3s
                </span>
              </div>
              <PayoutTable payouts={data.recent_payouts} />
            </Card>
          </>
        )}
      </main>
    </div>
  )
}
```

---

## Phase 7 — App Entry Point

```jsx
// src/App.jsx
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ReactQueryDevtools } from '@tanstack/react-query-devtools'
import Dashboard from './pages/Dashboard'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 2,
      refetchOnWindowFocus: true,
    },
  },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Dashboard />
      {import.meta.env.DEV && <ReactQueryDevtools initialIsOpen={false} />}
    </QueryClientProvider>
  )
}
```

```jsx
// src/main.jsx
import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)
```

---

## Phase 8 — Deployment

### Deploy to Vercel (recommended for React)

```bash
npm install -g vercel
vercel

# Set environment variable in Vercel dashboard:
# VITE_API_BASE_URL = https://your-backend.onrender.com/api/v1
```

### vercel.json (for SPA routing)

```json
{
  "rewrites": [{ "source": "/(.*)", "destination": "/index.html" }]
}
```

### Build for production

```bash
npm run build
# outputs to dist/ — upload to Vercel/Netlify/any static host
```

---

## Key Design Decisions

| Decision | Reason |
|---|---|
| TanStack Query with polling (3s interval) | Payout status updates are async (Lambda). Polling gives live UI without WebSockets. |
| `rupeesToPaise` converts only at form submission | UI shows rupees, API always receives paise integers — no floats ever stored |
| Fresh UUID per form submit (not per component mount) | Idempotency key is tied to a genuine user intent. Retry = new key. |
| `isFetching` indicator in header | Shows user that data is refreshing without blocking the UI |
| Balance check on frontend before API call | UX guard only — backend enforces the real constraint with DB-level locking |

---

## Quick Reference — All Commands

```bash
# Install
npm install

# Dev
npm run dev

# Build
npm run build

# Preview build locally
npm run preview

# Deploy to Vercel
vercel --prod
```
