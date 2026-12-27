import { apiRequest } from '@/lib/api-client'
import type { InvestigationResult } from './types'

export function startInvestigation(
  exceptionId: string,
): Promise<InvestigationResult> {
  return apiRequest<InvestigationResult>(
    `/api/v1/exceptions/${encodeURIComponent(exceptionId)}/investigate`,
    { method: 'POST' },
  )
}

export function getInvestigation(
  investigationId: string,
  signal?: AbortSignal,
): Promise<InvestigationResult> {
  return apiRequest<InvestigationResult>(
    `/api/v1/investigations/${encodeURIComponent(investigationId)}`,
    { method: 'GET', signal },
  )
}
