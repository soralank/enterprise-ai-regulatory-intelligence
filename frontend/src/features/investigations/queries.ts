import {
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { exceptionListQueryKey } from '@/features/exceptions/queries'
import { getInvestigation, startInvestigation } from './api'

export const investigationQueryKey = (investigationId: string) =>
  ['investigations', 'detail', investigationId] as const

export function useInvestigation(investigationId: string) {
  return useQuery({
    queryKey: investigationQueryKey(investigationId),
    queryFn: ({ signal }) => getInvestigation(investigationId, signal),
    enabled: Boolean(investigationId),
    retry: false,
  })
}

export function useStartInvestigation() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: startInvestigation,
    retry: false,
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: exceptionListQueryKey,
      })
    },
  })
}
