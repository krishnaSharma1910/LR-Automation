import { useState, type KeyboardEvent } from 'react'
import { ChevronDown, History } from 'lucide-react'

import type { Company, Page, Participant } from '@/api/types'
import { ActiveBadge } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { useApi } from '@/hooks/useApi'

/**
 * One company, shown as a box - the merged company/participant view:
 * click anywhere on the card to expand it in place and see who's
 * currently active there, without leaving the page or opening a
 * separate dialog. Participants are only fetched once expanded.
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
  // for the rest, rather than trying to paginate inside a card.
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

  return (
    <Card className="overflow-hidden p-0">
      <div
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
        onClick={toggle}
        onKeyDown={onKeyDown}
        className="hover:bg-muted/50 cursor-pointer"
      >
        <CardHeader className="gap-2 px-4 pt-4 pb-3">
          <div className="flex items-start justify-between gap-2">
            <h3 className="font-heading text-[15px] leading-snug font-medium">
              {company.name}
            </h3>
            <ChevronDown
              className={cn(
                'text-muted-foreground size-4 shrink-0 transition-transform',
                expanded && 'rotate-180',
              )}
            />
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant="secondary" className="tabular-nums">
              {company.participant_count}{' '}
              active {company.participant_count === 1 ? 'participant' : 'participants'}
            </Badge>
            <ActiveBadge active={company.active} />
          </div>
        </CardHeader>
      </div>

      {expanded && (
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
                {participants.data.total} — see the Participants page, filtered
                to this company, for the rest.
              </p>
            )}
        </CardContent>
      )}
    </Card>
  )
}
