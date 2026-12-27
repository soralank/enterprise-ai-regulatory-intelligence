import { useQuery } from '@tanstack/react-query'
import { getDashboardSummary } from './api'
import type { DashboardSummaryQuery } from './types'

export const dashboardSummaryQueryKey = ['dashboard', 'summary'] as const

export function useDashboardSummary(query: DashboardSummaryQuery) {
  return useQuery({
    queryKey: [
      ...dashboardSummaryQueryKey,
      {
        from: query.from ?? null,
        to: query.to ?? null,
        recent_limit: query.recent_limit ?? 10,
      },
    ],
    queryFn: ({ signal }) => getDashboardSummary(query, signal),
    retry: false,
  })
}
