import { BookOpenText } from 'lucide-react'
import { FeaturePlaceholder } from '@/components/feature-placeholder'
import { PageHeader } from '@/components/page-header'

export function KnowledgeBasePage() {
  return (
    <>
      <PageHeader
        description="Find regulatory guidance and internal knowledge used to support consistent investigations."
        title="Knowledge Base"
      />
      <FeaturePlaceholder
        description="Knowledge document browsing and semantic evidence retrieval will be added in a later integration milestone."
        icon={BookOpenText}
        title="Regulatory knowledge"
      />
    </>
  )
}
