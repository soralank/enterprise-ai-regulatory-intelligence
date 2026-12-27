import { ArrowRight, BriefcaseBusiness, Info } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/page-header'
import { Button } from '@/components/ui/button'

export function InvestigationsPage() {
  return (
    <>
      <PageHeader
        description="Start an investigation from a persisted exception or open a completed result."
        title="Investigations"
      />

      <section className="rounded-xl border border-slate-200 bg-white p-6 md:p-8">
        <div className="flex size-11 items-center justify-center rounded-lg bg-slate-100 text-slate-700">
          <BriefcaseBusiness aria-hidden="true" size={21} />
        </div>
        <h2 className="mt-5 text-base font-semibold text-slate-900">
          Investigations are opened from exceptions
        </h2>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
          The API supports starting an investigation for an exception and
          retrieving a completed investigation by its ID. It does not provide
          an investigation-list endpoint.
        </p>
        <Button asChild className="mt-5" size="sm">
          <Link to="/exceptions">
            Go to Exception Management
            <ArrowRight aria-hidden="true" size={15} />
          </Link>
        </Button>
      </section>

      <aside className="mt-5 flex items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3.5">
        <Info
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-slate-500"
          size={17}
        />
        <p className="text-sm leading-6 text-slate-600">
          Completed results can be opened from their exception row or from a
          direct investigation link.
        </p>
      </aside>
    </>
  )
}
