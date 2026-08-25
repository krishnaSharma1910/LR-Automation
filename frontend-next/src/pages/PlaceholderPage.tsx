import { Construction } from 'lucide-react'

import { Card, CardContent } from '@/components/ui/card'

/**
 * Stands in for a page not yet migrated.
 *
 * It names the phase that will build it and links back to the
 * working page in the current app, so someone landing here knows
 * this is planned work rather than something broken.
 */
export function PlaceholderPage({
  title,
  phase,
  legacyHash,
}: {
  title: string
  phase: string
  legacyHash: string
}) {
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="flex flex-col items-center gap-4 py-14 text-center">
        <div className="bg-muted text-muted-foreground flex size-12 items-center justify-center rounded-2xl">
          <Construction className="size-6" strokeWidth={1.6} />
        </div>

        <div className="space-y-1.5">
          <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
          <p className="text-muted-foreground text-sm">
            Not migrated yet — scheduled for {phase}.
          </p>
        </div>

        <a
          href={`/#/${legacyHash}`}
          className="text-primary text-sm underline underline-offset-4"
        >
          Open {title} in the current app
        </a>
      </CardContent>
    </Card>
  )
}
