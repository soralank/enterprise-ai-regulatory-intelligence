const DEFAULT_API_BASE_URL = 'http://localhost:8000'

export const apiBaseUrl = (
  import.meta.env.VITE_API_BASE_URL?.trim() || DEFAULT_API_BASE_URL
).replace(/\/+$/, '')

type ApiErrorOptions = {
  status?: number | null
  details?: unknown
  cause?: unknown
}

export class ApiError extends Error {
  readonly status: number | null
  readonly details: unknown

  constructor(message: string, options: ApiErrorOptions = {}) {
    super(message, { cause: options.cause })
    this.name = 'ApiError'
    this.status = options.status ?? null
    this.details = options.details
  }
}

function getErrorMessage(payload: unknown, fallback: string): string {
  if (typeof payload === 'string' && payload.trim()) {
    return payload
  }

  if (payload && typeof payload === 'object') {
    for (const key of ['detail', 'message', 'error']) {
      const value = Reflect.get(payload, key)
      if (typeof value === 'string' && value.trim()) {
        return value
      }
    }
  }

  return fallback
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')

  let response: Response
  try {
    response = await fetch(`${apiBaseUrl}${normalizedPath}`, {
      ...init,
      headers,
    })
  } catch (cause) {
    if (cause instanceof Error && cause.name === 'AbortError') {
      throw cause
    }

    throw new ApiError('Unable to connect to the regulatory intelligence API.', {
      cause,
    })
  }

  let payload: unknown
  if (response.status !== 204) {
    const body = await response.text()
    if (body) {
      if (response.headers.get('content-type')?.includes('json')) {
        try {
          payload = JSON.parse(body)
        } catch (cause) {
          throw new ApiError('The API returned an invalid JSON response.', {
            status: response.status,
            cause,
          })
        }
      } else {
        payload = body
      }
    }
  }

  if (!response.ok) {
    throw new ApiError(
      getErrorMessage(
        payload,
        response.statusText || 'The API request failed.',
      ),
      { status: response.status, details: payload },
    )
  }

  return payload as T
}
