const DAY_IN_MILLISECONDS = 24 * 60 * 60 * 1000
const MAX_RANGE_IN_MILLISECONDS = 366 * DAY_IN_MILLISECONDS

export type DashboardDateRange = {
  from: string
  to: string
}

export type DashboardDateRangeResult = {
  range: DashboardDateRange | null
  error: string | null
}

function parseUtcDate(value: string): Date | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return null
  }

  const parsed = new Date(`${value}T00:00:00.000Z`)
  return Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value
    ? null
    : parsed
}

export function buildDashboardDateRange(
  fromDate: string,
  throughDate: string,
): DashboardDateRangeResult {
  if (!fromDate && !throughDate) {
    return { range: null, error: null }
  }
  if (!fromDate || !throughDate) {
    return {
      range: null,
      error: 'Choose both a start date and an end date.',
    }
  }

  const start = parseUtcDate(fromDate)
  const selectedEnd = parseUtcDate(throughDate)
  if (!start || !selectedEnd) {
    return {
      range: null,
      error: 'Choose valid UTC calendar dates.',
    }
  }
  if (selectedEnd < start) {
    return {
      range: null,
      error: 'The end date must be on or after the start date.',
    }
  }

  const endExclusive = new Date(selectedEnd.getTime() + DAY_IN_MILLISECONDS)
  if (endExclusive.getTime() - start.getTime() > MAX_RANGE_IN_MILLISECONDS) {
    return {
      range: null,
      error: 'The selected range cannot exceed 366 days.',
    }
  }

  return {
    range: {
      from: start.toISOString(),
      to: endExclusive.toISOString(),
    },
    error: null,
  }
}
