import { useState } from 'react'
import Card from './ui/Card'
import Button from './ui/Button'
import { rupeesToPaise, formatPaise } from '../utils/currency'
import { usePayoutMutation } from '../hooks/usePayoutMutation'

export default function PayoutForm({ merchantId, availablePaise }) {
  const [rupees, setRupees] = useState('')
  const [bankAccount, setBankAccount] = useState('')
  const [successMsg, setSuccessMsg] = useState(null)
  const [errorMsg, setErrorMsg] = useState(null)

  const mutation = usePayoutMutation(merchantId)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSuccessMsg(null)
    setErrorMsg(null)

    const amountPaise = rupeesToPaise(rupees)
    if (!amountPaise) {
      setErrorMsg('Enter a valid amount in rupees (greater than 0)')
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
      const detail = err.response?.data
      const msg =
        detail?.error ||
        detail?.detail ||
        detail?.non_field_errors?.[0] ||
        'Payout request failed. Please try again.'
      setErrorMsg(msg)
    }
  }

  const previewPaise = rupeesToPaise(rupees)

  return (
    <Card>
      <h2 className="text-lg font-semibold text-gray-900 mb-4">Request Payout</h2>

      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Amount (₹)
          </label>
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400 font-medium select-none">
              ₹
            </span>
            <input
              type="number"
              min="1"
              step="0.01"
              value={rupees}
              onChange={(e) => setRupees(e.target.value)}
              placeholder="0.00"
              className="w-full pl-8 pr-4 py-2.5 border border-gray-200 rounded-lg text-sm
                         focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent
                         [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
            />
          </div>
          {previewPaise && (
            <p className="text-xs text-gray-400 mt-1">
              = {previewPaise.toLocaleString('en-IN')} paise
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
                       focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent"
          />
        </div>

        {errorMsg && (
          <div className="text-sm text-red-700 bg-red-50 border border-red-100 rounded-lg px-3 py-2 flex items-start gap-2">
            <span className="mt-0.5 shrink-0">⚠</span>
            <span>{errorMsg}</span>
          </div>
        )}

        {successMsg && (
          <div className="text-sm text-green-700 bg-green-50 border border-green-100 rounded-lg px-3 py-2 flex items-start gap-2">
            <span className="mt-0.5 shrink-0">✓</span>
            <span>{successMsg}</span>
          </div>
        )}

        <Button
          type="submit"
          loading={mutation.isPending}
          className="w-full"
        >
          Request Payout
        </Button>
      </form>

      <p className="text-xs text-gray-400 mt-3 text-center">
        Available: <span className="font-medium text-gray-600">{formatPaise(availablePaise)}</span>
      </p>
    </Card>
  )
}
