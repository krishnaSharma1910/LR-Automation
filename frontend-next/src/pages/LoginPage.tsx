import { useRef, useState, type FormEvent } from 'react'
import { ArrowRight, Loader2, Lock, Mail, Moon, Sun } from 'lucide-react'

import { useAuth } from '@/auth/auth-context'
import { LoginBackdrop } from '@/components/login/LoginBackdrop'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useTheme } from '@/theme/theme-context'

/**
 * A single centred card over a slow, quiet animated backdrop.
 *
 * Follows the same light/dark mode and palette as the app, so
 * signing in doesn't flash a different look before the dashboard.
 */
export default function LoginPage() {
  const { signIn } = useAuth()
  const { theme, setTheme } = useTheme()
  const themeButtonRef = useRef<HTMLButtonElement>(null)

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

  const ThemeIcon = theme === 'dark' ? Sun : Moon

  return (
    <div className="bg-background text-foreground relative flex min-h-svh flex-col items-center justify-center overflow-hidden px-4 py-10">
      <LoginBackdrop />

      <Button
        ref={themeButtonRef}
        variant="ghost"
        size="icon"
        className="bg-card/60 absolute top-5 right-5 rounded-xl backdrop-blur"
        onClick={() =>
          setTheme(theme === 'dark' ? 'light' : 'dark', themeButtonRef.current)
        }
        aria-label="Toggle light or dark theme"
        title="Toggle light / dark"
      >
        <ThemeIcon className="size-[18px]" strokeWidth={1.7} />
      </Button>

      <div className="animate-view-enter relative w-full max-w-[420px]">
        <div className="border-border/70 bg-card/80 rounded-[28px] border p-8 shadow-md backdrop-blur-xl sm:p-10">
          <div className="mb-8 flex flex-col items-center text-center">
            <div className="bg-accent-gradient text-primary-foreground shadow-accent font-heading mb-5 flex size-14 items-center justify-center rounded-2xl text-lg font-bold tracking-tight">
              LR
            </div>
            <p className="text-primary mb-2 text-[11.5px] font-semibold tracking-[0.14em] uppercase">
              Learning Report Automation
            </p>
            <h1 className="text-[28px] leading-tight font-bold tracking-tight">
              Welcome back
            </h1>
            <p className="text-muted-foreground mt-2 text-[14px]">
              Sign in with your Nasscom Foundation account
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-5">
            <div className="space-y-2">
              <Label htmlFor="login-email">Email</Label>
              <div className="relative">
                <Mail className="text-text-faint pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2" />
                <Input
                  id="login-email"
                  type="email"
                  required
                  autoComplete="username"
                  placeholder="you@nasscomfoundation.org"
                  className="h-11 rounded-xl pl-10"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                />
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="login-password">Password</Label>
              <div className="relative">
                <Lock className="text-text-faint pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2" />
                <Input
                  id="login-password"
                  type="password"
                  required
                  autoComplete="current-password"
                  placeholder="••••••••"
                  className="h-11 rounded-xl pl-10"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
              </div>
            </div>

            {error ? (
              <p
                role="alert"
                className="bg-danger-soft text-danger rounded-xl px-3.5 py-2.5 text-[13px]"
              >
                {error}
              </p>
            ) : null}

            <Button
              type="submit"
              size="lg"
              className="bg-accent-gradient group/submit h-11 w-full rounded-xl text-[14.5px] font-semibold"
              disabled={submitting}
            >
              {submitting ? (
                <>
                  <Loader2 className="animate-spin" />
                  Signing in…
                </>
              ) : (
                <>
                  Sign in
                  <ArrowRight className="transition-transform duration-200 group-hover/submit:translate-x-0.5" />
                </>
              )}
            </Button>
          </form>
        </div>

        <p className="text-muted-foreground mt-6 text-center text-[12.5px]">
          Access is restricted to{' '}
          <strong className="text-foreground font-medium">@nasscomfoundation.org</strong>{' '}
          accounts.
        </p>
      </div>
    </div>
  )
}
