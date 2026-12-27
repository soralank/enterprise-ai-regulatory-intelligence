export type ExceptionListQuery = {
  page?: number
  page_size?: number
  error_code?: string
  severity?: string
  investigation_status?: string
}

export type ExceptionListItem = {
  message_error_id: number
  message_id: number
  exception_id: string | null
  error_code: string
  severity: string
  field: string | null
  description: string
  created_at: string
  uti: string | null
  investigation_id: string | null
  investigation_status: string
}

export type ExceptionListResponse = {
  items: ExceptionListItem[]
  page: number
  page_size: number
  total_count: number
  total_pages: number
}
