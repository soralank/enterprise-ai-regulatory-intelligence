import { keepPreviousData, useQuery } from '@tanstack/react-query'
import {
  getKnowledgeDocument,
  getKnowledgeDocuments,
  searchKnowledge,
} from './api'
import type { KnowledgeSearchRequest } from './types'

export const knowledgeDocumentListQueryKey = ['knowledge', 'documents'] as const

const knowledgeDocumentQueryKey = (
  documentId: number | null,
  chunkPage: number,
  chunkPageSize: number,
) =>
  [
    'knowledge',
    'document',
    documentId,
    { chunkPage, chunkPageSize },
  ] as const

const knowledgeSearchQueryKey = (request: KnowledgeSearchRequest | null) =>
  ['knowledge', 'search', request] as const

export function useKnowledgeDocuments(page: number, pageSize: number) {
  return useQuery({
    queryKey: [...knowledgeDocumentListQueryKey, { page, pageSize }],
    queryFn: ({ signal }) => getKnowledgeDocuments(page, pageSize, signal),
    placeholderData: keepPreviousData,
    retry: false,
  })
}

export function useKnowledgeDocument(
  documentId: number | null,
  chunkPage: number,
  chunkPageSize: number,
) {
  return useQuery({
    queryKey: knowledgeDocumentQueryKey(
      documentId,
      chunkPage,
      chunkPageSize,
    ),
    queryFn: ({ signal }) => {
      if (documentId === null) {
        throw new Error('A document must be selected before loading details.')
      }
      return getKnowledgeDocument(
        documentId,
        chunkPage,
        chunkPageSize,
        signal,
      )
    },
    enabled: documentId !== null,
    retry: false,
  })
}

export function useKnowledgeSearch(
  request: KnowledgeSearchRequest | null,
) {
  return useQuery({
    queryKey: knowledgeSearchQueryKey(request),
    queryFn: ({ signal }) => {
      if (request === null) {
        throw new Error('A search request is required.')
      }
      return searchKnowledge(request, signal)
    },
    enabled: request !== null,
    retry: false,
  })
}
