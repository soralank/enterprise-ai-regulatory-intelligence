import { apiRequest } from '@/lib/api-client'
import type {
  DashboardSummaryQuery,
  DashboardSummaryResponse,
} from './types'

export async function getDashboardSummary(
  query: DashboardSummaryQuery = {},
  signal?: AbortSignal,
): Promise<DashboardSummaryResponse> {
  const searchParams = new URLSearchParams({
    recent_limit: String(query.recent_limit ?? 10),
  })

  if (query.from) {
    searchParams.set('from', query.from)
  }
  if (query.to) {
    searchParams.set('to', query.to)
  }

  return apiRequest<DashboardSummaryResponse>(
    `/api/v1/dashboard/summary?${searchParams.toString()}`,
    { method: 'GET', signal },
  )
}
