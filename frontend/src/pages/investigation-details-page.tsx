import {
  AlertCircle,
  ArrowLeft,
  ExternalLink,
  FileText,
  Info,
  LoaderCircle,
  RefreshCw,
} from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { ApiError } from '@/lib/api-client'
import { useInvestigation } from '@/features/investigations/queries'
import type {
  EvidenceDocument,
  InvestigationResult,
} from '@/features/investigations/types'

const dateTimeFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'short',
})

function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTimeFormatter.format(date)
}

function SectionHeading({
  title,
  count,
}: {
  title: string
  count?: number
}) {
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-base font-semibold text-slate-950">{title}</h2>
      {count !== undefined && (
        <span className="text-xs text-slate-500">
          {count} {count === 1 ? 'item' : 'items'}
        </span>
      )}
    </div>
  )
}

function SourceLocation({ sourceUri }: { sourceUri: string }) {
  if (/^https?:\/\//i.test(sourceUri)) {
    return (
      <a
        className="inline-flex max-w-full items-center gap-1 break-all text-xs text-slate-600 underline decoration-slate-300 underline-offset-2 hover:text-slate-900"
        href={sourceUri}
        rel="noreferrer"
        target="_blank"
      >
        {sourceUri}
        <ExternalLink aria-hidden="true" className="shrink-0" size={12} />
      </a>
    )
  }

  return (
    <code className="break-all rounded bg-slate-100 px-1.5 py-1 font-mono text-[11px] text-slate-600">
      {sourceUri}
    </code>
  )
}

function EvidenceCard({ document }: { document: EvidenceDocument }) {
  return (
    <article className="rounded-lg border border-slate-200 p-4">
      <div className="flex items-start gap-3">
        <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-md bg-slate-100 text-slate-600">
          <FileText aria-hidden="true" size={16} />
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-slate-900">
            {document.title}
          </h3>
          <p className="mt-1 break-all font-mono text-[11px] text-slate-500">
            {document.evidence_id}
          </p>
        </div>
      </div>
      <blockquote className="mt-4 border-l-2 border-slate-200 pl-3 text-sm leading-6 text-slate-700">
        {document.excerpt}
      </blockquote>
      <div className="mt-3">
        <SourceLocation sourceUri={document.source_uri} />
      </div>
    </article>
  )
}

function InvestigationContent({
  investigation,
}: {
  investigation: InvestigationResult
}) {
  const { findings } = investigation
  const confidencePercent = Math.round(findings.confidence * 100)
  const evidenceById = new Map(
    investigation.evidence.map((document) => [document.evidence_id, document]),
  )

  return (
    <>
      <PageHeader
        description="Review the generated investigation analysis, supporting evidence, and recommended follow-up."
        title="Investigation details"
      />

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <Button asChild size="sm" variant="outline">
          <Link to="/exceptions">
            <ArrowLeft aria-hidden="true" size={15} />
            Back to exceptions
          </Link>
        </Button>
        <span className="inline-flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
          <span className="size-1.5 rounded-full bg-emerald-500" />
          {investigation.status}
        </span>
      </div>

      <section
        aria-label="Investigation metadata"
        className="mb-5 rounded-xl border border-slate-200 bg-white p-5 md:p-6"
      >
        <dl className="grid gap-x-8 gap-y-5 sm:grid-cols-2 xl:grid-cols-4">
          <div className="min-w-0">
            <dt className="text-xs font-medium text-slate-500">
              Investigation ID
            </dt>
            <dd className="mt-1 break-all font-mono text-xs font-medium text-slate-800">
              {investigation.investigation_id}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="text-xs font-medium text-slate-500">Exception ID</dt>
            <dd className="mt-1 break-all font-mono text-xs font-medium text-slate-800">
              {investigation.exception_id}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-slate-500">Completed</dt>
            <dd className="mt-1 text-sm text-slate-800">
              {formatDateTime(investigation.created_at)}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-slate-500">
              Prompt version
            </dt>
            <dd className="mt-1 font-mono text-sm text-slate-800">
              {investigation.prompt_version}
            </dd>
          </div>
        </dl>
      </section>

      <aside
        aria-label="Important interpretation notice"
        className="mb-6 flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3.5"
      >
        <Info
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-amber-700"
          size={18}
        />
        <p className="text-sm leading-6 text-amber-950">
          <span className="font-semibold">AI-generated investigation support.</span>{' '}
          These findings are not a verified regulatory determination. Review
          the cited source material and apply the relevant reporting policy
          before taking action.
        </p>
      </aside>

      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.7fr)_minmax(280px,1fr)]">
        <div className="space-y-5">
          <section className="rounded-xl border border-slate-200 bg-white p-5 md:p-6">
            <SectionHeading title="Likely root cause" />
            <p className="text-sm leading-6 text-slate-700">
              {findings.likely_root_cause}
            </p>
            <div className="mt-6 border-t border-slate-100 pt-5">
              <SectionHeading title="Detailed analysis" />
              <p className="whitespace-pre-line text-sm leading-7 text-slate-700">
                {findings.analysis}
              </p>
            </div>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5 md:p-6">
            <SectionHeading title="Retrieved evidence" count={investigation.evidence.length} />
            {investigation.evidence.length > 0 ? (
              <div className="space-y-3">
                {investigation.evidence.map((document) => (
                  <EvidenceCard
                    document={document}
                    key={document.evidence_id}
                  />
                ))}
              </div>
            ) : (
              <p className="text-sm leading-6 text-slate-600">
                No evidence documents were retrieved for this investigation.
              </p>
            )}

            <div className="mt-6 border-t border-slate-100 pt-5">
              <SectionHeading
                title="Evidence references"
                count={findings.evidence_references.length}
              />
              {findings.evidence_references.length > 0 ? (
                <ul className="space-y-3">
                  {findings.evidence_references.map((reference, index) => {
                    const document = evidenceById.get(reference.evidence_id)
                    return (
                      <li
                        className="rounded-lg bg-slate-50 p-3"
                        key={`${reference.evidence_id}-${index}`}
                      >
                        <p className="break-all font-mono text-xs font-medium text-slate-800">
                          {document?.title ?? reference.evidence_id}
                        </p>
                        <p className="mt-1 text-sm leading-6 text-slate-600">
                          {reference.relevance}
                        </p>
                        {document && (
                          <p className="mt-2 break-all font-mono text-[11px] text-slate-400">
                            {reference.evidence_id}
                          </p>
                        )}
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <p className="text-sm leading-6 text-slate-600">
                  No evidence references were returned.
                </p>
              )}
            </div>
          </section>
        </div>

        <div className="space-y-5">
          <section className="rounded-xl border border-slate-200 bg-white p-5 md:p-6">
            <SectionHeading title="Model confidence" />
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-semibold tracking-tight text-slate-950">
                {confidencePercent}%
              </span>
              <span className="text-xs text-slate-500">
                model-reported confidence
              </span>
            </div>
            <div
              aria-label={`Model-reported confidence: ${confidencePercent}%`}
              className="mt-3 h-2 overflow-hidden rounded-full bg-slate-100"
              role="img"
            >
              <div
                className="h-full rounded-full bg-slate-700"
                style={{ width: `${confidencePercent}%` }}
              />
            </div>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5 md:p-6">
            <SectionHeading
              title="Recommended actions"
              count={findings.recommended_actions.length}
            />
            <ol className="space-y-3">
              {findings.recommended_actions.map((action, index) => (
                <li className="flex gap-3" key={`${index}-${action}`}>
                  <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-600">
                    {index + 1}
                  </span>
                  <p className="pt-0.5 text-sm leading-6 text-slate-700">
                    {action}
                  </p>
                </li>
              ))}
            </ol>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5 md:p-6">
            <SectionHeading
              title="Uncertainties"
              count={findings.uncertainties.length}
            />
            {findings.uncertainties.length > 0 ? (
              <ul className="list-disc space-y-2 pl-5 text-sm leading-6 text-slate-700 marker:text-slate-400">
                {findings.uncertainties.map((uncertainty, index) => (
                  <li key={`${index}-${uncertainty}`}>{uncertainty}</li>
                ))}
              </ul>
            ) : (
              <p className="text-sm leading-6 text-slate-600">
                No uncertainties were recorded in the investigation result.
              </p>
            )}
          </section>
        </div>
      </div>
    </>
  )
}

export function InvestigationDetailsPage() {
  const { investigationId = '' } = useParams()
  const query = useInvestigation(investigationId)

  if (!investigationId || (query.error instanceof ApiError && query.error.status === 404)) {
    return (
      <>
        <PageHeader
          description="The requested completed investigation could not be found."
          title="Investigation not found"
        />
        <section className="rounded-xl border border-slate-200 bg-white p-6">
          <p className="text-sm leading-6 text-slate-600">
            It may have been removed or the link may be incorrect. Return to the
            exception queue to check the latest persisted investigation status.
          </p>
          <Button asChild className="mt-5" size="sm" variant="outline">
            <Link to="/exceptions">
              <ArrowLeft aria-hidden="true" size={15} />
              Back to exceptions
            </Link>
          </Button>
        </section>
      </>
    )
  }

  if (query.isPending) {
    return (
      <>
        <PageHeader
          description="Retrieving the completed investigation result."
          title="Investigation details"
        />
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
            Loading investigation…
          </div>
        </section>
      </>
    )
  }

  if (query.isError || !query.data) {
    const message =
      query.error instanceof ApiError
        ? query.error.message
        : 'The investigation could not be loaded. Please try again.'

    return (
      <>
        <PageHeader
          description="The completed investigation could not be retrieved."
          title="Investigation details"
        />
        <section
          aria-live="polite"
          className="rounded-xl border border-red-200 bg-white p-6 md:p-8"
          role="alert"
        >
          <div className="flex size-10 items-center justify-center rounded-full bg-red-50 text-red-700">
            <AlertCircle aria-hidden="true" size={20} />
          </div>
          <h2 className="mt-4 text-base font-semibold text-slate-900">
            Unable to load investigation
          </h2>
          <p className="mt-2 max-w-2xl break-words text-sm leading-6 text-slate-600">
            {message}
          </p>
          <Button
            className="mt-5"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
            size="sm"
          >
            <RefreshCw aria-hidden="true" size={15} />
            Retry
          </Button>
        </section>
      </>
    )
  }

  return <InvestigationContent investigation={query.data} />
}
