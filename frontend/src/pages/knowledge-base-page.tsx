import {
  AlertCircle,
  BookOpenText,
  ChevronLeft,
  ChevronRight,
  FileText,
  LoaderCircle,
  RefreshCw,
  Search,
} from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { ApiError } from '@/lib/api-client'
import {
  useKnowledgeDocument,
  useKnowledgeDocuments,
  useKnowledgeSearch,
} from '@/features/knowledge-base/queries'
import type {
  KnowledgeDocumentStatus,
  KnowledgeRetrievalMode,
  KnowledgeSearchRequest,
  KnowledgeSearchResult,
} from '@/features/knowledge-base/types'

const DOCUMENT_PAGE_SIZE = 10
const CHUNK_PAGE_SIZE = 10
const SEARCH_LIMIT = 10

const dateTimeFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'short',
})

const retrievalModeLabels: Record<KnowledgeRetrievalMode, string> = {
  semantic: 'Semantic',
  keyword: 'Keyword',
  hybrid: 'Hybrid',
}

const statusStyles: Record<KnowledgeDocumentStatus, string> = {
  pending: 'bg-slate-100 text-slate-700',
  processing: 'bg-amber-50 text-amber-800 ring-amber-600/20',
  completed: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  failed: 'bg-red-50 text-red-700 ring-red-600/20',
}

function formatDateTime(value: string | null): string {
  if (value === null) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : dateTimeFormatter.format(date)
}

function getErrorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

function QueryError({
  error,
  fallback,
  onRetry,
  retrying = false,
}: {
  error: unknown
  fallback: string
  onRetry: () => void
  retrying?: boolean
}) {
  return (
    <div
      aria-live="polite"
      className="flex flex-col gap-4 rounded-lg border border-red-200 bg-red-50 p-4 sm:flex-row sm:items-center sm:justify-between"
      role="alert"
    >
      <div className="flex items-start gap-3">
        <AlertCircle
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-red-700"
          size={18}
        />
        <p className="text-sm leading-6 text-red-900">
          {getErrorMessage(error, fallback)}
        </p>
      </div>
      <Button
        className="shrink-0"
        disabled={retrying}
        onClick={onRetry}
        size="sm"
        variant="outline"
      >
        <RefreshCw aria-hidden="true" size={14} />
        Retry
      </Button>
    </div>
  )
}

function Pagination({
  page,
  totalPages,
  totalCount,
  isFetching,
  onPageChange,
}: {
  page: number
  totalPages: number
  totalCount: number
  isFetching: boolean
  onPageChange: (page: number) => void
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 px-4 py-3">
      <p aria-live="polite" className="text-xs text-slate-500">
        {totalCount === 0
          ? 'No documents'
          : `Page ${page} of ${totalPages} · ${totalCount} documents`}
        {isFetching && ' · Updating'}
      </p>
      <div className="flex items-center gap-2">
        <Button
          aria-label="Previous document page"
          disabled={page <= 1 || isFetching}
          onClick={() => onPageChange(page - 1)}
          size="sm"
          variant="outline"
        >
          <ChevronLeft aria-hidden="true" size={15} />
          Previous
        </Button>
        <Button
          aria-label="Next document page"
          disabled={totalPages === 0 || page >= totalPages || isFetching}
          onClick={() => onPageChange(page + 1)}
          size="sm"
          variant="outline"
        >
          Next
          <ChevronRight aria-hidden="true" size={15} />
        </Button>
      </div>
    </div>
  )
}

function ChunkPagination({
  page,
  totalPages,
  isFetching,
  onPageChange,
}: {
  page: number
  totalPages: number
  isFetching: boolean
  onPageChange: (page: number) => void
}) {
  return (
    <div className="flex items-center justify-between border-t border-slate-100 pt-3">
      <p aria-live="polite" className="text-xs text-slate-500">
        Chunk page {page} of {totalPages}
        {isFetching && ' · Updating'}
      </p>
      <div className="flex gap-2">
        <Button
          aria-label="Previous chunk page"
          disabled={page <= 1 || isFetching}
          onClick={() => onPageChange(page - 1)}
          size="sm"
          variant="outline"
        >
          <ChevronLeft aria-hidden="true" size={15} />
        </Button>
        <Button
          aria-label="Next chunk page"
          disabled={totalPages === 0 || page >= totalPages || isFetching}
          onClick={() => onPageChange(page + 1)}
          size="sm"
          variant="outline"
        >
          <ChevronRight aria-hidden="true" size={15} />
        </Button>
      </div>
    </div>
  )
}

function StatusBadge({ status }: { status: KnowledgeDocumentStatus }) {
  return (
    <span
      className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset ${statusStyles[status]}`}
    >
      {status}
    </span>
  )
}

function EmptyState({
  icon,
  title,
  description,
}: {
  icon: ReactNode
  title: string
  description: string
}) {
  return (
    <div className="flex min-h-40 flex-col items-center justify-center px-6 py-10 text-center">
      <div className="mb-3 flex size-10 items-center justify-center rounded-full bg-slate-100 text-slate-600">
        {icon}
      </div>
      <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      <p className="mt-1 max-w-md text-sm leading-6 text-slate-600">
        {description}
      </p>
    </div>
  )
}

function RelevanceScores({
  result,
}: {
  result: KnowledgeSearchResult
}) {
  const scores = [
    result.similarity === null
      ? null
      : `Cosine similarity ${result.similarity.toFixed(2)}`,
    result.keyword_score === null
      ? null
      : `Keyword overlap ${result.keyword_score.toFixed(2)}`,
    result.rrf_score === null
      ? null
      : `RRF ranking score ${result.rrf_score.toFixed(4)}`,
  ].filter((score): score is string => score !== null)

  if (scores.length === 0) {
    return null
  }

  return (
    <div className="flex flex-wrap gap-2" aria-label="Available relevance scores">
      {scores.map((score) => (
        <span
          className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600"
          key={score}
        >
          {score}
        </span>
      ))}
    </div>
  )
}

export function KnowledgeBasePage() {
  const [documentPage, setDocumentPage] = useState(1)
  const [selectedDocumentId, setSelectedDocumentId] = useState<number | null>(
    null,
  )
  const [chunkPage, setChunkPage] = useState(1)
  const [searchText, setSearchText] = useState('')
  const [searchMode, setSearchMode] =
    useState<KnowledgeRetrievalMode>('hybrid')
  const [submittedSearch, setSubmittedSearch] =
    useState<KnowledgeSearchRequest | null>(null)

  const documentsQuery = useKnowledgeDocuments(
    documentPage,
    DOCUMENT_PAGE_SIZE,
  )
  const documentQuery = useKnowledgeDocument(
    selectedDocumentId,
    chunkPage,
    CHUNK_PAGE_SIZE,
  )
  const searchQuery = useKnowledgeSearch(submittedSearch)

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const query = searchText.trim()
    if (!query) {
      return
    }
    setSubmittedSearch({ query, mode: searchMode, limit: SEARCH_LIMIT })
  }

  function selectDocument(documentId: number) {
    setSelectedDocumentId(documentId)
    setChunkPage(1)
  }

  return (
    <>
      <PageHeader
        description="Browse indexed regulatory guidance and search the existing knowledge corpus."
        title="Knowledge Base"
      />

      <section
        aria-label="Knowledge search"
        className="mb-6 rounded-xl border border-slate-200 bg-white p-5 md:p-6"
      >
        <div className="mb-4 flex items-start gap-3">
          <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
            <Search aria-hidden="true" size={17} />
          </div>
          <div>
            <h2 className="text-base font-semibold text-slate-950">
              Search knowledge
            </h2>
            <p className="mt-1 text-sm leading-6 text-slate-600">
              Search uses the selected existing retrieval mode. Scores are
              mode-specific; reciprocal-rank fusion scores are ranking values,
              not probabilities.
            </p>
          </div>
        </div>

        <form
          className="grid gap-3 md:grid-cols-[minmax(0,1fr)_180px_auto]"
          onSubmit={submitSearch}
        >
          <label className="block">
            <span className="sr-only">Search query</span>
            <input
              className="h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 outline-none placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
              onChange={(event) => setSearchText(event.target.value)}
              placeholder="Search a reporting concept or exception…"
              type="search"
              value={searchText}
            />
          </label>
          <label className="block">
            <span className="sr-only">Retrieval mode</span>
            <select
              className="h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
              onChange={(event) =>
                setSearchMode(event.target.value as KnowledgeRetrievalMode)
              }
              value={searchMode}
            >
              {Object.entries(retrievalModeLabels).map(([mode, label]) => (
                <option key={mode} value={mode}>
                  {label} retrieval
                </option>
              ))}
            </select>
          </label>
          <Button disabled={!searchText.trim() || searchQuery.isFetching}>
            <Search aria-hidden="true" size={15} />
            Search
          </Button>
        </form>

        {submittedSearch && (
          <div className="mt-5 border-t border-slate-100 pt-5">
            {searchQuery.isPending ? (
              <div
                aria-live="polite"
                className="flex items-center gap-2 text-sm text-slate-600"
                role="status"
              >
                <LoaderCircle
                  aria-hidden="true"
                  className="animate-spin"
                  size={16}
                />
                Searching with {retrievalModeLabels[submittedSearch.mode].toLowerCase()}{' '}
                retrieval…
              </div>
            ) : searchQuery.isError ? (
              <QueryError
                error={searchQuery.error}
                fallback="The knowledge search failed."
                onRetry={() => void searchQuery.refetch()}
                retrying={searchQuery.isFetching}
              />
            ) : searchQuery.data?.items.length === 0 ? (
              <EmptyState
                description="Try a different query or retrieval mode."
                icon={<Search aria-hidden="true" size={18} />}
                title="No matching evidence found"
              />
            ) : searchQuery.data ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Search results
                  </h3>
                  <span className="text-xs text-slate-500">
                    {searchQuery.data.items.length} passages ·{' '}
                    {retrievalModeLabels[searchQuery.data.mode]} retrieval
                  </span>
                </div>
                {searchQuery.data.items.map((result) => (
                  <article
                    className="rounded-lg border border-slate-200 p-4"
                    key={result.chunk_id}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <button
                          className="text-left text-sm font-semibold text-slate-900 underline decoration-slate-300 underline-offset-2 hover:text-slate-700"
                          onClick={() =>
                            selectDocument(result.document_id)
                          }
                          type="button"
                        >
                          {result.document_title}
                        </button>
                        <p className="mt-1 break-all font-mono text-xs text-slate-500">
                          {result.source_uri ?? 'Source unavailable'}
                        </p>
                        <p className="mt-1 text-xs text-slate-600">
                          Section: {result.section_path ?? 'Not recorded'}
                        </p>
                      </div>
                      <span className="shrink-0 rounded bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-600">
                        Chunk {result.chunk_id}
                      </span>
                    </div>
                    <blockquote className="mt-4 border-l-2 border-slate-200 pl-3 text-sm leading-6 text-slate-700">
                      {result.content}
                    </blockquote>
                    <div className="mt-3">
                      <RelevanceScores result={result} />
                    </div>
                  </article>
                ))}
              </div>
            ) : null}
          </div>
        )}
      </section>

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        <section
          aria-label="Knowledge documents"
          className="overflow-hidden rounded-xl border border-slate-200 bg-white"
        >
          <div className="border-b border-slate-200 px-5 py-4">
            <div className="flex items-start gap-3">
              <BookOpenText
                aria-hidden="true"
                className="mt-0.5 text-slate-500"
                size={18}
              />
              <div>
                <h2 className="text-base font-semibold text-slate-950">
                  Documents
                </h2>
                <p className="mt-1 text-sm text-slate-600">
                  Indexed source documents and ingestion metadata.
                </p>
              </div>
            </div>
          </div>

          {documentsQuery.isPending ? (
            <div
              aria-live="polite"
              className="flex min-h-48 items-center justify-center gap-2 text-sm text-slate-600"
              role="status"
            >
              <LoaderCircle
                aria-hidden="true"
                className="animate-spin"
                size={17}
              />
              Loading documents…
            </div>
          ) : documentsQuery.isError ? (
            <div className="p-4">
              <QueryError
                error={documentsQuery.error}
                fallback="The document catalogue could not be loaded."
                onRetry={() => void documentsQuery.refetch()}
                retrying={documentsQuery.isFetching}
              />
            </div>
          ) : documentsQuery.data.items.length === 0 ? (
            <EmptyState
              description="Documents will appear here after they have been ingested by the backend."
              icon={<FileText aria-hidden="true" size={18} />}
              title="No knowledge documents"
            />
          ) : (
            <>
              <div className="divide-y divide-slate-100">
                {documentsQuery.data.items.map((document) => {
                  const selected =
                    selectedDocumentId === document.document_id
                  return (
                    <button
                      aria-pressed={selected}
                      className={`block w-full px-5 py-4 text-left transition-colors hover:bg-slate-50 ${selected ? 'bg-slate-50' : 'bg-white'}`}
                      key={document.document_id}
                      onClick={() => selectDocument(document.document_id)}
                      type="button"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                          <span className="block truncate text-sm font-semibold text-slate-900">
                            {document.title}
                          </span>
                          <span className="mt-1 block break-all font-mono text-xs text-slate-500">
                            {document.source_uri ?? document.source_key}
                          </span>
                        </div>
                        <StatusBadge status={document.status} />
                      </div>
                      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                        <span>{document.document_type}</span>
                        <span>{document.chunk_count} chunks</span>
                        <span>
                          Ingested {formatDateTime(document.ingested_at)}
                        </span>
                      </div>
                    </button>
                  )
                })}
              </div>
              <Pagination
                isFetching={documentsQuery.isFetching}
                onPageChange={setDocumentPage}
                page={documentsQuery.data.page}
                totalCount={documentsQuery.data.total_count}
                totalPages={documentsQuery.data.total_pages}
              />
            </>
          )}
        </section>

        <section
          aria-label="Document details and chunks"
          className="overflow-hidden rounded-xl border border-slate-200 bg-white"
        >
          <div className="border-b border-slate-200 px-5 py-4">
            <h2 className="text-base font-semibold text-slate-950">
              Document details
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Document metadata and its stored chunks are shown separately from
              search evidence.
            </p>
          </div>

          {selectedDocumentId === null ? (
            <EmptyState
              description="Choose a document from the catalogue to inspect its metadata and chunks."
              icon={<FileText aria-hidden="true" size={18} />}
              title="Select a document"
            />
          ) : documentQuery.isPending ? (
            <div
              aria-live="polite"
              className="flex min-h-48 items-center justify-center gap-2 text-sm text-slate-600"
              role="status"
            >
              <LoaderCircle
                aria-hidden="true"
                className="animate-spin"
                size={17}
              />
              Loading document details…
            </div>
          ) : documentQuery.isError ? (
            <div className="p-4">
              <QueryError
                error={documentQuery.error}
                fallback="Document details could not be loaded."
                onRetry={() => void documentQuery.refetch()}
                retrying={documentQuery.isFetching}
              />
            </div>
          ) : documentQuery.data ? (
            <div className="space-y-5 p-5">
              <div>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <h3 className="break-words text-base font-semibold text-slate-900">
                      {documentQuery.data.document.title}
                    </h3>
                    <p className="mt-1 break-all font-mono text-xs text-slate-500">
                      Document ID {documentQuery.data.document.document_id}
                    </p>
                  </div>
                  <StatusBadge status={documentQuery.data.document.status} />
                </div>
                <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
                  <div className="min-w-0">
                    <dt className="text-xs text-slate-500">Source</dt>
                    <dd className="mt-1 break-all font-mono text-xs text-slate-700">
                      {documentQuery.data.document.source_uri ??
                        documentQuery.data.document.source_key}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Document type</dt>
                    <dd className="mt-1 text-slate-700">
                      {documentQuery.data.document.document_type}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Version</dt>
                    <dd className="mt-1 break-all font-mono text-xs text-slate-700">
                      {documentQuery.data.document.document_version}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Created</dt>
                    <dd className="mt-1 text-slate-700">
                      {formatDateTime(documentQuery.data.document.created_at)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Ingested</dt>
                    <dd className="mt-1 text-slate-700">
                      {formatDateTime(documentQuery.data.document.ingested_at)}
                    </dd>
                  </div>
                </dl>
              </div>

              <div className="border-t border-slate-100 pt-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Chunks
                  </h3>
                  <span className="text-xs text-slate-500">
                    {documentQuery.data.chunks.total_count} total
                  </span>
                </div>
                {documentQuery.data.chunks.items.length === 0 ? (
                  <p className="rounded-lg bg-slate-50 px-4 py-5 text-sm text-slate-600">
                    No chunks are associated with this document.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {documentQuery.data.chunks.items.map((chunk) => (
                      <article
                        className="rounded-lg border border-slate-200 p-4"
                        key={chunk.chunk_id}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono text-xs font-medium text-slate-700">
                            Chunk {chunk.chunk_id} · index {chunk.chunk_index}
                          </span>
                          <span className="text-xs text-slate-500">
                            {chunk.token_count === null
                              ? 'Token count unavailable'
                              : `${chunk.token_count} tokens`}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          Section: {chunk.section_path ?? 'Not recorded'}
                        </p>
                        <p className="mt-3 whitespace-pre-line text-sm leading-6 text-slate-700">
                          {chunk.content}
                        </p>
                      </article>
                    ))}
                    <ChunkPagination
                      isFetching={documentQuery.isFetching}
                      onPageChange={setChunkPage}
                      page={documentQuery.data.chunks.page}
                      totalPages={documentQuery.data.chunks.total_pages}
                    />
                  </div>
                )}
              </div>
            </div>
          ) : null}
        </section>
      </div>
    </>
  )
}
