export type KnowledgeDocumentStatus =
  | 'pending'
  | 'processing'
  | 'completed'
  | 'failed'

export type KnowledgeRetrievalMode = 'semantic' | 'keyword' | 'hybrid'

export type KnowledgeDocumentSummary = {
  document_id: number
  source_key: string
  document_version: string
  title: string
  source_uri: string | null
  document_type: string
  status: KnowledgeDocumentStatus
  chunk_count: number
  created_at: string
  ingested_at: string | null
}

export type KnowledgeDocumentListResponse = {
  items: KnowledgeDocumentSummary[]
  page: number
  page_size: number
  total_count: number
  total_pages: number
}

export type KnowledgeChunk = {
  chunk_id: number
  chunk_index: number
  section_path: string | null
  content: string
  token_count: number | null
  created_at: string
}

export type KnowledgeChunkListResponse = {
  items: KnowledgeChunk[]
  page: number
  page_size: number
  total_count: number
  total_pages: number
}

export type KnowledgeDocumentDetailResponse = {
  document: KnowledgeDocumentSummary
  chunks: KnowledgeChunkListResponse
}

export type KnowledgeSearchRequest = {
  query: string
  mode: KnowledgeRetrievalMode
  limit: number
}

export type KnowledgeSearchResult = {
  chunk_id: number
  document_id: number
  document_title: string
  section_path: string | null
  source_uri: string | null
  content: string
  similarity: number | null
  keyword_score: number | null
  rrf_score: number | null
}

export type KnowledgeSearchResponse = {
  mode: KnowledgeRetrievalMode
  items: KnowledgeSearchResult[]
}
