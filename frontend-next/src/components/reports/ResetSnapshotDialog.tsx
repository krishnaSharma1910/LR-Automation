import { useState, type FormEvent } from 'react'
import { TriangleAlert } from 'lucide-react'

import type { ReportingCycle } from '@/api/types'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'

/**
 * Confirms resetting a cycle's frozen roster snapshot - a
 * deliberately heavier confirm than Deactivate's: this affects a
 * historical report's source of truth, not one participant, and a
 * reason is required (not optional) since it becomes the
 * permanent audit record of why the snapshot was distrusted.
 *
 * Resetting does NOT immediately recapture from the live roster -
 * that's a separate, explicit "Capture replacement" action, so an
 * admin can fix the live roster first if that's what's actually
 * wrong. This dialog only ever performs the reset half.
 */
export function ResetSnapshotDialog({
  cycle,
  busy,
  onClose,
  onConfirm,
}: {
  /** Null closes the dialog. */
  cycle: ReportingCycle | null
  busy: boolean
  onClose: () => void
  onConfirm: (reason: string) => void
}) {
  const [reason, setReason] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    const trimmed = reason.trim()
    if (!trimmed) return
    onConfirm(trimmed)
  }

  return (
    <Dialog
      open={cycle !== null}
      onOpenChange={(open) => {
        if (!open) {
          setReason('')
          onClose()
        }
      }}
    >
      <DialogContent className="sm:max-w-md">
        {cycle && (
          <form onSubmit={submit}>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <TriangleAlert className="text-danger size-4" />
                Reset {cycle.month} {cycle.year} snapshot?
              </DialogTitle>
              <DialogDescription>
                The current frozen roster ({cycle.snapshot_participant_count}{' '}
                participants) will no longer be used for report generation. A
                replacement snapshot must be explicitly captured afterward
                before this cycle can be generated or regenerated again. This
                is intended only for correcting a known roster error.
              </DialogDescription>
            </DialogHeader>

            <div className="space-y-2 py-4">
              <Label htmlFor="reset-snapshot-reason">Reason (required)</Label>
              <Textarea
                id="reset-snapshot-reason"
                rows={3}
                required
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                placeholder="e.g. 3 participants were missing from the roster when this was captured"
              />
            </div>

            <DialogFooter>
              <Button type="button" variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button
                type="submit"
                variant="destructive"
                disabled={busy || !reason.trim()}
              >
                {busy ? 'Resetting…' : 'Reset Snapshot'}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
