import type { AttendanceRecord, Company, Page } from '@/api/types'
import { MinutesCell } from '@/components/MinutesCell'
import { AttendanceStatusBadge } from '@/components/StatusBadge'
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

export function CompanyDetailDialog({
  company,
  onClose,
}: {
  company: Company | null
  onClose: () => void
}) {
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
