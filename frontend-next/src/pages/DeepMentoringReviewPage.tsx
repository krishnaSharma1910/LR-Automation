import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Check, X } from 'lucide-react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { deepMentoringChanged } from '@/api/invalidate'
import type { ZoomAttendeeReview } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import { useApi } from '@/hooks/useApi'

/**
 * One session's unmatched Zoom attendees - resolved here (assign
 * a roster-linked member, or reject) instead of hand-editing
 * resolutions.csv. A resolution takes effect immediately (see
 * review_resolution.py) and a later re-upload of the same session
 * respects it rather than re-asking or duplicating attendance.
 */
export default function DeepMentoringReviewPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const sessionParam = searchParams.get('session')
  const [sessionInput, setSessionInput] = useState(sessionParam ?? '')

  const { data: rows, error, loading, refetch } = useApi<ZoomAttendeeReview[]>(
    sessionParam ? `/deep-mentoring/sessions/${sessionParam}/review` : null,
  )

  function goToSession(event: FormEvent) {
    event.preventDefault()
    if (sessionInput.trim()) setSearchParams({ session: sessionInput.trim() })
  }

  return (
    <>
      <PageHeader description="Assign or reject the Zoom attendees this session's upload couldn't confidently match." />

      {!sessionParam ? (
        <Card>
          <div className="space-y-3 p-4">
            <p className="text-[13px] font-medium">Which session?</p>
            <p className="text-muted-foreground text-[12.5px]">
              Follow the "Review" link after an upload, or enter a session id directly.
            </p>
            <form onSubmit={goToSession} className="flex items-center gap-2">
              <Input
                value={sessionInput}
                onChange={(event) => setSessionInput(event.target.value)}
                placeholder="Session id"
                className="w-[160px]"
                type="number"
                min={1}
              />
              <Button type="submit" size="sm" variant="secondary">
                Open
              </Button>
            </form>
          </div>
        </Card>
      ) : loading ? (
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
            hint="Every attendee in this session either matched automatically or has already been resolved."
          />
        </Card>
      ) : (
        <div className="space-y-3">
          {rows.map((row) => (
            <ReviewRow key={row.id} row={row} onResolved={refetch} />
          ))}
        </div>
      )}
    </>
  )
}

function ReviewRow({
  row,
  onResolved,
}: {
  row: ZoomAttendeeReview
  onResolved: () => void
}) {
  const bestCandidate = row.candidates[0]
  const [assignedEmail, setAssignedEmail] = useState(bestCandidate?.candidate_email ?? '')
  const [busy, setBusy] = useState(false)

  async function resolve(action: 'assign' | 'reject') {
    if (action === 'assign' && !assignedEmail.trim()) {
      toast.error('Enter the participant email to assign this to.')
      return
    }

    setBusy(true)
    try {
      await api(`/deep-mentoring/review/zoom-attendee/${row.id}/resolve`, {
        method: 'POST',
        body: {
          action,
          assigned_email: action === 'assign' ? assignedEmail.trim() : null,
        },
      })
      toast.success(action === 'assign' ? 'Assigned' : 'Rejected')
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
            {row.raw_email || 'no email'} · {row.minutes ?? 0} min
          </p>
        </div>
        {row.reason && (
          <p className="text-muted-foreground max-w-sm text-[12px]">{row.reason}</p>
        )}
      </div>

      {row.candidates.length > 0 && (
        <>
          <Separator />
          <div className="flex flex-wrap gap-2 px-4 py-2.5">
            {row.candidates.map((candidate, index) => (
              <Badge
                key={index}
                variant="secondary"
                className="cursor-pointer"
                onClick={() => setAssignedEmail(candidate.candidate_email)}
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
          value={assignedEmail}
          onChange={(event) => setAssignedEmail(event.target.value)}
          placeholder="participant email to assign"
          className="w-[280px]"
          disabled={busy}
        />
        <Button size="sm" onClick={() => resolve('assign')} disabled={busy}>
          <Check className="size-4" />
          Assign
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
