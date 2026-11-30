import type { AttendanceRecord, Page, Participant } from '@/api/types'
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
 * One participant's complete attendance history, all in one place -
 * every cycle, every technology - instead of the same person
 * appearing as a separate row per lecture on the Attendance page
 * itself. Opened by clicking a participant there.
 */
export function ParticipantAttendanceDialog({
  participant,
  onClose,
}: {
  participant: Participant | null
  onClose: () => void
}) {
  // Capped at 100 by the API - comfortably above what any one
  // person accumulates across cycles/technologies in this program.
  const attendance = useApi<Page<AttendanceRecord>>(
    participant
      ? `/attendance?page=1&page_size=100&participant_id=${participant.id}`
      : null,
  )

  return (
    <Dialog open={participant !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85svh] overflow-y-auto sm:max-w-2xl">
        {participant && (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                {participant.name}
                {participant.is_spoc && (
                  <Badge variant="secondary" className="text-[10.5px]">
                    SPOC
                  </Badge>
                )}
              </DialogTitle>
              <DialogDescription>
                {participant.email} · {participant.company_name}
                {participant.program_phase ? ` · ${participant.program_phase}` : ''}
              </DialogDescription>
            </DialogHeader>

            {attendance.data?.items.length ? (
              <Table>
                <TableHeader>
                  <TableRow>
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
                        {record.session_label ?? record.technology_name}
                      </TableCell>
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
                  : (attendance.error ?? 'No attendance recorded yet')}
              </p>
            )}

            {attendance.data && attendance.data.total > attendance.data.items.length && (
              <p className="text-muted-foreground mt-2 text-[12px]">
                Showing the first {attendance.data.items.length} of{' '}
                {attendance.data.total} records.
              </p>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
