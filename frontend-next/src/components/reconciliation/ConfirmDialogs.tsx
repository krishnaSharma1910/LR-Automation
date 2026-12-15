import { useState, type FormEvent } from 'react'
import { TriangleAlert } from 'lucide-react'

import type { UnmatchedAttendee } from '@/api/types'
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
 * Rejecting means "a human looked at this and confirmed it
 * matches nobody" - it is how a genuine guest or a POC who is
 * not on the roster leaves the queue instead of sitting there
 * forever. It writes no attendance and touches no report,
 * because there is nothing to attribute.
 *
 * The reason is optional but worth asking for: six months later
 * "external speaker" is the difference between a decision and a
 * mystery.
 */
export function RejectDialog({
  row,
  busy,
  onClose,
  onConfirm,
}: {
  row: UnmatchedAttendee | null
  busy: boolean
  onClose: () => void
  onConfirm: (reason: string | null) => void
}) {
  const [reason, setReason] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    onConfirm(reason.trim() || null)
    setReason('')
  }

  return (
    <Dialog
      open={row !== null}
      onOpenChange={(open) => {
        if (!open) {
          setReason('')
          onClose()
        }
      }}
    >
      <DialogContent className="sm:max-w-md">
        <form onSubmit={submit}>
          <DialogHeader>
            <DialogTitle>Not a match</DialogTitle>
            <DialogDescription className="break-all">
              Confirms{' '}
              {row?.raw_name
                ? `${row.raw_name} (${row.raw_email ?? 'no email, Teams guest'})`
                : row?.raw_email}{' '}
              is not any registered participant. No attendance is written and no
              report changes.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-2 py-4">
            <Label htmlFor="reject-reason">Reason (optional)</Label>
            <Textarea
              id="reject-reason"
              rows={2}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="e.g. external speaker, not on the roster"
            />
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="destructive" disabled={busy}>
              {busy ? 'Rejecting…' : 'Mark as not a match'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/**
 * Resetting an APPROVED row is not lossless, and this says so
 * before it happens rather than as a toast afterwards.
 *
 * The approval wrote an AttendanceRecord and patched a cell in
 * an already-generated workbook. Reset deliberately leaves both:
 * silently reversing a database write and an Excel edit would be
 * riskier than leaving them for a human to correct. Resetting a
 * rejected row has nothing to undo.
 */
export function ResetDialog({
  row,
  busy,
  onClose,
  onConfirm,
}: {
  row: UnmatchedAttendee | null
  busy: boolean
  onClose: () => void
  onConfirm: () => void
}) {
  const wasApproved = row?.review_status === 'approved'

  return (
    <Dialog open={row !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Reset to pending</DialogTitle>
          <DialogDescription className="break-all">
            Puts {row?.raw_email ?? row?.raw_name ?? 'this guest'} back in the review queue.
          </DialogDescription>
        </DialogHeader>

        {wasApproved && (
          <div className="bg-warning-soft text-warning flex items-start gap-2.5 rounded-lg px-3 py-2.5 text-[12.5px] leading-relaxed">
            <TriangleAlert className="mt-px size-4 shrink-0" />
            <span>
              This will <strong>not</strong> undo the earlier approval's effects.
              The attendance record it wrote and any report cell it patched stay
              as they are — only the review status changes. Correct the
              attendance value directly if it is wrong.
            </span>
          </div>
        )}

        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={onConfirm} disabled={busy}>
            {busy ? 'Resetting…' : 'Reset to pending'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
