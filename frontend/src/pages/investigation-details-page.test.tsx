// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { InvestigationDetailsPage } from './investigation-details-page'
import type { InvestigationResult } from '@/features/investigations/types'

const investigation: InvestigationResult = {
  investigation_id: 'investigation-123',
  exception_id: 'exception-456',
  status: 'COMPLETED',
  prompt_version: 'investigation-v1',
  findings: {
    likely_root_cause: 'The transaction has an invalid notional amount.',
    analysis: 'The submitted notional does not satisfy the validation rule.',
    confidence: 0.9,
    evidence_references: [],
    recommended_actions: ['Confirm the source transaction.'],
    uncertainties: ['The upstream record has not been independently reviewed.'],
  },
  evidence: [],
  created_at: '2026-12-27T10:00:00Z',
}

function jsonResponse(payload: unknown, status: number): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

it('surfaces a GET API error and loads the result after manual retry', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

  const fetchMock = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(
      jsonResponse({ detail: 'Temporary investigation read failure.' }, 503),
    )
    .mockResolvedValueOnce(jsonResponse(investigation, 200))
  vi.stubGlobal('fetch', fetchMock)

  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: 1, retryDelay: 0 },
    },
  })
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)

  try {
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={['/investigations/investigation-123']}>
            <Routes>
              <Route
                path="/investigations/:investigationId"
                element={<InvestigationDetailsPage />}
              />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>,
      )
    })

    await act(async () => {
      await vi.waitFor(() =>
        expect(container.textContent).toContain(
          'Temporary investigation read failure.',
        ),
      )
    })

    expect(container.querySelector('[role="alert"]')).not.toBeNull()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8000/api/v1/investigations/investigation-123',
      expect.objectContaining({ method: 'GET' }),
    )

    const retryButton = container.querySelector<HTMLButtonElement>(
      '[role="alert"] button',
    )
    expect(retryButton).not.toBeNull()

    await act(async () => {
      retryButton?.click()
      await vi.waitFor(() =>
        expect(container.textContent).toContain(
          'The transaction has an invalid notional amount.',
        ),
      )
    })

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(container.textContent).toContain(
      'The submitted notional does not satisfy the validation rule.',
    )
    expect(container.textContent).toContain('investigation-123')
  } finally {
    await act(async () => root.unmount())
    queryClient.clear()
    container.remove()
    vi.unstubAllGlobals()
  }
})
