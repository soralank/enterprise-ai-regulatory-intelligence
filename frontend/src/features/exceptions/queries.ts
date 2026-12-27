import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { getExceptionList } from './api'
import type { ExceptionListQuery } from './types'

export const exceptionListQueryKey = ['exceptions', 'list'] as const

const exceptionListKey = (query: ExceptionListQuery) =>
  [
    ...exceptionListQueryKey,
    {
      page: query.page ?? 1,
      page_size: query.page_size ?? 50,
      error_code: query.error_code ?? null,
      severity: query.severity ?? null,
      investigation_status: query.investigation_status ?? null,
    },
  ] as const

export function useExceptionList(query: ExceptionListQuery) {
  return useQuery({
    queryKey: exceptionListKey(query),
    queryFn: ({ signal }) => getExceptionList(query, signal),
    placeholderData: keepPreviousData,
  })
}
