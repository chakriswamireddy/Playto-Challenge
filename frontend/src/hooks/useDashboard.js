import { useQuery } from '@tanstack/react-query'
import { fetchDashboard } from '../api/merchants'

export function useDashboard(merchantId) {
  const pollingMs = parseInt(import.meta.env.VITE_POLLING_INTERVAL_MS)
  return useQuery({
    queryKey: ['dashboard', merchantId],
    queryFn: () => fetchDashboard(merchantId),
    enabled: !!merchantId,
    refetchInterval: pollingMs > 0 ? pollingMs : false,
    staleTime: 1000,
  })
}
