export type EvidenceDocument = {
  evidence_id: string
  title: string
  source_uri: string
  excerpt: string
}

export type EvidenceReference = {
  evidence_id: string
  relevance: string
}

export type InvestigationFindings = {
  likely_root_cause: string
  analysis: string
  confidence: number
  evidence_references: EvidenceReference[]
  recommended_actions: string[]
  uncertainties: string[]
}

export type InvestigationResult = {
  investigation_id: string
  exception_id: string
  status: 'COMPLETED'
  prompt_version: string
  findings: InvestigationFindings
  evidence: EvidenceDocument[]
  created_at: string
}
