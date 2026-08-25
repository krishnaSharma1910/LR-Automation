import { AlertTriangle, Inbox } from 'lucide-react'
import type { ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'

/**
 * The three states every data view has to handle, in one place so
 * they look the same everywhere.
 */

export function LoadingRows({ rows = 5 }: { rows?: number }) {
  return (
    <div className="space-y-2 p-4">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-11 w-full rounded-lg" />
      ))}
    </div>
  )
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
      <div className="bg-danger-soft text-danger flex size-11 items-center justify-center rounded-2xl">
        <AlertTriangle className="size-5" strokeWidth={1.7} />
      </div>
      <div className="space-y-1">
        <p className="text-sm font-medium">Couldn't load this</p>
        <p className="text-muted-foreground max-w-sm text-[13px]">{message}</p>
      </div>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  )
}

export function EmptyState({
  title,
  hint,
  icon,
}: {
  title: string
  hint?: string
  icon?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
      <div className="bg-muted text-muted-foreground flex size-11 items-center justify-center rounded-2xl">
        {icon ?? <Inbox className="size-5" strokeWidth={1.7} />}
      </div>
      <div className="space-y-1">
        <p className="text-sm font-medium">{title}</p>
        {hint && (
          <p className="text-muted-foreground max-w-sm text-[13px]">{hint}</p>
        )}
      </div>
    </div>
  )
}
