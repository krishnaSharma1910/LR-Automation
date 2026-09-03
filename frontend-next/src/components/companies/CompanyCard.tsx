import { useState, type KeyboardEvent } from 'react'
import { ChevronDown, History } from 'lucide-react'

import type { Company, Page, Participant } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { useApi } from '@/hooks/useApi'

/**
 * One company, as a single row - the merged company/participant
 * view: click anywhere on the row to expand it in place and see
 * who's currently active there, without leaving the page or opening
 * a separate dialog. Participants are only fetched once expanded.
 *
 * The header intentionally does NOT show an "Active"/"Inactive"
 * badge for an active company - every company is active right now,
 * so a badge that never varies is just noise, and next to a
 * genuinely low participant count it reads as actively misleading.
 * It only appears for the (currently hypothetical, but real once a
 * company is retired) inactive case, where it's actually signal.
 */
export function CompanyCard({
  company,
  onViewAttendance,
}: {
  company: Company
  onViewAttendance: (company: Company) => void
}) {
  const [expanded, setExpanded] = useState(false)

  // page_size is capped at 100 by the API on every list endpoint -
  // for a company with more active participants than that (Bosch,
  // at 229), this shows the first 100 and points to the full,
  // paginated Participants page (already filterable by company)
  // for the rest, rather than trying to paginate inside a row.
  const participants = useApi<Page<Participant>>(
    expanded
      ? `/participants?page=1&page_size=100&company_id=${company.id}&is_active=true`
      : null,
  )

  function toggle() {
    setExpanded((current) => !current)
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      toggle()
    }
  }

  const trainees = company.participant_count - company.spoc_count

  return (
    <Card className="overflow-hidden p-0">
      <div
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
        onClick={toggle}
        onKeyDown={onKeyDown}
        className="hover:bg-muted/50 flex cursor-pointer items-center justify-between gap-3 px-4 py-3 transition-colors"
      >
        <div className="flex min-w-0 items-center gap-2.5">
          <ChevronDown
            className={cn(
              'text-muted-foreground size-4 shrink-0 transition-transform duration-200',
              expanded && 'rotate-180',
            )}
          />
          <h3 className="font-heading truncate text-[14.5px] leading-snug font-medium">
            {company.name}
          </h3>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <Badge variant="secondary" className="tabular-nums">
            {trainees} active {trainees === 1 ? 'participant' : 'participants'}
          </Badge>
          {company.spoc_count > 0 && (
            <Badge variant="secondary" className="tabular-nums">
              {company.spoc_count} SPOC{company.spoc_count === 1 ? '' : 's'}
            </Badge>
          )}
          {!company.active && (
            <Badge variant="secondary" className="bg-danger-soft text-danger">
              Inactive
            </Badge>
          )}
        </div>
      </div>

      {/* grid-rows 0fr->1fr, not height:auto, so an unknown content
          height (the participant list can be 1 row or 100) still
          animates smoothly with no JS measurement needed. */}
      <div
        className={cn(
          'grid transition-[grid-template-rows] duration-300 ease-out',
          expanded ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]',
        )}
      >
        <div className="overflow-hidden">
          <CardContent className="border-t px-4 pt-3 pb-4">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-muted-foreground text-[11px] font-medium tracking-wide uppercase">
                Active participants
              </span>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 text-[12px]"
                onClick={(event) => {
                  event.stopPropagation()
                  onViewAttendance(company)
                }}
              >
                <History className="size-3.5" />
                Recent attendance
              </Button>
            </div>

            {participants.data?.items.length ? (
              <ul className="divide-border -mx-1 max-h-80 divide-y overflow-y-auto">
                {participants.data.items.map((participant) => (
                  <li
                    key={participant.id}
                    className="flex items-center justify-between gap-3 px-1 py-1.5 text-[13px]"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate font-medium">
                          {participant.name}
                        </span>
                        {participant.is_spoc && (
                          <Badge variant="secondary" className="shrink-0 text-[10px]">
                            SPOC
                          </Badge>
                        )}
                      </div>
                      <span className="text-muted-foreground block truncate text-[12px]">
                        {participant.email}
                      </span>
                    </div>
                    <span className="text-muted-foreground shrink-0 text-[12px] whitespace-nowrap">
                      {participant.program_phase ?? '—'}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground py-2 text-[13px]">
                {participants.loading
                  ? 'Loading…'
                  : (participants.error ?? 'No active participants')}
              </p>
            )}

            {participants.data &&
              participants.data.total > participants.data.items.length && (
                <p className="text-muted-foreground mt-2 text-[12px]">
                  Showing {participants.data.items.length} of{' '}
                  {participants.data.total} — see the Participants page,
                  filtered to this company, for the rest.
                </p>
              )}
          </CardContent>
        </div>
      </div>
    </Card>
  )
}
