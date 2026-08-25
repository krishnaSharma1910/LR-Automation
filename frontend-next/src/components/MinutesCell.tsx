import { Badge } from '@/components/ui/badge'
import type { AttendanceRecord } from '@/api/types'

/**
 * The minutes for one attendance row.
 *
 * `reported_minutes` is what the report shows and therefore what
 * is displayed here - the per-technology cap has already been
 * applied to it by the backend. `raw_minutes` is the true
 * uncapped duration, shown only as a hint when the two differ,
 * so a capped row does not silently look like a short one.
 *
 * Capping is never re-implemented here. If these two numbers
 * disagree, the backend is right.
 *
 * `raw_minutes_is_exact` is false for the historical June/July/
 * August rows, where the capped value was stored before the
 * raw/capped split existed and the original cannot be recovered.
 * Claiming an exact raw figure for those would be inventing data.
 */
export function MinutesCell({ record }: { record: AttendanceRecord }) {
  const capped =
    record.raw_minutes_is_exact && record.raw_minutes > record.reported_minutes

  return (
    <span className="flex items-center gap-2 tabular-nums">
      <span className="font-medium">{record.reported_minutes}</span>

      {capped && (
        <span
          className="text-muted-foreground text-[11.5px]"
          title={`Capped for reporting. Actual time was ${record.raw_minutes} minutes.`}
        >
          of {record.raw_minutes}
        </span>
      )}

      {record.is_corrected && (
        <Badge variant="secondary" className="text-[10.5px]">
          corrected
        </Badge>
      )}
    </span>
  )
}
