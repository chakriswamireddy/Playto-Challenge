import client from './client'

export const fetchDashboard = (merchantId) =>
  client.get(`/merchants/${merchantId}/dashboard/`).then((r) => r.data)

export const fetchMerchants = () =>
  client.get('/merchants/').then((r) => r.data)
