import { useState } from 'react'
import { Check, X } from 'lucide-react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { deepMentoringChanged } from '@/api/invalidate'
import type { RosterLinkReview } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import { useApi } from '@/hooks/useApi'

/**
 * Roster-link questions - a roster row the import couldn't
 * confidently resolve to a participant - separate from session
 * review, since linking isn't session-specific. Resolved here
 * (assign an active participant, creating the group membership
 * immediately, or reject) instead of hand-editing
 * roster_overrides.csv.
 */
export default function DeepMentoringRosterPage() {
  const { data: rows, error, loading, refetch } = useApi<RosterLinkReview[]>(
    '/deep-mentoring/roster-links/review',
  )

  return (
    <>
      <PageHeader description="Assign or reject roster rows the import couldn't confidently link to a participant." />

      {loading ? (
        <Card className="p-0">
          <LoadingRows />
        </Card>
      ) : error ? (
        <Card className="p-0">
          <ErrorState message={error} onRetry={refetch} />
        </Card>
      ) : !rows || !rows.length ? (
        <Card className="p-0">
          <EmptyState
            title="Nothing to review"
            hint="Every roster row is either linked or has already been resolved."
          />
        </Card>
      ) : (
        <div className="space-y-3">
          {rows.map((row) => (
            <RosterRow key={row.id} row={row} onResolved={refetch} />
          ))}
        </div>
      )}
    </>
  )
}

function RosterRow({
  row,
  onResolved,
}: {
  row: RosterLinkReview
  onResolved: () => void
}) {
  const bestCandidate = row.candidates[0]
  const [participantEmail, setParticipantEmail] = useState(
    bestCandidate?.candidate_email ?? '',
  )
  const [busy, setBusy] = useState(false)

  async function resolve(action: 'assign' | 'reject') {
    if (action === 'assign' && !participantEmail.trim()) {
      toast.error('Enter the active participant email to assign this to.')
      return
    }

    setBusy(true)
    try {
      await api(`/deep-mentoring/review/roster-link/${row.id}/resolve`, {
        method: 'POST',
        body: {
          action,
          participant_email: action === 'assign' ? participantEmail.trim() : null,
        },
      })
      toast.success(action === 'assign' ? 'Linked' : 'Rejected')
      deepMentoringChanged()
      onResolved()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not resolve this row')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="overflow-hidden p-0">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div>
          <p className="text-[13.5px] font-medium">{row.raw_name}</p>
          <p className="text-muted-foreground text-[12.5px]">
            {row.raw_email || 'no email'}
          </p>
        </div>
        <Badge variant="secondary">{row.group_name}</Badge>
      </div>

      {row.reason && (
        <>
          <Separator />
          <p className="text-muted-foreground px-4 py-2 text-[12px]">{row.reason}</p>
        </>
      )}

      {row.candidates.length > 0 && (
        <>
          <Separator />
          <div className="flex flex-wrap gap-2 px-4 py-2.5">
            {row.candidates.map((candidate, index) => (
              <Badge
                key={index}
                variant="secondary"
                className="cursor-pointer"
                onClick={() => setParticipantEmail(candidate.candidate_email)}
              >
                {candidate.candidate_name} ({candidate.score ?? '—'})
              </Badge>
            ))}
          </div>
        </>
      )}

      <Separator />

      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        <Input
          value={participantEmail}
          onChange={(event) => setParticipantEmail(event.target.value)}
          placeholder="active participant email"
          className="w-[280px]"
          disabled={busy}
        />
        <Button size="sm" onClick={() => resolve('assign')} disabled={busy}>
          <Check className="size-4" />
          Link
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={() => resolve('reject')}
          disabled={busy}
        >
          <X className="size-4" />
          Reject
        </Button>
      </div>
    </Card>
  )
}
