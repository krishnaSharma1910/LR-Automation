import { Button } from '@/components/ui/button'

/**
 * Phase 1 placeholder. Its only job is to prove the toolchain is
 * wired end to end: Tailwind utilities compile, the "@/" alias
 * resolves, a shadcn component renders, and the built bundle loads
 * from the /next mount. Phase 2 replaces this with the real shell.
 */
export default function App() {
  return (
    <main className="bg-background text-foreground flex min-h-svh flex-col items-center justify-center gap-6 p-8">
      <div className="space-y-2 text-center">
        <p className="text-muted-foreground text-sm font-medium tracking-wide uppercase">
          Learning Report Automation
        </p>
        <h1 className="text-3xl font-semibold tracking-tight">
          React scaffold is live
        </h1>
        <p className="text-muted-foreground max-w-md text-sm">
          Vite + React + TypeScript + Tailwind + shadcn/ui, served from{' '}
          <code className="bg-muted rounded px-1.5 py-0.5 text-xs">/next</code>.
          The existing app is untouched at{' '}
          <code className="bg-muted rounded px-1.5 py-0.5 text-xs">/</code>.
        </p>
      </div>

      <div className="flex gap-3">
        <Button>Primary</Button>
        <Button variant="outline">Outline</Button>
        <Button variant="secondary">Secondary</Button>
      </div>

      <a
        href="/"
        className="text-muted-foreground hover:text-foreground text-sm underline underline-offset-4 transition-colors"
      >
        Back to the current app
      </a>
    </main>
  )
}
