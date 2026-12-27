import { describe, expect, it } from 'vitest'
import { buildDashboardDateRange } from './date-range'

describe('buildDashboardDateRange', () => {
  it('converts inclusive UTC calendar dates to a half-open range', () => {
    expect(buildDashboardDateRange('2024-02-29', '2024-03-01')).toEqual({
      range: {
        from: '2024-02-29T00:00:00.000Z',
        to: '2024-03-02T00:00:00.000Z',
      },
      error: null,
    })
  })

  it('accepts 366 days and rejects longer ranges', () => {
    expect(buildDashboardDateRange('2025-01-01', '2026-01-01').error).toBeNull()
    expect(
      buildDashboardDateRange('2025-01-01', '2026-01-02').error,
    ).toBe('The selected range cannot exceed 366 days.')
  })
})
