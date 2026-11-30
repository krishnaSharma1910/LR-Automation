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
 * A company's recent attendance across every participant - opened
 * from a company card's "Recent attendance" action (CompaniesPage).
 * Who's currently active at this company is shown directly on the
 * card itself, not here - see CompanyCard.
 */
export function CompanyDetailDialog({
  company,
  onClose,
}: {
  company: Company | null
  onClose: () => void
}) {
  const attendance = useApi<Page<AttendanceRecord>>(
    company ? `/companies/${company.id}/attendance?page=1&page_size=20` : null,
  )

  return (
    <Dialog open={company !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85svh] overflow-y-auto sm:max-w-2xl">
        {company && (
          <>
            <DialogHeader>
              <DialogTitle>{company.name} — recent attendance</DialogTitle>
              <DialogDescription>
                The most recent attendance records across every participant at
                this company.
              </DialogDescription>
            </DialogHeader>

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
                      <TableCell>{record.session_label ?? record.technology_name}</TableCell>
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
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
