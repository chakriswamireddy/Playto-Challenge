import { useMutation, useQueryClient } from '@tanstack/react-query'
import { createPayout } from '../api/payouts'

export function usePayoutMutation(merchantId) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: createPayout,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['dashboard', merchantId] })
    },
  })
}
