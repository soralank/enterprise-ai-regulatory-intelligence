import {
  ArrowRight,
  BookOpenText,
  BriefcaseBusiness,
  ClipboardList,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/page-header'

const workspaceAreas = [
  {
    title: 'Exception Management',
    description: 'Review and prioritize reporting data quality exceptions.',
    to: '/exceptions',
    icon: ClipboardList,
  },
  {
    title: 'Investigations',
    description: 'Track investigation activity and supporting evidence.',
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

export function OverviewPage() {
  return (
    <>
      <PageHeader
        description="A focused workspace for regulatory reporting quality, exceptions, and investigations."
        title="Overview"
      />

      <section className="rounded-xl border border-slate-200 bg-white p-6 md:p-8">
        <div className="max-w-3xl">
          <p className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">
            Workspace foundation
          </p>
          <h2 className="mt-3 text-xl font-semibold tracking-tight text-slate-950 md:text-2xl">
            Your regulatory operations workspace is ready
          </h2>
          <p className="mt-3 text-sm leading-6 text-slate-600">
            The exception queue is connected to the backend. Overview metrics
            and the remaining workspace areas will follow in later milestones.
          </p>
        </div>
        <div className="mt-8 grid gap-3 md:grid-cols-3">
          {workspaceAreas.map(({ title, description, to, icon: Icon }) => (
            <Link
              className="group rounded-lg border border-slate-200 p-4 transition-colors hover:border-slate-300 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400"
              key={to}
              to={to}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex size-9 items-center justify-center rounded-md bg-slate-100 text-slate-700">
                  <Icon aria-hidden="true" size={18} />
                </div>
                <ArrowRight
                  aria-hidden="true"
                  className="mt-1 text-slate-400 transition-transform group-hover:translate-x-0.5"
                  size={16}
                />
              </div>
              <h3 className="mt-4 text-sm font-semibold text-slate-900">
                {title}
              </h3>
              <p className="mt-1 text-xs leading-5 text-slate-600">
                {description}
              </p>
            </Link>
          ))}
        </div>
      </section>
    </>
  )
}
