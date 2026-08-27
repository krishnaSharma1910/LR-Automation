import type { ReportingCycle, ReportingCycleSnapshotEvent } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useApi } from '@/hooks/useApi'
import { formatDateTime } from '@/lib/format'

/** Full capture/reset audit trail for one cycle's snapshot - who
 * captured or reset which version, when, and why. */
export function SnapshotHistoryDialog({
  cycle,
  onClose,
}: {
  cycle: ReportingCycle | null
  onClose: () => void
}) {
  const events = useApi<ReportingCycleSnapshotEvent[]>(
    cycle ? `/reporting-cycles/${cycle.id}/snapshot-events` : null,
  )

  const items = events.data ?? []

  return (
    <Dialog open={cycle !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        {cycle && (
          <>
            <DialogHeader>
              <DialogTitle>
                Snapshot history — {cycle.month} {cycle.year}
              </DialogTitle>
              <DialogDescription>
                Every capture and reset for this cycle's roster snapshot, newest
                first.
              </DialogDescription>
            </DialogHeader>

            {events.loading ? (
              <p className="text-muted-foreground py-4 text-[13px]">Loading…</p>
            ) : items.length === 0 ? (
              <p className="text-muted-foreground py-4 text-[13px]">
                No history yet.
              </p>
            ) : (
              <ul className="divide-border max-h-96 divide-y overflow-y-auto">
                {items.map((event) => (
                  <li key={event.id} className="space-y-1 py-3 text-[13px]">
                    <div className="flex items-center gap-2">
                      <Badge
                        variant="secondary"
                        className={
                          event.event_type === 'reset'
                            ? 'bg-danger-soft text-danger'
                            : 'bg-success-soft text-success'
                        }
                      >
                        {event.event_type === 'reset' ? 'Reset' : 'Captured'} · v
                        {event.snapshot_version}
                      </Badge>
                      <span className="text-muted-foreground text-[12px]">
                        {formatDateTime(event.created_at)}
                      </span>
                    </div>
                    <p>
                      {event.actor} —{' '}
                      {event.participant_count} participant
                      {event.participant_count === 1 ? '' : 's'}
                    </p>
                    {event.reason && (
                      <p className="text-muted-foreground italic">
                        "{event.reason}"
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
