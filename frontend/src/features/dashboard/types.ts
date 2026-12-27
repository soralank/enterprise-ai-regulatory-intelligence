import type { ExceptionListItem } from '@/features/exceptions/types'

export type DashboardSummaryQuery = {
  from?: string
  to?: string
  recent_limit?: number
}

export type DashboardPeriod = {
  from: string
  to: string
}

export type DashboardDailySubmissionCount = {
  date: string
  total_count: number
  valid_count: number
  invalid_count: number
}

export type DashboardDailyCount = {
  date: string
  count: number
}

export type DashboardSeverityCount = {
  severity: string
  count: number
}

export type DashboardStatusCount = {
  status: string
  count: number
}

export type DashboardSummaryResponse = {
  generated_at: string
  period: DashboardPeriod
  submissions: {
    total_count: number
    valid_count: number
    invalid_count: number
    daily: DashboardDailySubmissionCount[]
  }
  exceptions: {
    total_count: number
    not_recorded_count: number
    by_severity: DashboardSeverityCount[]
    daily: DashboardDailyCount[]
    recent: ExceptionListItem[]
  }
  investigations: {
    total_count: number
    by_status: DashboardStatusCount[]
    daily: DashboardDailyCount[]
  }
  current_transactions: {
    valid_count: number
  }
  knowledge_base: {
    document_count: number
    documents_by_status: DashboardStatusCount[]
    chunk_count: number
  }
}
