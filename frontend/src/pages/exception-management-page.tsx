import { useRef, useState } from 'react'
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Circle,
  LoaderCircle,
  RotateCw,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { useStartInvestigation } from '@/features/investigations/queries'
import { ApiError } from '@/lib/api-client'
import { useExceptionList } from '@/features/exceptions/queries'
import type { ExceptionListQuery } from '@/features/exceptions/types'
import { Link, useNavigate } from 'react-router-dom'

type ExceptionFilters = Pick<
  ExceptionListQuery,
  'error_code' | 'severity' | 'investigation_status'
>
type FilterKey = keyof ExceptionFilters

const dateTimeFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'short',
})

function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTimeFormatter.format(date)
}

function getStatusStyles(status: string): string {
  if (status === 'COMPLETED') {
    return 'bg-emerald-50 text-emerald-700 ring-emerald-600/20'
  }
  if (status === 'NOT_RECORDED') {
    return 'bg-amber-50 text-amber-800 ring-amber-700/20'
  }
  return 'bg-slate-100 text-slate-700 ring-slate-600/15'
}

function getStatusLabel(status: string): string {
  if (status === 'COMPLETED') return 'Completed'
  if (status === 'NOT_RECORDED') return 'Not recorded'
  return status
}

function getSubmissionErrorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return 'The investigation could not be submitted. Refresh the exception queue before trying again.'
  }

  if (error.status === 404) {
    return 'This exception was not found. Refresh the queue to check its latest persisted status.'
  }
  if (error.status === 502) {
    return `${error.message} The investigation was not completed; you can retry it manually.`
  }
  if (error.status === 503) {
    return `${error.message} Check the investigation service configuration before retrying.`
  }
  if (error.status === null) {
    return `${error.message} Refresh the queue before retrying because the request outcome could not be confirmed.`
  }

  return error.message
}

function FilterField({
  children,
  htmlFor,
  label,
}: {
  children: React.ReactNode
  htmlFor: string
  label: string
}) {
  return (
    <div className="min-w-0">
      <label
        className="mb-1.5 block text-xs font-medium text-slate-600"
        htmlFor={htmlFor}
      >
        {label}
      </label>
      {children}
    </div>
  )
}

const filterControlClass =
  'h-10 w-full rounded-md border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition focus:border-slate-400 focus:ring-2 focus:ring-slate-300/60'

export function ExceptionManagementPage() {
  const navigate = useNavigate()
  const submissionLock = useRef(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(50)
  const [filters, setFilters] = useState<ExceptionFilters>({})
  const investigationMutation = useStartInvestigation()

  const query = useExceptionList({
    page,
    page_size: pageSize,
    ...filters,
  })

  function updateFilter(key: FilterKey, value: string) {
    setFilters((current) => ({
      ...current,
      [key]: value || undefined,
    }))
    setPage(1)
  }

  function clearFilters() {
    setFilters({})
    setPage(1)
  }

  const data = query.data
  const items = data?.items ?? []
  const totalCount = data?.total_count ?? 0
  const totalPages = data?.total_pages ?? 0
  const hasActiveFilters = Object.values(filters).some(Boolean)
  const firstResult = totalCount === 0 ? 0 : (page - 1) * pageSize + 1
  const lastResult = Math.min(page * pageSize, totalCount)
  const errorMessage =
    query.error instanceof ApiError
      ? query.error.message
      : 'The exception list could not be loaded. Please try again.'
  const submissionError =
    investigationMutation.isError
      ? getSubmissionErrorMessage(investigationMutation.error)
      : null
  const canRetrySubmission =
    investigationMutation.error instanceof ApiError &&
    (investigationMutation.error.status === 502 ||
      investigationMutation.error.status === 503)
  const failedExceptionId = investigationMutation.variables

  function startInvestigation(exceptionId: string) {
    if (submissionLock.current || investigationMutation.isPending) {
      return
    }

    submissionLock.current = true
    investigationMutation.reset()
    investigationMutation.mutate(exceptionId, {
      onSuccess: (result) => {
        navigate(
          `/investigations/${encodeURIComponent(result.investigation_id)}`,
        )
      },
      onSettled: () => {
        submissionLock.current = false
      },
    })
  }

  return (
    <>
      <PageHeader
        description="Review persisted reporting exceptions, prioritize remediation, and track investigation status."
        title="Exception Management"
      />

      <section
        aria-labelledby="exception-filters-heading"
        className="mb-5 rounded-xl border border-slate-200 bg-white p-4 md:p-5"
      >
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2
              className="text-sm font-semibold text-slate-900"
              id="exception-filters-heading"
            >
              Filters
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Filters match the exact values recorded by the API.
            </p>
          </div>
          <Button
            disabled={!hasActiveFilters}
            onClick={clearFilters}
            size="sm"
            variant="ghost"
          >
            Clear filters
          </Button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <FilterField htmlFor="error-code-filter" label="Error code">
            <input
              autoComplete="off"
              className={filterControlClass}
              id="error-code-filter"
              onChange={(event) =>
                updateFilter('error_code', event.currentTarget.value)
              }
              placeholder="Filter by error code"
              type="search"
              value={filters.error_code ?? ''}
            />
          </FilterField>

          <FilterField htmlFor="severity-filter" label="Severity">
            <select
              className={filterControlClass}
              id="severity-filter"
              onChange={(event) =>
                updateFilter('severity', event.currentTarget.value)
              }
              value={filters.severity ?? ''}
            >
              <option value="">All severities</option>
              <option value="ERROR">Error</option>
            </select>
          </FilterField>

          <FilterField
            htmlFor="investigation-status-filter"
            label="Investigation status"
          >
            <select
              className={filterControlClass}
              id="investigation-status-filter"
              onChange={(event) =>
                updateFilter(
                  'investigation_status',
                  event.currentTarget.value,
                )
              }
              value={filters.investigation_status ?? ''}
            >
              <option value="">All statuses</option>
              <option value="NOT_RECORDED">Not recorded</option>
              <option value="COMPLETED">Completed</option>
            </select>
          </FilterField>
        </div>
      </section>

      {query.isError && !data ? (
        <section
          aria-live="polite"
          className="rounded-xl border border-red-200 bg-white p-6 md:p-8"
          role="alert"
        >
          <div className="flex size-10 items-center justify-center rounded-full bg-red-50 text-red-700">
            <AlertCircle aria-hidden="true" size={20} />
          </div>
          <h2 className="mt-4 text-base font-semibold text-slate-900">
            Unable to load exceptions
          </h2>
          <p className="mt-2 max-w-2xl break-words text-sm leading-6 text-slate-600">
            {errorMessage}
          </p>
          <Button
            className="mt-5"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
            size="sm"
          >
            <RotateCw aria-hidden="true" size={15} />
            Retry
          </Button>
        </section>
      ) : query.isPending ? (
        <section
          aria-live="polite"
          className="flex min-h-56 items-center justify-center rounded-xl border border-slate-200 bg-white"
          role="status"
        >
          <div className="flex items-center gap-3 text-sm text-slate-600">
            <LoaderCircle
              aria-hidden="true"
              className="animate-spin text-slate-500"
              size={18}
            />
            Loading exception queue…
          </div>
        </section>
      ) : (
        <>
          {submissionError && (
            <section
              aria-live="polite"
              className="mb-5 flex flex-wrap items-start justify-between gap-4 rounded-lg border border-red-200 bg-red-50 px-4 py-4"
              role="alert"
            >
              <div className="flex min-w-0 flex-1 items-start gap-3">
                <AlertCircle
                  aria-hidden="true"
                  className="mt-0.5 shrink-0 text-red-700"
                  size={18}
                />
                <div>
                  <h2 className="text-sm font-semibold text-red-900">
                    Investigation request failed
                  </h2>
                  <p className="mt-1 break-words text-sm leading-6 text-red-800">
                    {submissionError}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap gap-2 pl-7 sm:pl-0">
                <Button
                  onClick={() => void query.refetch()}
                  size="sm"
                  variant="outline"
                >
                  Refresh exception queue
                </Button>
                {canRetrySubmission && failedExceptionId && (
                  <Button
                    disabled={investigationMutation.isPending}
                    onClick={() => startInvestigation(failedExceptionId)}
                    size="sm"
                  >
                    Retry investigation
                  </Button>
                )}
              </div>
            </section>
          )}

          {query.isError && (
            <div
              aria-live="polite"
              className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3"
              role="alert"
            >
              <p className="text-sm text-red-800">{errorMessage}</p>
              <Button
                disabled={query.isFetching}
                onClick={() => void query.refetch()}
                size="sm"
                variant="outline"
              >
                <RotateCw aria-hidden="true" size={14} />
                Retry
              </Button>
            </div>
          )}

          <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-4 md:px-5">
              <div aria-live="polite" className="text-sm text-slate-600">
                {query.isFetching && data ? (
                  <span className="inline-flex items-center gap-2">
                    <LoaderCircle
                      aria-hidden="true"
                      className="animate-spin"
                      size={14}
                    />
                    Updating results
                  </span>
                ) : (
                  <>
                    <span className="font-semibold text-slate-900">
                      {totalCount.toLocaleString()}
                    </span>{' '}
                    {totalCount === 1 ? 'exception' : 'exceptions'}
                  </>
                )}
              </div>
              <p className="text-xs font-medium text-slate-500">
                Newest first
              </p>
            </div>

            {items.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[1260px] border-collapse text-left text-sm">
                  <caption className="sr-only">
                    Persisted reporting exceptions, newest first
                  </caption>
                  <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="px-4 py-3 md:px-5" scope="col">
                        Message ID
                      </th>
                      <th className="px-4 py-3" scope="col">
                        Exception ID
                      </th>
                      <th className="px-4 py-3" scope="col">
                        Error
                      </th>
                      <th className="px-4 py-3" scope="col">
                        Severity
                      </th>
                      <th className="px-4 py-3" scope="col">
                        UTI
                      </th>
                      <th className="px-4 py-3" scope="col">
                        Created
                      </th>
                      <th className="px-4 py-3" scope="col">
                        Investigation
                      </th>
                      <th className="px-4 py-3" scope="col">
                        Investigation ID
                      </th>
                      <th className="px-4 py-3" scope="col">
                        Action
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {items.map((item) => (
                      <tr
                        className="align-top transition-colors hover:bg-slate-50/70"
                        key={item.message_error_id}
                      >
                        <td className="whitespace-nowrap px-4 py-4 font-mono text-xs font-medium text-slate-800 md:px-5">
                          {item.message_id}
                        </td>
                        <td className="max-w-40 break-all px-4 py-4 font-mono text-xs text-slate-600">
                          {item.exception_id ?? (
                            <span className="font-sans text-slate-400">—</span>
                          )}
                        </td>
                        <td className="max-w-72 px-4 py-4">
                          <p className="font-mono text-xs font-semibold text-slate-900">
                            {item.error_code}
                          </p>
                          <p className="mt-1 whitespace-normal text-xs leading-5 text-slate-600">
                            {item.description}
                          </p>
                          {item.field && (
                            <p className="mt-1 text-[11px] text-slate-400">
                              Field: {item.field}
                            </p>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-4 py-4">
                          <span
                            className={
                              item.severity === 'ERROR'
                                ? 'inline-flex items-center gap-1.5 rounded-full bg-red-50 px-2.5 py-1 text-xs font-semibold text-red-700 ring-1 ring-inset ring-red-600/15'
                                : 'inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 ring-1 ring-inset ring-slate-600/15'
                            }
                          >
                            <Circle
                              aria-hidden="true"
                              className={
                                item.severity === 'ERROR'
                                  ? 'fill-red-500 text-red-500'
                                  : 'fill-slate-400 text-slate-400'
                              }
                              size={7}
                            />
                            {item.severity}
                          </span>
                        </td>
                        <td className="max-w-52 break-all px-4 py-4 font-mono text-xs font-medium text-slate-800">
                          {item.uti ?? (
                            <span className="font-sans font-normal text-slate-400">
                              —
                            </span>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-4 py-4 text-xs text-slate-600">
                          {formatDateTime(item.created_at)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-4">
                          <span
                            className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset ${getStatusStyles(item.investigation_status)}`}
                            title={
                              item.investigation_status === 'NOT_RECORDED'
                                ? 'No related investigation row is persisted; this does not indicate whether an attempt was made.'
                                : undefined
                            }
                          >
                            {getStatusLabel(item.investigation_status)}
                          </span>
                        </td>
                        <td className="max-w-40 break-all px-4 py-4 font-mono text-xs text-slate-600">
                          {item.investigation_id ?? (
                            <span className="font-sans text-slate-400">—</span>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-4 py-4">
                          {item.investigation_id ? (
                            <Button asChild size="sm" variant="outline">
                              <Link
                                to={`/investigations/${encodeURIComponent(item.investigation_id)}`}
                              >
                                View investigation
                              </Link>
                            </Button>
                          ) : (
                            <Button
                              disabled={
                                investigationMutation.isPending ||
                                item.exception_id === null
                              }
                              onClick={() => {
                                if (item.exception_id) {
                                  startInvestigation(item.exception_id)
                                }
                              }}
                              size="sm"
                              title={
                                item.exception_id === null
                                  ? 'An exception ID is required to start an investigation.'
                                  : undefined
                              }
                            >
                              {investigationMutation.isPending &&
                              investigationMutation.variables ===
                                item.exception_id
                                ? 'Investigating…'
                                : 'Investigate'}
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div
                aria-live="polite"
                className="flex min-h-64 flex-col items-center justify-center px-6 py-10 text-center"
                role="status"
              >
                <div className="flex size-11 items-center justify-center rounded-full bg-slate-100 text-slate-500">
                  <AlertCircle aria-hidden="true" size={20} />
                </div>
                <h2 className="mt-4 text-sm font-semibold text-slate-900">
                  {hasActiveFilters
                    ? 'No exceptions match these filters'
                    : 'No exceptions to display'}
                </h2>
                <p className="mt-1 max-w-md text-sm leading-6 text-slate-500">
                  {hasActiveFilters
                    ? 'Try adjusting or clearing the selected filters.'
                    : 'Persisted reporting exceptions will appear here.'}
                </p>
                {hasActiveFilters && (
                  <Button
                    className="mt-4"
                    onClick={clearFilters}
                    size="sm"
                    variant="outline"
                  >
                    Clear filters
                  </Button>
                )}
              </div>
            )}

            <div className="flex flex-col gap-3 border-t border-slate-200 px-4 py-3 sm:flex-row sm:items-center sm:justify-between md:px-5">
              <p className="text-xs text-slate-500">
                Showing {firstResult.toLocaleString()}–
                {lastResult.toLocaleString()} of {totalCount.toLocaleString()}
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-xs text-slate-600">
                  Rows per page
                  <select
                    className="h-8 rounded-md border border-slate-200 bg-white px-2 text-xs text-slate-700 outline-none focus:border-slate-400 focus:ring-2 focus:ring-slate-300/60"
                    onChange={(event) => {
                      setPageSize(Number(event.currentTarget.value))
                      setPage(1)
                    }}
                    value={pageSize}
                  >
                    <option value={10}>10</option>
                    <option value={25}>25</option>
                    <option value={50}>50</option>
                  </select>
                </label>
                <div className="flex items-center gap-1">
                  <Button
                    aria-label="Previous page"
                    disabled={page <= 1 || query.isFetching}
                    onClick={() => setPage((current) => current - 1)}
                    size="icon"
                    variant="outline"
                  >
                    <ChevronLeft aria-hidden="true" size={16} />
                  </Button>
                  <span className="min-w-24 text-center text-xs text-slate-600">
                    {totalPages > 0 ? `Page ${page} of ${totalPages}` : 'No pages'}
                  </span>
                  <Button
                    aria-label="Next page"
                    disabled={page >= totalPages || query.isFetching}
                    onClick={() => setPage((current) => current + 1)}
                    size="icon"
                    variant="outline"
                  >
                    <ChevronRight aria-hidden="true" size={16} />
                  </Button>
                </div>
              </div>
            </div>
          </section>
        </>
      )}
    </>
  )
}
