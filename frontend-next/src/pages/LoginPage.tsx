import { useRef, useState, type FormEvent } from 'react'
import { ArrowRight, ImageIcon, Loader2, Lock, Mail, Moon, Sun } from 'lucide-react'

import { useAuth } from '@/auth/auth-context'
import { LoginBackdrop } from '@/components/login/LoginBackdrop'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useTheme } from '@/theme/theme-context'

/**
 * Two halves: the sign-in card over a slow, quiet animated
 * backdrop on the left, and a brand image panel on the right
 * (hidden on narrow screens, where the card stands alone).
 *
 * Follows the app's light/dark mode, but not its palette - see
 * the comment on the wrapper.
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
    // Pinned to the NF palette whatever the Customizer is set to:
    // the sign-in page is the organisation's front door, so it
    // always wears the brand. data-theme is repeated here because
    // the dark palette selectors need both attributes on the same
    // element (see "Colours derived from the active palette" in
    // index.css).
    <div
      data-accent="maroon"
      data-theme={theme}
      className="bg-background text-foreground grid min-h-svh lg:grid-cols-2"
    >
      <div className="relative flex flex-col items-center justify-center overflow-hidden px-4 py-10">
        <LoginBackdrop />

        <Button
          ref={themeButtonRef}
          variant="ghost"
          size="icon"
          className="bg-card/60 absolute top-5 right-5 rounded-xl backdrop-blur lg:hidden"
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
            <strong className="text-foreground font-medium">
              @nasscomfoundation.org
            </strong>{' '}
            accounts.
          </p>
        </div>
      </div>

      {/* Image panel. Placeholder until artwork is supplied - swap
          the inner frame for an <img className="size-full
          object-cover"> and keep the rounded panel around it. */}
      <div className="hidden p-4 lg:block">
        {/* The light-mode NF pair, fixed: dark mode's lifted maroon
            reads pink at this size, and the panel is brand, not UI. */}
        <div
          className="relative flex h-full flex-col overflow-hidden rounded-[32px] p-10 text-white"
          style={{
            background: 'linear-gradient(140deg, #6e1431 0%, #8e1b3f 45%, #b8452c 100%)',
          }}
        >
          <div
            aria-hidden
            className="absolute -top-24 -right-24 size-96 rounded-full bg-white/10 blur-2xl"
          />
          <div
            aria-hidden
            className="absolute -bottom-32 -left-16 size-96 rounded-full bg-black/10 blur-2xl"
          />

          <div className="relative flex items-center justify-between">
            <span className="font-heading text-[15px] font-bold tracking-tight">
              Nasscom Foundation
            </span>
            <Button
              variant="ghost"
              size="icon"
              className="rounded-xl text-white hover:bg-white/15 hover:text-white"
              onClick={(event) =>
                setTheme(theme === 'dark' ? 'light' : 'dark', event.currentTarget)
              }
              aria-label="Toggle light or dark theme"
              title="Toggle light / dark"
            >
              <ThemeIcon className="size-[18px]" strokeWidth={1.7} />
            </Button>
          </div>

          <div className="relative my-8 flex flex-1 flex-col items-center justify-center gap-3 rounded-3xl border-2 border-dashed border-white/35 bg-white/5 text-white/80">
            <ImageIcon className="size-12" strokeWidth={1.3} />
            <span className="text-[13px] font-medium">Image placeholder</span>
          </div>

          <div className="relative max-w-md space-y-2">
            <h2 className="text-[26px] leading-tight font-bold">
              Every session, every participant, one place.
            </h2>
            <p className="text-[14px] leading-relaxed text-white/80">
              Track participation, reconcile attendance, and generate reports for every
              company in the programme.
            </p>
          </div>
        </div>
      </div>
    </div>
  )
}
