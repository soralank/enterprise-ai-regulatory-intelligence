import { apiRequest } from '@/lib/api-client'
import type {
  ExceptionListQuery,
  ExceptionListResponse,
} from './types'

export async function getExceptionList(
  query: ExceptionListQuery,
  signal?: AbortSignal,
): Promise<ExceptionListResponse> {
  const searchParams = new URLSearchParams({
    page: String(query.page ?? 1),
    page_size: String(query.page_size ?? 50),
  })

  for (const key of [
    'error_code',
    'severity',
    'investigation_status',
  ] as const) {
    const value = query[key]
    if (value !== undefined && value.length > 0) {
      searchParams.set(key, value)
    }
  }

  return apiRequest<ExceptionListResponse>(
    `/api/v1/exceptions?${searchParams.toString()}`,
    { method: 'GET', signal },
  )
}
