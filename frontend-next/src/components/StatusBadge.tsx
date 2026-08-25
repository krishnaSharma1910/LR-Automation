import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

/**
 * Attendance status, in the pipeline's own vocabulary.
 *
 * The four values are not four flavours of the same thing:
 * Present and Absent are decisions about a person, while Ignored
 * and Review are statements about a *row* the pipeline could not
 * attribute. Colouring Review like a failure would read as "this
 * person did badly" when it means "we don't know who this is",
 * so it is deliberately amber rather than red, and Ignored is
 * neutral rather than either.
 */
const TONES: Record<string, string> = {
  present: 'bg-success-soft text-success',
  absent: 'bg-danger-soft text-danger',
  review: 'bg-warning-soft text-warning',
  ignored: '',
}

export function AttendanceStatusBadge({ status }: { status: string }) {
  return (
    <Badge
      variant="secondary"
      className={cn('capitalize', TONES[status.toLowerCase()] ?? '')}
    >
      {status}
    </Badge>
  )
}

export function ActiveBadge({ active }: { active: boolean }) {
  return (
    <Badge
      variant="secondary"
      className={active ? 'bg-success-soft text-success' : ''}
    >
      {active ? 'Active' : 'Inactive'}
    </Badge>
  )
}
