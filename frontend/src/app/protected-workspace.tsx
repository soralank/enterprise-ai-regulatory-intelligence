import { useQuery } from '@tanstack/react-query'
import { Navigate, useLocation } from 'react-router-dom'
import { AppShell } from '@/components/layout/app-shell'
import { getAuthSession } from '@/features/auth/api'

export function ProtectedWorkspace() {
  const location = useLocation()
  const session = useQuery({
    queryKey: ['auth', 'session'],
    queryFn: ({ signal }) => getAuthSession(signal),
    retry: false,
    staleTime: 60_000,
  })

  if (session.isPending) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
        Checking your secure session…
      </main>
    )
  }
  if (session.isError || !session.data) {
    return (
      <Navigate
        replace
        to="/login"
        state={{ from: `${location.pathname}${location.search}` }}
      />
    )
  }
  return <AppShell />
}
