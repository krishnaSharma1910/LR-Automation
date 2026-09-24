import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowLeft, CheckCircle2, Circle, ClipboardList } from 'lucide-react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { deepMentoringChanged } from '@/api/invalidate'
import type { ReviewSessionSummary, ZoomAttendeeReview } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'

/**
 * One session's unmatched Zoom attendees - resolved here (assign a
 * roster-linked member, or reject) instead of hand-editing
 * resolutions.csv. A resolution takes effect immediately (see
 * review_resolution.py) and a later re-upload of the same session
 * respects it rather than re-asking or duplicating attendance.
 *
 * The URL's `?session=` is the database session id - an
 * implementation detail, never something a reviewer types. Arriving
 * without one shows a queue built from /deep-mentoring/review/sessions
 * (group, session, pending count) instead of a bare number field, so
 * the only way in is by picking real business context, the same way
 * the "Review the N unmatched attendees" link on the Upload page
 * already works.
 */
export default function DeepMentoringReviewPage() {
  const [searchParams] = useSearchParams()
  const sessionParam = searchParams.get('session')

  return (
    <>
      <PageHeader description="Assign or reject the Zoom attendees an upload couldn't confidently match." />
      {sessionParam ? (
        <SessionReview sessionId={sessionParam} />
      ) : (
        <SessionPicker />
      )}
    </>
  )
}

function SessionPicker() {
  const { data: sessions, error, loading, refetch } = useApi<ReviewSessionSummary[]>(
    '/deep-mentoring/review/sessions',
  )

  if (loading) {
    return (
      <Card className="p-0">
        <LoadingRows />
      </Card>
    )
  }

  if (error) {
    return (
      <Card className="p-0">
        <ErrorState message={error} onRetry={refetch} />
      </Card>
    )
  }

  if (!sessions || !sessions.length) {
    return (
      <Card className="p-0">
        <EmptyState
          icon={<ClipboardList className="size-5" strokeWidth={1.7} />}
          title="Nothing to review"
          hint="Every uploaded session's attendees either matched automatically or have already been resolved."
        />
      </Card>
    )
  }

  return (
    <Card className="overflow-hidden p-0">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Group</TableHead>
            <TableHead>Session</TableHead>
            <TableHead>Pending</TableHead>
            <TableHead className="w-px text-right">
              <span className="sr-only">Actions</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {sessions.map((session) => (
            <TableRow key={session.session_id}>
              <TableCell className="font-medium">{session.group_name}</TableCell>
              <TableCell className="text-muted-foreground">
                Session {session.sequence_number}
              </TableCell>
              <TableCell>
                <Badge variant="secondary" className="bg-danger-soft text-danger">
                  {session.open_count} pending
                </Badge>
              </TableCell>
              <TableCell className="w-px text-right">
                <Button asChild size="sm">
                  <Link to={`/deep-mentoring/review?session=${session.session_id}`}>
                    Review
                  </Link>
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  )
}

function SessionReview({ sessionId }: { sessionId: string }) {
  const { data: rows, error, loading, refetch } = useApi<ZoomAttendeeReview[]>(
    `/deep-mentoring/sessions/${sessionId}/review`,
  )

  const header = rows && rows.length > 0 ? rows[0] : null

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/deep-mentoring/review"
          className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1.5 text-[12.5px] font-medium"
        >
          <ArrowLeft className="size-3.5" />
          All sessions
        </Link>

        {header && (
          <div className="flex items-center gap-2.5">
            <span className="text-[14px] font-semibold">{header.group_name}</span>
            <Badge variant="secondary">Session {header.sequence_number}</Badge>
            <Badge variant="secondary" className="bg-danger-soft text-danger">
              {rows!.length} pending
            </Badge>
          </div>
        )}
      </div>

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
            icon={<ClipboardList className="size-5" strokeWidth={1.7} />}
            title="Nothing to review"
            hint="Every attendee in this session either matched automatically or has already been resolved."
          />
        </Card>
      ) : (
        <div className="space-y-2.5">
          {rows.map((row) => (
            <ReviewRow key={row.id} row={row} onResolved={refetch} />
          ))}
        </div>
      )}
    </div>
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
      toast.error('Pick a candidate or enter the participant email to assign this to.')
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
      toast.success(
        action === 'assign'
          ? `Assigned to ${assignedEmail.trim()} and marked present`
          : 'Marked as not a participant',
      )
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
            {row.raw_email || 'no email in the Zoom export'}
          </span>
        </div>
        <span className="text-muted-foreground text-[12px] tabular-nums">
          {row.minutes ?? 0} min attended
        </span>
      </div>

      {row.reason && (
        <div className="bg-warning-soft/50 border-t px-4 py-1.5">
          <p className="text-[12px]">
            <span className="text-muted-foreground">Not auto-matched: </span>
            {row.reason}
          </p>
        </div>
      )}

      <Separator />

      <div className="px-4 py-2.5">
        <p className="text-muted-foreground mb-1.5 text-[11px] font-medium tracking-wide uppercase">
          Candidates from this group's roster
        </p>

        {row.candidates.length > 0 ? (
          <div className="divide-y overflow-hidden rounded-lg border">
            {row.candidates.map((candidate, index) => {
              const selected =
                Boolean(candidate.candidate_email) &&
                candidate.candidate_email === assignedEmail

              return (
                <button
                  key={index}
                  type="button"
                  onClick={() => setAssignedEmail(candidate.candidate_email)}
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
            No roster member in this group came close enough to suggest.
          </p>
        )}

        <div className="mt-2 flex items-center gap-2">
          <Label className="text-muted-foreground shrink-0 text-[12px]">
            Or assign a different email:
          </Label>
          <Input
            value={assignedEmail}
            onChange={(event) => setAssignedEmail(event.target.value)}
            placeholder="participant email"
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
          Not a participant
        </Button>
        <Button size="sm" onClick={() => resolve('assign')} disabled={busy}>
          Assign &amp; mark present
        </Button>
      </div>
    </Card>
  )
}
