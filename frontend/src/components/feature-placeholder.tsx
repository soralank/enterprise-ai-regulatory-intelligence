import type { LucideIcon } from 'lucide-react'

type FeaturePlaceholderProps = {
  icon: LucideIcon
  title: string
  description: string
}

export function FeaturePlaceholder({
  icon: Icon,
  title,
  description,
}: FeaturePlaceholderProps) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 md:p-8">
      <div className="flex size-11 items-center justify-center rounded-lg bg-slate-100 text-slate-700">
        <Icon aria-hidden="true" size={21} />
      </div>
      <h2 className="mt-5 text-base font-semibold text-slate-900">{title}</h2>
      <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
        {description}
      </p>
      <div className="mt-6 border-t border-slate-100 pt-4">
        <p className="text-xs font-medium text-slate-500">
          This page is ready for its next integration milestone.
        </p>
      </div>
    </section>
  )
}
