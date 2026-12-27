import { apiRequest } from '@/lib/api-client'
import type {
  KnowledgeDocumentDetailResponse,
  KnowledgeDocumentListResponse,
  KnowledgeSearchRequest,
  KnowledgeSearchResponse,
} from './types'

export function getKnowledgeDocuments(
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<KnowledgeDocumentListResponse> {
  const searchParams = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })

  return apiRequest<KnowledgeDocumentListResponse>(
    `/api/v1/knowledge/documents?${searchParams.toString()}`,
    { method: 'GET', signal },
  )
}

export function getKnowledgeDocument(
  documentId: number,
  chunkPage: number,
  chunkPageSize: number,
  signal?: AbortSignal,
): Promise<KnowledgeDocumentDetailResponse> {
  const searchParams = new URLSearchParams({
    chunk_page: String(chunkPage),
    chunk_page_size: String(chunkPageSize),
  })

  return apiRequest<KnowledgeDocumentDetailResponse>(
    `/api/v1/knowledge/documents/${documentId}?${searchParams.toString()}`,
    { method: 'GET', signal },
  )
}

export function searchKnowledge(
  request: KnowledgeSearchRequest,
  signal?: AbortSignal,
): Promise<KnowledgeSearchResponse> {
  return apiRequest<KnowledgeSearchResponse>('/api/v1/knowledge/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
    signal,
  })
}
