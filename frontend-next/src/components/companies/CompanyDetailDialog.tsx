import type { AttendanceRecord, Company, Page, Participant } from '@/api/types'
import { MinutesCell } from '@/components/MinutesCell'
import { AttendanceStatusBadge } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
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

/**
 * Company's own drill-down into its roster and recent attendance -
 * opened from a click on the company row (CompaniesPage), so there's
 * no separate page to navigate to see who's currently active at a
 * given company.
 */
export function CompanyDetailDialog({
  company,
  onClose,
}: {
  company: Company | null
  onClose: () => void
}) {
  // page_size is capped at 100 by the API on every list endpoint -
  // for a company with more active participants than that (Bosch,
  // at 229), this shows the first 100 and points to the full,
  // paginated Participants page (already filterable by company)
  // for the rest, rather than trying to paginate inside a dialog.
  const participants = useApi<Page<Participant>>(
    company
      ? `/participants?page=1&page_size=100&company_id=${company.id}&is_active=true`
      : null,
  )

  const attendance = useApi<Page<AttendanceRecord>>(
    company ? `/companies/${company.id}/attendance?page=1&page_size=15` : null,
  )

  return (
    <Dialog open={company !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85svh] overflow-y-auto sm:max-w-3xl">
        {company && (
          <>
            <DialogHeader>
              <DialogTitle>{company.name}</DialogTitle>
              <DialogDescription>
                Worksheet “{company.worksheet_name}” — {company.participant_count}{' '}
                active {company.participant_count === 1 ? 'participant' : 'participants'}
              </DialogDescription>
            </DialogHeader>

            <Separator />

            <section>
              <h3 className="text-muted-foreground mb-2 text-[11px] font-medium tracking-wide uppercase">
                Active participants
              </h3>

              {participants.data?.items.length ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Name</TableHead>
                      <TableHead>Email</TableHead>
                      <TableHead>Phase</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {participants.data.items.map((participant) => (
                      <TableRow key={participant.id}>
                        <TableCell className="font-medium">
                          <span className="flex items-center gap-2">
                            {participant.name}
                            {participant.is_spoc && (
                              <Badge variant="secondary" className="text-[10.5px]">
                                SPOC
                              </Badge>
                            )}
                          </span>
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {participant.email}
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {participant.program_phase ?? '—'}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              ) : (
                <p className="text-muted-foreground py-3 text-[13px]">
                  {participants.loading
                    ? 'Loading…'
                    : (participants.error ?? 'No active participants')}
                </p>
              )}

              {participants.data && participants.data.total > participants.data.items.length && (
                <p className="text-muted-foreground mt-2 text-[12px]">
                  Showing {participants.data.items.length} of {participants.data.total} —
                  see the Participants page, filtered to this company, for the rest.
                </p>
              )}
            </section>

            <Separator />

            <section>
              <h3 className="text-muted-foreground mb-2 text-[11px] font-medium tracking-wide uppercase">
                Recent attendance
              </h3>

              {attendance.data?.items.length ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Participant</TableHead>
                      <TableHead>Technology</TableHead>
                      <TableHead>Cycle</TableHead>
                      <TableHead>Minutes</TableHead>
                      <TableHead>Status</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {attendance.data.items.map((record) => (
                      <TableRow key={record.id}>
                        <TableCell className="font-medium">
                          {record.participant_name}
                        </TableCell>
                        <TableCell>{record.technology_name}</TableCell>
                        <TableCell className="text-muted-foreground whitespace-nowrap">
                          {record.month} {record.year}
                        </TableCell>
                        <TableCell>
                          <MinutesCell record={record} />
                        </TableCell>
                        <TableCell>
                          <AttendanceStatusBadge status={record.status} />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              ) : (
                <p className="text-muted-foreground py-3 text-[13px]">
                  {attendance.loading
                    ? 'Loading…'
                    : (attendance.error ?? 'No attendance yet')}
                </p>
              )}
            </section>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
