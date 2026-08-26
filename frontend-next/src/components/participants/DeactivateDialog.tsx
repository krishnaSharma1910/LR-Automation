import { useState, type FormEvent } from 'react'

import type { Participant } from '@/api/types'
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

const PREVIEW_LIMIT = 8

/**
 * Confirms deactivating one participant or several at once.
 *
 * Deactivating asks for a reason (optional) and a confirmation;
 * reactivating - elsewhere in the app - does neither, because
 * undoing an exclusion is low-stakes and reversible any time,
 * while removing someone from every active count and analytic
 * is worth a moment's pause and a note for whoever looks at the
 * audit log later.
 *
 * One reason applies to the whole batch when deactivating
 * several at once - asking for one per row would defeat the
 * point of doing it in bulk.
 */
export function DeactivateDialog({
  participants,
  busy,
  onClose,
  onConfirm,
}: {
  /** Empty closes the dialog. */
  participants: Participant[]
  busy: boolean
  onClose: () => void
  onConfirm: (reason: string | null) => void
}) {
  const [reason, setReason] = useState('')
  const isBulk = participants.length > 1

  function submit(event: FormEvent) {
    event.preventDefault()
    onConfirm(reason.trim() || null)
    setReason('')
  }

  return (
    <Dialog
      open={participants.length > 0}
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
            <DialogTitle>
              {isBulk
                ? `Deactivate ${participants.length} participants?`
                : `Deactivate ${participants[0]?.name}?`}
            </DialogTitle>
            <DialogDescription>
              They stop counting toward active totals and analytics.
              Historical attendance is untouched, and this can be undone at
              any time.
            </DialogDescription>
          </DialogHeader>

          {isBulk && (
            <ul className="border-border bg-muted/40 text-muted-foreground max-h-32 space-y-0.5 overflow-y-auto rounded-lg border px-3 py-2 text-[12.5px]">
              {participants.slice(0, PREVIEW_LIMIT).map((p) => (
                <li key={p.id} className="truncate">
                  {p.name} · {p.company_name}
                </li>
              ))}
              {participants.length > PREVIEW_LIMIT && (
                <li>+{participants.length - PREVIEW_LIMIT} more</li>
              )}
            </ul>
          )}

          <div className="space-y-2 py-4">
            <Label htmlFor="deactivate-reason">Reason (optional)</Label>
            <Textarea
              id="deactivate-reason"
              rows={2}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="e.g. left the company"
            />
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="destructive" disabled={busy}>
              {busy
                ? 'Deactivating…'
                : isBulk
                  ? `Deactivate ${participants.length}`
                  : 'Deactivate'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
