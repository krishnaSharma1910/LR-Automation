import { useState, type FormEvent } from 'react'
import { ImageIcon } from 'lucide-react'

import { useAuth } from '@/auth/auth-context'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

/**
 * Split layout: form on the left, a visual on the right that is
 * currently a placeholder for artwork to be supplied later.
 *
 * Deliberately light-only - it sits outside the app shell and
 * outside the theme switcher, so `data-theme` is not honoured
 * here by design.
 */
export default function LoginPage() {
  const { signIn } = useAuth()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)

    try {
      await signIn(email, password)
    } catch (err) {
      // The backend deliberately returns the same message for an
      // unknown email and a wrong password, so an attacker cannot
      // use this form to discover who has an account. Show what it
      // said verbatim rather than trying to be more helpful.
      setError(err instanceof Error ? err.message : 'Login failed')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="grid min-h-svh bg-white text-[#16151f] lg:grid-cols-2">
      <div className="flex flex-col justify-between p-8 lg:p-12">
        <div className="flex items-center gap-3">
          <div className="flex size-10 items-center justify-center rounded-xl bg-[#6d5bf6] text-sm font-semibold text-white">
            LR
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold">Learning Report Automation</div>
            <div className="text-[12.5px] text-[#6c6a80]">Nasscom Foundation</div>
          </div>
        </div>

        <div className="mx-auto w-full max-w-sm py-12">
          <div className="mb-7 space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight">Welcome back</h1>
            <p className="text-sm text-[#6c6a80]">
              Enter your email below to sign in to your account
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="login-email">Email</Label>
              <Input
                id="login-email"
                type="email"
                required
                autoComplete="username"
                placeholder="you@nasscomfoundation.org"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="login-password">Password</Label>
              <Input
                id="login-password"
                type="password"
                required
                autoComplete="current-password"
                placeholder="••••••••"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </div>

            {error ? (
              <p
                role="alert"
                className="rounded-lg bg-[#fef3f2] px-3 py-2 text-[13px] text-[#b42318]"
              >
                {error}
              </p>
            ) : null}

            <Button
              type="submit"
              className="w-full bg-[#6d5bf6] text-white hover:bg-[#5a47e8]"
              disabled={submitting}
            >
              {submitting ? 'Signing in…' : 'Sign in'}
            </Button>
          </form>
        </div>

        <p className="text-center text-[12.5px] text-[#6c6a80]">
          Access is restricted to{' '}
          <strong className="font-medium text-[#16151f]">
            @nasscomfoundation.org
          </strong>{' '}
          accounts.
        </p>
      </div>

      <div className="hidden flex-col items-center justify-center gap-6 bg-[#f2f0fb] p-12 lg:flex">
        {/* Placeholder graphic - swap for a real <img> once one
            is available. */}
        <div className="flex size-40 items-center justify-center rounded-3xl bg-white/70 text-[#a3a1b8] shadow-sm">
          <ImageIcon className="size-14" strokeWidth={1.2} />
        </div>
        <p className="max-w-xs text-center text-sm leading-relaxed text-[#6c6a80]">
          Track participation, reconcile attendance, and generate reports - all in
          one place.
        </p>
      </div>
    </div>
  )
}
