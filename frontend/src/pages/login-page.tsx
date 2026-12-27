import { useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Landmark, LockKeyhole } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { login } from '@/features/auth/api'
import { ApiError } from '@/lib/api-client'

export function LoginPage() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const mutation = useMutation({
    mutationFn: () => login(email, password),
    onSuccess: async (session) => {
      queryClient.setQueryData(['auth', 'session'], session)
      const from = (location.state as { from?: string } | null)?.from
      await navigate(from?.startsWith('/') ? from : '/overview', { replace: true })
    },
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    mutation.mutate()
  }

  const errorMessage =
    mutation.error instanceof ApiError
      ? mutation.error.message
      : mutation.error
        ? 'Unable to sign in. Check the connection and try again.'
        : null

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-5 py-12">
      <div className="grid w-full max-w-5xl overflow-hidden rounded-2xl bg-white shadow-2xl shadow-slate-950/30 md:grid-cols-[1fr_0.86fr]">
        <section className="relative hidden min-h-[620px] flex-col justify-between overflow-hidden bg-slate-900 p-10 text-white md:flex">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_78%_22%,rgba(34,211,238,0.2),transparent_30%),radial-gradient(circle_at_18%_88%,rgba(99,102,241,0.25),transparent_35%)]" />
          <div className="relative flex items-center gap-3">
            <div className="flex size-10 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/15">
              <Landmark aria-hidden="true" size={20} />
            </div>
            <div>
              <p className="text-sm font-semibold tracking-wide">EAIRI</p>
              <p className="text-xs text-slate-300">Regulatory intelligence</p>
            </div>
          </div>
          <div className="relative max-w-md">
            <p className="mb-4 text-xs font-semibold uppercase tracking-[0.2em] text-cyan-300">
              Secure workspace
            </p>
            <h1 className="text-4xl font-semibold leading-tight tracking-tight">
              A clearer view of every exception.
            </h1>
            <p className="mt-5 text-sm leading-6 text-slate-300">
              Sign in to review your organization’s submissions, investigations,
              and regulatory evidence.
            </p>
          </div>
          <p className="relative text-xs text-slate-400">
            Access is limited to authorized client and administrator accounts.
          </p>
        </section>

        <section className="flex min-h-[620px] flex-col justify-center px-6 py-12 sm:px-12">
          <div className="mx-auto w-full max-w-sm">
            <div className="mb-8 flex size-11 items-center justify-center rounded-xl bg-slate-100 text-slate-800 md:hidden">
              <Landmark aria-hidden="true" size={21} />
            </div>
            <p className="text-sm font-medium text-slate-500">Welcome back</p>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">
              Sign in to EAIRI
            </h2>
            <p className="mt-3 text-sm leading-6 text-slate-500">
              Use the account provisioned for your organization.
            </p>

            <form className="mt-8 space-y-5" onSubmit={submit}>
              <label className="block">
                <span className="mb-2 block text-sm font-medium text-slate-700">
                  Work email
                </span>
                <input
                  autoComplete="username"
                  className="h-11 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-950 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                  onChange={(event) => setEmail(event.target.value)}
                  required
                  type="email"
                  value={email}
                />
              </label>

              <label className="block">
                <span className="mb-2 block text-sm font-medium text-slate-700">
                  Password
                </span>
                <input
                  autoComplete="current-password"
                  className="h-11 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-950 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                  onChange={(event) => setPassword(event.target.value)}
                  required
                  type="password"
                  value={password}
                />
              </label>

              {errorMessage && (
                <p className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800" role="alert">
                  {errorMessage}
                </p>
              )}

              <Button
                className="h-11 w-full justify-center gap-2"
                disabled={mutation.isPending}
                type="submit"
              >
                <LockKeyhole aria-hidden="true" size={16} />
                {mutation.isPending ? 'Signing in…' : 'Sign in'}
              </Button>
            </form>

            <p className="mt-8 border-t border-slate-100 pt-5 text-xs leading-5 text-slate-500">
              Need an account? Contact your organization administrator.
            </p>
          </div>
        </section>
      </div>
    </main>
  )
}
