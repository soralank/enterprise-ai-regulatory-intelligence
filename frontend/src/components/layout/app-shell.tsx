import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BookOpenText,
  BriefcaseBusiness,
  ClipboardList,
  Landmark,
  LayoutDashboard,
  Menu,
  X,
} from 'lucide-react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { getAuthSession, logout } from '@/features/auth/api'
import { cn } from '@/lib/utils'

const navigationItems = [
  { label: 'Overview', to: '/overview', icon: LayoutDashboard },
  { label: 'Exception Management', to: '/exceptions', icon: ClipboardList },
  { label: 'Investigations', to: '/investigations', icon: BriefcaseBusiness },
  { label: 'Knowledge Base', to: '/knowledge-base', icon: BookOpenText },
]

export function AppShell() {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [isDesktop, setIsDesktop] = useState(false)
  const { pathname } = useLocation()
  const queryClient = useQueryClient()
  const { data: session } = useQuery({
    queryKey: ['auth', 'session'],
    queryFn: ({ signal }) => getAuthSession(signal),
    retry: false,
    staleTime: 60_000,
  })
  const signOut = useMutation({
    mutationFn: logout,
    onSettled: async () => {
      queryClient.clear()
      window.location.assign('/login')
    },
  })
  const currentPage =
    navigationItems.find((item) => pathname.startsWith(item.to))?.label ??
    'Overview'
  const sidebarInactive = !isDesktop && !sidebarOpen

  useEffect(() => {
    const desktopMediaQuery = window.matchMedia('(min-width: 768px)')
    const updateViewport = () => setIsDesktop(desktopMediaQuery.matches)

    updateViewport()
    desktopMediaQuery.addEventListener('change', updateViewport)
    return () =>
      desktopMediaQuery.removeEventListener('change', updateViewport)
  }, [])

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {sidebarOpen && (
        <button
          aria-label="Close navigation menu"
          className="fixed inset-0 z-30 bg-slate-950/35 md:hidden"
          onClick={() => setSidebarOpen(false)}
          type="button"
        />
      )}

      <aside
        aria-hidden={sidebarInactive}
        className={cn(
          'fixed inset-y-0 left-0 z-40 flex w-[264px] flex-col border-r border-slate-200 bg-white transition-transform duration-200 md:translate-x-0',
          sidebarOpen ? 'translate-x-0' : '-translate-x-full',
        )}
        inert={sidebarInactive}
      >
        <div className="flex h-16 items-center gap-3 border-b border-slate-200 px-5">
          <div className="flex size-9 items-center justify-center rounded-lg bg-slate-900 text-white">
            <Landmark aria-hidden="true" size={19} />
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold tracking-tight text-slate-950">
              EAIRI
            </p>
            <p className="truncate text-xs text-slate-500">
              Regulatory intelligence
            </p>
          </div>
          <Button
            aria-label="Close navigation menu"
            className="ml-auto md:hidden"
            onClick={() => setSidebarOpen(false)}
            size="icon"
            variant="ghost"
          >
            <X aria-hidden="true" />
          </Button>
        </div>

        <nav aria-label="Main navigation" className="flex-1 px-3 py-6">
          <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-400">
            Workspace
          </p>
          <div className="space-y-1">
            {navigationItems.map(({ label, to, icon: Icon }) => (
              <NavLink
                className={({ isActive }) =>
                  cn(
                    'flex min-h-10 items-center gap-3 rounded-md px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400',
                    isActive
                      ? 'bg-slate-100 text-slate-950'
                      : 'text-slate-600 hover:bg-slate-50 hover:text-slate-950',
                  )
                }
                key={to}
                onClick={() => setSidebarOpen(false)}
                to={to}
              >
                <Icon aria-hidden="true" className="text-slate-500" size={18} />
                <span>{label}</span>
              </NavLink>
            ))}
          </div>
        </nav>

        <div className="border-t border-slate-200 p-4">
          <div className="rounded-lg bg-slate-50 p-3">
            <p className="text-xs font-medium text-slate-700">
              Exception queue connected
            </p>
            <p className="mt-1 text-xs leading-5 text-slate-500">
              Other workspace areas remain in development.
            </p>
          </div>
        </div>
      </aside>

      <div className="min-h-screen md:pl-[264px]">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur md:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <Button
              aria-label="Open navigation menu"
              className="md:hidden"
              onClick={() => setSidebarOpen(true)}
              size="icon"
              variant="ghost"
            >
              <Menu aria-hidden="true" />
            </Button>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-slate-900">
                {currentPage}
              </p>
              <p className="hidden text-xs text-slate-500 sm:block">
                Enterprise AI Regulatory Intelligence
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <div className="hidden text-right sm:block">
              <p className="max-w-48 truncate text-xs font-semibold text-slate-800">
                {session?.email}
              </p>
              <p className="text-[11px] text-slate-500">
                {session?.role === 'PLATFORM_ADMIN'
                  ? 'Administrator'
                  : session?.client_name}
              </p>
            </div>
            <Button
              className="text-slate-600"
              disabled={signOut.isPending}
              onClick={() => signOut.mutate()}
              size="sm"
              variant="ghost"
            >
              {signOut.isPending ? 'Signing out…' : 'Sign out'}
            </Button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] px-4 py-8 md:px-8 md:py-10">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
