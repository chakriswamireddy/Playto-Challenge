import { v4 as uuidv4 } from 'uuid'
import client from './client'

export const createPayout = ({ merchantId, amountPaise, bankAccountId }) => {
  const idempotencyKey = uuidv4()

  return client
    .post(
      '/payouts/',
      {
        merchant_id: merchantId,
        amount_paise: amountPaise,
        bank_account_id: bankAccountId,
      },
      {
        headers: { 'Idempotency-Key': idempotencyKey },
      }
    )
    .then((r) => r.data)
}

export const fetchPayout = (payoutId) =>
  client.get(`/payouts/${payoutId}/`).then((r) => r.data)
