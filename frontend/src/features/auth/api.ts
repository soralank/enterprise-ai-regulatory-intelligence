import { apiRequest } from '@/lib/api-client'

export type AuthSession = {
  user_id: string
  email: string
  role: 'PLATFORM_ADMIN' | 'CLIENT_ADMIN' | 'CLIENT_USER'
  client_id: string
  client_name: string
}

export async function getAuthSession(signal?: AbortSignal) {
  return apiRequest<AuthSession>('/api/v1/auth/session', {
    method: 'GET',
    signal,
  })
}

export async function login(email: string, password: string) {
  return apiRequest<AuthSession>('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
}

export async function logout() {
  await apiRequest<void>('/api/v1/auth/logout', { method: 'POST' })
}
