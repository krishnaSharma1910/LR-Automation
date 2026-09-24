import { useState } from 'react'
import { CheckCircle2, Circle } from 'lucide-react'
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
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'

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
        <div className="space-y-2.5">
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
      toast.error('Pick a candidate or enter the active participant email to assign this to.')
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
      toast.success(action === 'assign' ? `Linked to ${participantEmail.trim()}` : 'Rejected, no link')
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
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 px-4 py-2.5">
        <div className="flex items-baseline gap-2">
          <span className="text-[13.5px] font-semibold">{row.raw_name}</span>
          <span className="text-muted-foreground text-[12.5px]">
            {row.raw_email || 'no email on the roster'}
          </span>
        </div>
        <Badge variant="secondary">{row.group_name}</Badge>
      </div>

      {row.reason && (
        <div className="bg-warning-soft/50 border-t px-4 py-1.5">
          <p className="text-[12px]">
            <span className="text-muted-foreground">Not auto-linked: </span>
            {row.reason}
          </p>
        </div>
      )}

      <Separator />

      <div className="px-4 py-2.5">
        <p className="text-muted-foreground mb-1.5 text-[11px] font-medium tracking-wide uppercase">
          Candidates
        </p>

        {row.candidates.length > 0 ? (
          <div className="divide-y overflow-hidden rounded-lg border">
            {row.candidates.map((candidate, index) => {
              const selected =
                Boolean(candidate.candidate_email) &&
                candidate.candidate_email === participantEmail

              return (
                <button
                  key={index}
                  type="button"
                  onClick={() => setParticipantEmail(candidate.candidate_email)}
                  className={cn(
                    'flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-[13px] transition-colors',
                    selected ? 'bg-primary/8' : 'hover:bg-muted/50',
                  )}
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    {selected ? (
                      <CheckCircle2 className="text-primary size-4 shrink-0" />
                    ) : (
                      <Circle className="text-muted-foreground/35 size-4 shrink-0" />
                    )}
                    <span className="min-w-0">
                      <span className="font-medium">{candidate.candidate_name}</span>
                      <span className="text-muted-foreground">
                        {' '}
                        · {candidate.candidate_email || 'no email'}
                      </span>
                    </span>
                  </span>
                  {typeof candidate.score === 'number' && (
                    <span className="text-muted-foreground shrink-0 text-[12px] tabular-nums">
                      {candidate.score}% confidence
                    </span>
                  )}
                </button>
              )
            })}
          </div>
        ) : (
          <p className="text-muted-foreground text-[12.5px]">
            No participant came close enough to suggest.
          </p>
        )}

        <div className="mt-2 flex items-center gap-2">
          <Label className="text-muted-foreground shrink-0 text-[12px]">
            Or link a different email:
          </Label>
          <Input
            value={participantEmail}
            onChange={(event) => setParticipantEmail(event.target.value)}
            placeholder="active participant email"
            className="h-8 max-w-[280px] text-[12.5px]"
            disabled={busy}
          />
        </div>
      </div>

      <Separator />

      <div className="flex items-center justify-end gap-2 px-4 py-2.5">
        <Button
          size="sm"
          variant="outline"
          onClick={() => resolve('reject')}
          disabled={busy}
        >
          Reject, no link
        </Button>
        <Button size="sm" onClick={() => resolve('assign')} disabled={busy}>
          Link this person
        </Button>
      </div>
    </Card>
  )
}
