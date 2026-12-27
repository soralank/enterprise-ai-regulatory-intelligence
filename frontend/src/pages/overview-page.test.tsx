// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { OverviewPage } from './overview-page'
import type { DashboardSummaryResponse } from '@/features/dashboard/types'

type FetchHandler = (
  url: string,
  init: RequestInit,
) => Promise<Response>

const response: DashboardSummaryResponse = {
  generated_at: '2026-12-27T10:00:00Z',
  period: {
    from: '2026-11-27T10:00:00Z',
    to: '2026-12-27T10:00:00Z',
  },
  submissions: {
    total_count: 50,
    valid_count: 48,
    invalid_count: 2,
    daily: [
      {
        date: '2026-12-26',
        total_count: 3,
        valid_count: 2,
        invalid_count: 1,
      },
      {
        date: '2026-12-27',
        total_count: 2,
        valid_count: 2,
        invalid_count: 0,
      },
    ],
  },
  exceptions: {
    total_count: 3,
    not_recorded_count: 2,
    by_severity: [
      { severity: 'ERROR', count: 2 },
      { severity: 'WARNING', count: 1 },
    ],
    daily: [
      { date: '2026-12-26', count: 2 },
      { date: '2026-12-27', count: 1 },
    ],
    recent: [
      {
        message_error_id: 17,
        message_id: 9,
        exception_id: null,
        error_code: 'UTI_REQUIRED',
        severity: 'ERROR',
        field: null,
        description: 'A unique transaction identifier is required.',
        created_at: '2026-12-27T09:30:00Z',
        uti: null,
        investigation_id: null,
        investigation_status: 'NOT_RECORDED',
      },
    ],
  },
  investigations: {
    total_count: 1,
    by_status: [{ status: 'COMPLETED', count: 1 }],
    daily: [
      { date: '2026-12-26', count: 0 },
      { date: '2026-12-27', count: 1 },
    ],
  },
  current_transactions: {
    valid_count: 112,
  },
  knowledge_base: {
    document_count: 8,
    documents_by_status: [{ status: 'completed', count: 8 }],
    chunk_count: 29,
  },
}

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

async function renderPage(fetchHandler: FetchHandler) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const fetchMock = vi.fn<typeof fetch>((input, init) =>
    fetchHandler(String(input), init ?? {}),
  )
  vi.stubGlobal('fetch', fetchMock)

  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        refetchOnWindowFocus: false,
      },
    },
  })
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)

  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <OverviewPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  })

  return {
    container,
    fetchMock,
    async dispose() {
      await act(async () => root.unmount())
      queryClient.clear()
      container.remove()
      vi.unstubAllGlobals()
    },
  }
}

async function waitForText(container: HTMLElement, value: string) {
  await act(async () => {
    await vi.waitFor(() => expect(container.textContent).toContain(value))
  })
}

function findButton(
  container: HTMLElement,
  label: string,
): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll('button')).find(
    (candidate) => candidate.textContent?.includes(label),
  )
  if (!(button instanceof HTMLButtonElement)) {
    throw new Error(`Expected button "${label}" was not rendered.`)
  }
  return button
}

async function setDateInput(
  container: HTMLElement,
  id: string,
  value: string,
) {
  const input = container.querySelector<HTMLInputElement>(`#${id}`)
  if (!input) {
    throw new Error(`Expected date input "${id}" was not rendered.`)
  }

  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      'value',
    )?.set
    setter?.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

it('renders dashboard totals, breakdowns, nullable exception fields, and API period', async () => {
  const { container, dispose } = await renderPage(async () =>
    jsonResponse(response),
  )

  try {
    await waitForText(container, 'UTI_REQUIRED')
    await waitForText(container, 'Submission activity')
    expect(container.textContent).toContain('Nov 27, 2026')
    expect(container.textContent).toContain('Dec 27, 2026')
    expect(container.textContent).toContain('Current valid transactions')
    expect(container.textContent).toContain('112')
    expect(container.textContent).toContain('WARNING')
    expect(container.textContent).toContain('COMPLETED')
    expect(container.textContent).toContain('completed')
    expect(container.textContent).toContain('Message error 17')
    expect(container.textContent).not.toContain('null')
    expect(
      container.querySelector(
        '[title="No related investigation row is persisted; this does not indicate whether an attempt was made."]',
      ),
    ).not.toBeNull()
  } finally {
    await dispose()
  }
})

it('shows a loading state while the summary request is pending', async () => {
  let resolveResponse: ((response: Response) => void) | undefined
  const { container, dispose } = await renderPage(
    () =>
      new Promise<Response>((resolve) => {
        resolveResponse = resolve
      }),
  )

  try {
    expect(container.textContent).toContain('Loading dashboard summary…')
    await act(async () => resolveResponse?.(jsonResponse(response)))
    await waitForText(container, 'UTI_REQUIRED')
  } finally {
    await dispose()
  }
})

it('sends inclusive date controls as a UTC half-open range', async () => {
  const { container, fetchMock, dispose } = await renderPage(async () =>
    jsonResponse(response),
  )

  try {
    await waitForText(container, 'UTI_REQUIRED')
    await setDateInput(container, 'dashboard-from-date', '2026-12-01')
    await setDateInput(container, 'dashboard-through-date', '2026-12-03')
    await act(async () => findButton(container, 'Apply dates').click())
    await waitForText(container, 'UTI_REQUIRED')

    const requestedUrl = fetchMock.mock.calls
      .map(([url]) => new URL(String(url)))
      .find((url) => url.searchParams.has('from'))
    expect(requestedUrl?.searchParams.get('from')).toBe(
      '2026-12-01T00:00:00.000Z',
    )
    expect(requestedUrl?.searchParams.get('to')).toBe(
      '2026-12-04T00:00:00.000Z',
    )
    expect(requestedUrl?.searchParams.get('recent_limit')).toBe('10')
  } finally {
    await dispose()
  }
})

it('rejects a range longer than the API maximum before requesting it', async () => {
  const { container, fetchMock, dispose } = await renderPage(async () =>
    jsonResponse(response),
  )

  try {
    await waitForText(container, 'UTI_REQUIRED')
    await setDateInput(container, 'dashboard-from-date', '2025-01-01')
    await setDateInput(container, 'dashboard-through-date', '2026-01-02')
    await act(async () => findButton(container, 'Apply dates').click())

    expect(container.textContent).toContain(
      'The selected range cannot exceed 366 days.',
    )
    expect(fetchMock).toHaveBeenCalledTimes(1)
  } finally {
    await dispose()
  }
})

it('shows an API error and lets the user retry', async () => {
  let attempts = 0
  const { container, dispose } = await renderPage(async () => {
    attempts += 1
    return attempts === 1
      ? jsonResponse({ detail: 'Dashboard database unavailable.' }, 503)
      : jsonResponse(response)
  })

  try {
    await waitForText(container, 'Dashboard database unavailable.')
    await act(async () => findButton(container, 'Retry').click())
    await waitForText(container, 'UTI_REQUIRED')
    expect(attempts).toBe(2)
  } finally {
    await dispose()
  }
})

it('shows empty activity and recent-exception states', async () => {
  const emptyResponse: DashboardSummaryResponse = {
    ...response,
    submissions: {
      total_count: 0,
      valid_count: 0,
      invalid_count: 0,
      daily: [{ date: '2026-12-27', total_count: 0, valid_count: 0, invalid_count: 0 }],
    },
    exceptions: {
      total_count: 0,
      not_recorded_count: 0,
      by_severity: [],
      daily: [{ date: '2026-12-27', count: 0 }],
      recent: [],
    },
    investigations: {
      total_count: 0,
      by_status: [],
      daily: [{ date: '2026-12-27', count: 0 }],
    },
  }
  const { container, dispose } = await renderPage(async () =>
    jsonResponse(emptyResponse),
  )

  try {
    await waitForText(container, 'No operational activity in this reporting period.')
    expect(container.textContent).toContain('No recent exceptions in this reporting period.')
  } finally {
    await dispose()
  }
})
