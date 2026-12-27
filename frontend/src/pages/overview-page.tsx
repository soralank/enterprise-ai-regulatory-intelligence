import {
  lazy,
  Suspense,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import {
  ArrowRight,
  BookOpenText,
  BriefcaseBusiness,
  ChartNoAxesCombined,
  ClipboardList,
  RotateCw,
  WalletCards,
  type LucideIcon,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { buildDashboardDateRange } from '@/features/dashboard/date-range'
import { useDashboardSummary } from '@/features/dashboard/queries'
import type {
  DashboardStatusCount,
  DashboardSummaryQuery,
} from '@/features/dashboard/types'
import type { ExceptionListItem } from '@/features/exceptions/types'
import { ApiError } from '@/lib/api-client'

const DashboardCharts = lazy(
  () => import('@/features/dashboard/dashboard-charts'),
)

const numberFormatter = new Intl.NumberFormat()
const dateTimeFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'UTC',
})

const workspaceAreas = [
  {
    title: 'Exception Management',
    description: 'Review and prioritize reporting data quality exceptions.',
    to: '/exceptions',
    icon: ClipboardList,
  },
  {
    title: 'Investigations',
    description: 'Open completed investigations and supporting evidence.',
    to: '/investigations',
    icon: BriefcaseBusiness,
  },
  {
    title: 'Knowledge Base',
    description: 'Explore guidance and knowledge used during investigations.',
    to: '/knowledge-base',
    icon: BookOpenText,
  },
]

const controlClass =
  'h-10 rounded-md border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none focus:border-slate-400 focus:ring-2 focus:ring-slate-300/60'

function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : `${dateTimeFormatter.format(date)} UTC`
}

function formatCount(value: number): string {
  return numberFormatter.format(value)
}

function statusStyles(status: string): string {
  const normalizedStatus = status.toUpperCase()
  if (normalizedStatus === 'COMPLETED') {
    return 'bg-emerald-50 text-emerald-700 ring-emerald-600/20'
  }
  if (
    ['NOT_RECORDED', 'FAILED', 'ERROR', 'CRITICAL', 'HIGH'].includes(
      normalizedStatus,
    )
  ) {
    return 'bg-rose-50 text-rose-700 ring-rose-600/20'
  }
  if (['WARNING', 'MEDIUM'].includes(normalizedStatus)) {
    return 'bg-amber-50 text-amber-800 ring-amber-700/20'
  }
  return 'bg-slate-100 text-slate-700 ring-slate-600/15'
}

function StatusBreakdown({
  emptyLabel,
  items,
}: {
  emptyLabel: string
  items: DashboardStatusCount[]
}) {
  if (items.length === 0) {
    return <p className="text-xs text-slate-500">{emptyLabel}</p>
  }

  return (
    <ul className="mt-3 space-y-2" aria-label="Status breakdown">
      {items.map(({ status, count }) => (
        <li
          className="flex items-center justify-between gap-3 text-xs"
          key={status}
        >
          <span
            className={`inline-flex rounded-full px-2 py-1 font-medium ring-1 ring-inset ${statusStyles(status)}`}
          >
            {status.replaceAll('_', ' ')}
          </span>
          <span className="font-semibold tabular-nums text-slate-700">
            {formatCount(count)}
          </span>
        </li>
      ))}
    </ul>
  )
}

function MetricCard({
  children,
  icon: Icon,
  label,
  value,
}: {
  children: ReactNode
  icon: LucideIcon
  label: string
  value: number
}) {
  return (
    <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 md:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-xs font-medium text-slate-500">{label}</h2>
          <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 tabular-nums">
            {formatCount(value)}
          </p>
        </div>
        <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-slate-100 text-slate-600">
          <Icon aria-hidden="true" size={18} />
        </span>
      </div>
      <div className="mt-4 border-t border-slate-100 pt-3">{children}</div>
    </section>
  )
}

function DashboardLoading() {
  return (
    <div aria-label="Loading dashboard summary" role="status">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-5">
        {Array.from({ length: 5 }, (_, index) => (
          <div
            className="h-36 animate-pulse rounded-xl border border-slate-200 bg-white"
            key={index}
          />
        ))}
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        {Array.from({ length: 2 }, (_, index) => (
          <div
            className="h-80 animate-pulse rounded-xl border border-slate-200 bg-white"
            key={`chart-${index}`}
          />
        ))}
      </div>
      <p className="sr-only">Loading dashboard summary…</p>
    </div>
  )
}

function DashboardChartsLoading() {
  return (
    <div
      aria-label="Loading dashboard charts"
      className="grid gap-4 xl:grid-cols-2"
      role="status"
    >
      {['Submission activity', 'Exception and investigation activity'].map(
        (title) => (
          <section
            className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 md:p-5"
            key={title}
          >
            <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
            <div className="mt-4 h-64 animate-pulse rounded-md bg-slate-50" />
          </section>
        ),
      )}
      <p className="sr-only">Loading dashboard charts…</p>
    </div>
  )
}

function DashboardError({
  onRetry,
  message,
}: {
  onRetry: () => void
  message: string
}) {
  return (
    <section
      aria-labelledby="dashboard-error-heading"
      className="rounded-xl border border-rose-200 bg-white p-6"
      role="alert"
    >
      <h2
        className="text-sm font-semibold text-slate-900"
        id="dashboard-error-heading"
      >
        Dashboard summary unavailable
      </h2>
      <p className="mt-2 text-sm text-slate-600">{message}</p>
      <Button className="mt-4 gap-2" onClick={onRetry} size="sm" variant="outline">
        <RotateCw aria-hidden="true" size={15} />
        Retry
      </Button>
    </section>
  )
}

function SeverityBreakdown({
  items,
}: {
  items: { severity: string; count: number }[]
}) {
  if (items.length === 0) {
    return <p className="text-xs text-slate-500">No recorded exceptions.</p>
  }

  return (
    <ul className="mt-3 space-y-2" aria-label="Exception severity breakdown">
      {items.map(({ severity, count }) => (
        <li
          className="flex items-center justify-between gap-3 text-xs"
          key={severity}
        >
          <span
            className={`inline-flex rounded-full px-2 py-1 font-medium ring-1 ring-inset ${statusStyles(severity)}`}
          >
            {severity}
          </span>
          <span className="font-semibold tabular-nums text-slate-700">
            {formatCount(count)}
          </span>
        </li>
      ))}
    </ul>
  )
}

function RecentExceptions({
  items,
}: {
  items: ExceptionListItem[]
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 p-4 md:p-5">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            Recent exceptions
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Persisted exception records from the selected reporting period.
          </p>
        </div>
        <Link
          className="text-xs font-medium text-slate-700 underline-offset-4 hover:underline"
          to="/exceptions"
        >
          Open exception queue
        </Link>
      </div>

      {items.length === 0 ? (
        <p className="px-5 py-8 text-center text-sm text-slate-500">
          No recent exceptions in this reporting period.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-[900px] w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-4 py-3" scope="col">
                  Severity
                </th>
                <th className="px-4 py-3" scope="col">
                  Exception
                </th>
                <th className="px-4 py-3" scope="col">
                  Description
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
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((item) => (
                <tr key={item.message_error_id}>
                  <td className="px-4 py-3 align-top">
                    <span
                      className={`inline-flex rounded-full px-2 py-1 text-xs font-medium ring-1 ring-inset ${statusStyles(item.severity)}`}
                    >
                      {item.severity}
                    </span>
                  </td>
                  <td className="px-4 py-3 align-top">
                    <p className="font-medium text-slate-900">
                      {item.error_code}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      {item.exception_id ?? `Message error ${item.message_error_id}`}
                    </p>
                  </td>
                  <td className="max-w-sm px-4 py-3 align-top text-slate-600">
                    {item.description}
                    {item.field && (
                      <p className="mt-1 text-xs text-slate-500">
                        Field: {item.field}
                      </p>
                    )}
                  </td>
                  <td className="px-4 py-3 align-top font-mono text-xs text-slate-700">
                    {item.uti ?? '—'}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 align-top text-xs text-slate-600">
                    {formatDateTime(item.created_at)}
                  </td>
                  <td className="px-4 py-3 align-top">
                    <span
                      className={`inline-flex rounded-full px-2 py-1 text-xs font-medium ring-1 ring-inset ${statusStyles(item.investigation_status)}`}
                      title={
                        item.investigation_status === 'NOT_RECORDED'
                          ? 'No related investigation row is persisted; this does not indicate whether an attempt was made.'
                          : undefined
                      }
                    >
                      {item.investigation_status.replaceAll('_', ' ')}
                    </span>
                    {item.investigation_id && (
                      <Link
                        className="mt-2 block text-xs font-medium text-slate-700 underline-offset-4 hover:underline"
                        to={`/investigations/${encodeURIComponent(item.investigation_id)}`}
                      >
                        View investigation
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export function OverviewPage() {
  const [query, setQuery] = useState<DashboardSummaryQuery>({
    recent_limit: 10,
  })
  const [startDate, setStartDate] = useState('')
  const [throughDate, setThroughDate] = useState('')
  const [rangeError, setRangeError] = useState<string | null>(null)
  const summaryQuery = useDashboardSummary(query)
  const summary = summaryQuery.data
  const hasOperationalActivity =
    (summary?.submissions.total_count ?? 0) > 0 ||
    (summary?.exceptions.total_count ?? 0) > 0 ||
    (summary?.investigations.total_count ?? 0) > 0

  function applyDateRange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const result = buildDashboardDateRange(startDate, throughDate)
    setRangeError(result.error)
    if (result.error) {
      return
    }

    setQuery({
      ...(result.range ?? {}),
      recent_limit: 10,
    })
  }

  function useDefaultPeriod() {
    setStartDate('')
    setThroughDate('')
    setRangeError(null)
    setQuery({ recent_limit: 10 })
  }

  const errorMessage =
    summaryQuery.error instanceof ApiError
      ? summaryQuery.error.message
      : 'The dashboard summary could not be loaded. Please try again.'

  return (
    <>
      <PageHeader
        description="Monitor reporting submissions, persisted exceptions, investigations, and indexed regulatory knowledge."
        title="Overview"
      />

      <section
        aria-labelledby="dashboard-period-heading"
        className="mb-5 rounded-xl border border-slate-200 bg-white p-4 md:p-5"
      >
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2
              className="text-sm font-semibold text-slate-900"
              id="dashboard-period-heading"
            >
              Reporting period
            </h2>
            {summary ? (
              <p className="mt-1 text-xs text-slate-600">
                {formatDateTime(summary.period.from)} –{' '}
                {formatDateTime(summary.period.to)}
                {' '}
                <span className="text-slate-500">
                  (UTC, end exclusive)
                </span>
              </p>
            ) : (
              <p className="mt-1 text-xs text-slate-500">
                The default view uses the latest 30 days from the API.
              </p>
            )}
          </div>
          {summary && (
            <p className="text-xs text-slate-500">
              Updated {formatDateTime(summary.generated_at)}
            </p>
          )}
        </div>

        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={applyDateRange}
        >
          <div className="grid flex-1 gap-3 sm:grid-cols-2">
            <div className="min-w-0">
              <label
                className="mb-1.5 block text-xs font-medium text-slate-600"
                htmlFor="dashboard-from-date"
              >
                From (UTC)
              </label>
              <input
                className={`${controlClass} w-full`}
                id="dashboard-from-date"
                onChange={(event) => {
                  setStartDate(event.currentTarget.value)
                  setRangeError(null)
                }}
                type="date"
                value={startDate}
              />
            </div>
            <div className="min-w-0">
              <label
                className="mb-1.5 block text-xs font-medium text-slate-600"
                htmlFor="dashboard-through-date"
              >
                Through (UTC, inclusive)
              </label>
              <input
                className={`${controlClass} w-full`}
                id="dashboard-through-date"
                onChange={(event) => {
                  setThroughDate(event.currentTarget.value)
                  setRangeError(null)
                }}
                type="date"
                value={throughDate}
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" type="submit" variant="default">
              Apply dates
            </Button>
            <Button
              onClick={useDefaultPeriod}
              size="sm"
              type="button"
              variant="outline"
            >
              Use last 30 days
            </Button>
          </div>
        </form>
        {rangeError && (
          <p className="mt-3 text-xs font-medium text-rose-700" role="alert">
            {rangeError}
          </p>
        )}
        {summaryQuery.isFetching && summary && (
          <p className="mt-3 text-xs text-slate-500" role="status">
            Updating dashboard…
          </p>
        )}
      </section>

      {summaryQuery.isPending ? (
        <DashboardLoading />
      ) : summaryQuery.isError ? (
        <DashboardError
          message={errorMessage}
          onRetry={() => void summaryQuery.refetch()}
        />
      ) : summary ? (
        <div className="space-y-5">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-5">
            <MetricCard
              icon={ChartNoAxesCombined}
              label="Submissions"
              value={summary.submissions.total_count}
            >
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
                <span className="text-emerald-700">
                  Valid {formatCount(summary.submissions.valid_count)}
                </span>
                <span className="text-rose-700">
                  Invalid {formatCount(summary.submissions.invalid_count)}
                </span>
              </div>
              <p className="mt-2 text-xs text-slate-500">In reporting period</p>
            </MetricCard>

            <MetricCard
              icon={ClipboardList}
              label="Exceptions"
              value={summary.exceptions.total_count}
            >
              <div className="flex items-center justify-between gap-2 text-xs">
                <span
                  className="text-slate-600"
                  title="No related investigation row is persisted; this does not indicate whether an attempt was made."
                >
                  Not recorded
                </span>
                <span className="font-semibold tabular-nums text-slate-800">
                  {formatCount(summary.exceptions.not_recorded_count)}
                </span>
              </div>
              <SeverityBreakdown items={summary.exceptions.by_severity} />
            </MetricCard>

            <MetricCard
              icon={BriefcaseBusiness}
              label="Investigations"
              value={summary.investigations.total_count}
            >
              <StatusBreakdown
                emptyLabel="No persisted investigations."
                items={summary.investigations.by_status}
              />
              <p className="mt-3 text-xs text-slate-500">In reporting period</p>
            </MetricCard>

            <MetricCard
              icon={BookOpenText}
              label="Knowledge Base documents"
              value={summary.knowledge_base.document_count}
            >
              <StatusBreakdown
                emptyLabel="No documents recorded."
                items={summary.knowledge_base.documents_by_status}
              />
              <p className="mt-3 text-xs text-slate-500">
                {formatCount(summary.knowledge_base.chunk_count)} chunks · current
                snapshot
              </p>
            </MetricCard>

            <MetricCard
              icon={WalletCards}
              label="Current valid transactions"
              value={summary.current_transactions.valid_count}
            >
              <p className="text-xs text-slate-500">
                Current view snapshot, independent of reporting period
              </p>
            </MetricCard>
          </div>

          <Suspense fallback={<DashboardChartsLoading />}>
            <DashboardCharts
              exceptions={summary.exceptions.daily}
              hasOperationalActivity={hasOperationalActivity}
              investigations={summary.investigations.daily}
              submissions={summary.submissions.daily}
            />
          </Suspense>

          <RecentExceptions items={summary.exceptions.recent} />

          <div className="grid gap-3 md:grid-cols-3">
            {workspaceAreas.map(({ title, description, to, icon: Icon }) => (
              <Link
                className="group rounded-xl border border-slate-200 bg-white p-4 transition-colors hover:border-slate-300 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400"
                key={to}
                to={to}
              >
                <div className="flex items-start justify-between gap-3">
                  <span className="flex size-9 items-center justify-center rounded-md bg-slate-100 text-slate-700">
                    <Icon aria-hidden="true" size={18} />
                  </span>
                  <ArrowRight
                    aria-hidden="true"
                    className="mt-1 text-slate-400 transition-transform group-hover:translate-x-0.5"
                    size={16}
                  />
                </div>
                <h2 className="mt-4 text-sm font-semibold text-slate-900">
                  {title}
                </h2>
                <p className="mt-1 text-xs leading-5 text-slate-600">
                  {description}
                </p>
              </Link>
            ))}
          </div>
        </div>
      ) : null}
    </>
  )
}
