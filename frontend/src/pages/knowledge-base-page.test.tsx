// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { KnowledgeBasePage } from './knowledge-base-page'
import type {
  KnowledgeDocumentListResponse,
  KnowledgeDocumentSummary,
  KnowledgeRetrievalMode,
} from '@/features/knowledge-base/types'

type FetchHandler = (
  url: string,
  init: RequestInit,
) => Promise<Response>

const firstDocument: KnowledgeDocumentSummary = {
  document_id: 1,
  source_key: 'data/knowledge/uti-reporting.md',
  document_version: 'sha256:one',
  title: 'UTI Reporting',
  source_uri: 'data/knowledge/uti-reporting.md',
  document_type: 'markdown',
  status: 'completed',
  chunk_count: 2,
  created_at: '2026-12-27T10:00:00Z',
  ingested_at: '2026-12-27T10:01:00Z',
}

const secondDocument: KnowledgeDocumentSummary = {
  ...firstDocument,
  document_id: 2,
  source_key: 'data/knowledge/reporting-data-quality.md',
  document_version: 'sha256:two',
  title: 'Reporting Data Quality',
  source_uri: 'data/knowledge/reporting-data-quality.md',
  chunk_count: 1,
}

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function documentPage(
  items: KnowledgeDocumentSummary[],
  page: number,
  totalCount: number,
): KnowledgeDocumentListResponse {
  return {
    items,
    page,
    page_size: 10,
    total_count: totalCount,
    total_pages: Math.ceil(totalCount / 10),
  }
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
        retry: 1,
        retryDelay: 0,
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
          <KnowledgeBasePage />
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
  matches: (button: HTMLButtonElement) => boolean,
): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll('button')).find(
    matches,
  )
  if (!(button instanceof HTMLButtonElement)) {
    throw new Error('Expected button was not rendered.')
  }
  return button
}

async function clickButton(button: HTMLButtonElement) {
  await act(async () => button.click())
}

async function setControlValue(
  control: HTMLInputElement | HTMLSelectElement,
  value: string,
) {
  await act(async () => {
    const prototype =
      control instanceof HTMLInputElement
        ? HTMLInputElement.prototype
        : HTMLSelectElement.prototype
    const setter = Object.getOwnPropertyDescriptor(prototype, 'value')?.set
    setter?.call(control, value)
    control.dispatchEvent(
      new Event(
        control instanceof HTMLInputElement ? 'input' : 'change',
        { bubbles: true },
      ),
    )
  })
}

it('paginates documents and displays selected document chunks', async () => {
  const firstPageDocuments = [
    firstDocument,
    ...Array.from({ length: 9 }, (_, index) => ({
      ...secondDocument,
      document_id: index + 3,
      title: `Additional Document ${index + 1}`,
    })),
  ]
  const { container, fetchMock, dispose } = await renderPage(
    async (url) => {
      if (url.includes('/knowledge/documents?')) {
        const page = new URL(url).searchParams.get('page')
        return jsonResponse(
          page === '1'
            ? documentPage(firstPageDocuments, 1, 11)
            : documentPage([secondDocument], 2, 11),
        )
      }

      const requestUrl = new URL(url)
      const page = requestUrl.searchParams.get('chunk_page')
      return jsonResponse({
        document: secondDocument,
        chunks: {
          items: [
            {
              chunk_id: page === '1' ? 21 : 22,
              chunk_index: page === '1' ? 0 : 1,
              section_path: 'Counterparty validation',
              content:
                page === '1'
                  ? 'First detail passage.'
                  : 'Second detail passage.',
              token_count: 5,
              created_at: '2026-12-27T10:00:00Z',
            },
          ],
          page: Number(page),
          page_size: 10,
          total_count: 2,
          total_pages: 2,
        },
      })
    },
  )

  try {
    await waitForText(container, 'UTI Reporting')
    await clickButton(
      findButton(
        container,
        (button) => button.getAttribute('aria-label') === 'Next document page',
      ),
    )
    await waitForText(container, 'Reporting Data Quality')
    expect(
      fetchMock.mock.calls.some(([url]) =>
        String(url).includes('page=2&page_size=10'),
      ),
    ).toBe(true)

    await clickButton(
      findButton(
        container,
        (button) => button.textContent?.includes('Reporting Data Quality') ?? false,
      ),
    )
    await waitForText(container, 'First detail passage.')
    await clickButton(
      findButton(
        container,
        (button) => button.getAttribute('aria-label') === 'Next chunk page',
      ),
    )
    await waitForText(container, 'Second detail passage.')
    expect(
      fetchMock.mock.calls.some(([url]) =>
        String(url).includes('chunk_page=2&chunk_page_size=10'),
      ),
    ).toBe(true)
  } finally {
    await dispose()
  }
})

it('submits semantic, keyword and hybrid searches and shows their scores', async () => {
  const modes = ['semantic', 'keyword', 'hybrid'] as const
  const { container, fetchMock, dispose } = await renderPage(
    async (url, init) => {
      if (url.includes('/knowledge/documents?')) {
        return jsonResponse(documentPage([], 1, 0))
      }

      const request = JSON.parse(String(init.body)) as {
        mode: KnowledgeRetrievalMode
      }
      const result = {
        chunk_id: 11,
        document_id: 1,
        document_title: 'UTI Reporting',
        section_path: 'Reporting > Consistency',
        source_uri: 'data/knowledge/uti-reporting.md',
        content: `Passage for ${request.mode}.`,
        similarity: request.mode === 'semantic' ? 0.91 : null,
        keyword_score: request.mode === 'keyword' ? 0.5 : null,
        rrf_score: request.mode === 'hybrid' ? 0.0328 : null,
      }
      return jsonResponse({ mode: request.mode, items: [result] })
    },
  )

  try {
    const input = container.querySelector<HTMLInputElement>('input[type="search"]')
    const modeSelect = container.querySelector<HTMLSelectElement>('select')
    if (!input || !modeSelect) {
      throw new Error('Search controls were not rendered.')
    }

    await setControlValue(input, 'UTI consistency')
    for (const mode of modes) {
      await setControlValue(modeSelect, mode)
      await clickButton(
        findButton(
          container,
          (button) => button.textContent?.includes('Search') ?? false,
        ),
      )
      await waitForText(container, `Passage for ${mode}.`)
      const expectedScore = {
        semantic: 'Cosine similarity 0.91',
        keyword: 'Keyword overlap 0.50',
        hybrid: 'RRF ranking score 0.0328',
      }[mode]
      expect(container.textContent).toContain(expectedScore)
    }

    const searchCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).endsWith('/api/v1/knowledge/search'),
    )
    expect(
      searchCalls.map(([, init]) => {
        const request = JSON.parse(String(init?.body)) as {
          mode: KnowledgeRetrievalMode
          query: string
          limit: number
        }
        return request
      }),
    ).toEqual([
      { query: 'UTI consistency', mode: 'semantic', limit: 10 },
      { query: 'UTI consistency', mode: 'keyword', limit: 10 },
      { query: 'UTI consistency', mode: 'hybrid', limit: 10 },
    ])
  } finally {
    await dispose()
  }
})

it('surfaces catalogue errors and retries only after user action', async () => {
  let requests = 0
  const { container, fetchMock, dispose } = await renderPage(async () => {
    requests += 1
    return requests === 1
      ? jsonResponse({ detail: 'Knowledge catalogue is unavailable.' }, 503)
      : jsonResponse(documentPage([], 1, 0))
  })

  try {
    await waitForText(container, 'Knowledge catalogue is unavailable.')
    expect(fetchMock).toHaveBeenCalledTimes(1)

    await clickButton(
      findButton(
        container,
        (button) => button.textContent?.includes('Retry') ?? false,
      ),
    )
    await waitForText(container, 'No knowledge documents')
    expect(fetchMock).toHaveBeenCalledTimes(2)
  } finally {
    await dispose()
  }
})
