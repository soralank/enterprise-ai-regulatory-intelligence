import { BriefcaseBusiness } from 'lucide-react'
import { FeaturePlaceholder } from '@/components/feature-placeholder'
import { PageHeader } from '@/components/page-header'

export function InvestigationsPage() {
  return (
    <>
      <PageHeader
        description="Follow investigation progress and review the evidence supporting each resolution."
        title="Investigations"
      />
      <FeaturePlaceholder
        description="Investigation records, workflow actions, and supporting evidence will be surfaced here after frontend integration is approved."
        icon={BriefcaseBusiness}
        title="Investigation workspace"
      />
    </>
  )
}
