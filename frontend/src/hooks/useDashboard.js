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
