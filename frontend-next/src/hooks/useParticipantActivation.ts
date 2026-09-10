import { useCallback, useState } from 'react'
import { toast } from 'sonner'

import { api, query } from '@/api/client'
import { participantsChanged } from '@/api/invalidate'
import type { Participant } from '@/api/types'
import { settleAll } from '@/lib/settle'

/**
 * Owns activate/deactivate for participants - one or many at
 * once, from anywhere in the app that needs it (the table's
 * per-row menu, its bulk action bar, and the detail dialog all
 * go through this rather than each hand-rolling the API call).
 *
 * There is no bulk endpoint - each participant is deactivated
 * or reactivated with its own request, so a mistake or a stale
 * ID in a batch of ten fails just that one row instead of the
 * other nine, and the outcome is reported honestly rather than
 * collapsed into a single success/failure.
 *
 * `changed_by` is always the signed-in user, because it lands
 * in that participant's audit log - it has to name whoever
 * actually clicked, not a generic "api".
 */
export function useParticipantActivation(
  currentUserEmail: string | null,
  onSettled: () => void,
) {
  const [busy, setBusy] = useState(false)

  const changedBy = currentUserEmail ?? 'api'

  const reactivate = useCallback(
    async (participants: Participant[]) => {
      if (!participants.length) return
      setBusy(true)

      const { succeeded, failed } = await settleAll(
        participants,
        (p) => p.name,
        (p) =>
          api(`/participants/${p.id}/reactivate${query({ changed_by: changedBy })}`, {
            method: 'POST',
          }),
      )

      setBusy(false)
      participantsChanged()
      onSettled()
      reportOutcome('reactivated', participants, succeeded, failed)
    },
    [changedBy, onSettled],
  )

  const deactivate = useCallback(
    async (participants: Participant[], reason: string | null) => {
      if (!participants.length) return
      setBusy(true)

      const { succeeded, failed } = await settleAll(
        participants,
        (p) => p.name,
        (p) =>
          api(
            `/participants/${p.id}/deactivate${query({ changed_by: changedBy, reason })}`,
            { method: 'POST' },
          ),
      )

      setBusy(false)
      participantsChanged()
      onSettled()
      reportOutcome('deactivated', participants, succeeded, failed)
    },
    [changedBy, onSettled],
  )

  return { busy, reactivate, deactivate }
}

function reportOutcome(
  verb: 'reactivated' | 'deactivated',
  targets: Participant[],
  succeeded: number,
  failed: { label: string; message: string }[],
) {
  if (failed.length === 0) {
    toast.success(
      targets.length === 1
        ? `${targets[0].name} ${verb}`
        : `${succeeded} participants ${verb}`,
    )
    return
  }

  toast.warning(`${succeeded} ${verb}, ${failed.length} failed`, {
    description: failed.map((f) => `${f.label}: ${f.message}`).join('; '),
    duration: 10000,
  })
}
