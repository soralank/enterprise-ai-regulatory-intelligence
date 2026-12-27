import { ClipboardList } from 'lucide-react'
import { FeaturePlaceholder } from '@/components/feature-placeholder'
import { PageHeader } from '@/components/page-header'

export function ExceptionManagementPage() {
  return (
    <>
      <PageHeader
        description="Review reporting exceptions, prioritize remediation, and track their lifecycle."
        title="Exception Management"
      />
      <FeaturePlaceholder
        description="The approved exception queue API contract will be connected in a later milestone. This scaffold does not make backend requests."
        icon={ClipboardList}
        title="Exception queue"
      />
    </>
  )
}
