import { useState } from 'react'
import { Pencil } from 'lucide-react'

import type {
  AttendanceRecord,
  Company,
  Page,
  Participant,
  ParticipantAuditLog,
} from '@/api/types'
import { useAuth } from '@/auth/auth-context'
import { MinutesCell } from '@/components/MinutesCell'
import { ActiveBadge, AttendanceStatusBadge } from '@/components/StatusBadge'
import { DeactivateDialog } from '@/components/participants/DeactivateDialog'
import { EditParticipantDialog } from '@/components/participants/EditParticipantDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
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
import { useParticipantActivation } from '@/hooks/useParticipantActivation'
import { formatDateTime } from '@/lib/format'

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5">
      <span className="text-muted-foreground text-[12.5px]">{label}</span>
      <span className="text-right text-[13px] font-medium">{children}</span>
    </div>
  )
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="text-muted-foreground mb-2 text-[11px] font-medium tracking-wide uppercase">
      {children}
    </h3>
  )
}

export function ParticipantDetailDialog({
  participant,
  companies,
  onClose,
  onChanged,
}: {
  participant: Participant | null
  companies: Company[]
  onClose: () => void
  /** Called after a change the list needs to reflect. */
  onChanged: () => void
}) {
  const { email } = useAuth()
  const [confirmingDeactivate, setConfirmingDeactivate] = useState(false)
  const [editing, setEditing] = useState(false)

  const id = participant?.id ?? null

  const attendance = useApi<Page<AttendanceRecord>>(
    id ? `/participants/${id}/attendance?page=1&page_size=10` : null,
  )
  const audit = useApi<Page<ParticipantAuditLog>>(
    id ? `/participants/${id}/audit-log?page=1&page_size=10` : null,
  )

  const { busy, reactivate, deactivate } = useParticipantActivation(email, () => {
    onChanged()
    onClose()
  })

  function confirmDeactivate(reason: string | null) {
    if (!participant) return
    setConfirmingDeactivate(false)
    void deactivate([participant], reason)
  }

  return (
    <>
      <Dialog open={participant !== null} onOpenChange={(open) => !open && onClose()}>
        <DialogContent className="max-h-[85svh] overflow-y-auto sm:max-w-2xl">
          {participant && (
            <>
              <DialogHeader>
                <DialogTitle className="flex items-center gap-2">
                  {participant.name}
                  {participant.is_spoc && <Badge variant="secondary">SPOC</Badge>}
                </DialogTitle>
                <DialogDescription>{participant.email}</DialogDescription>
              </DialogHeader>

              <div className="divide-border divide-y">
                <Field label="Company">{participant.company_name}</Field>
                <Field label="Program phase">
                  {participant.program_phase ?? '—'}
                </Field>
                <Field label="SPOC">
                  {participant.is_spoc ? 'Yes — excluded from tallies' : 'No'}
                </Field>
                <Field label="Status">
                  <ActiveBadge active={participant.is_active} />
                </Field>
              </div>

              <Separator />

              <section>
                <SectionTitle>Recent attendance</SectionTitle>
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
                          <TableCell>{record.technology_name}</TableCell>
                          <TableCell className="text-muted-foreground">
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
                    {attendance.loading ? 'Loading…' : 'No attendance yet'}
                  </p>
                )}
              </section>

              <Separator />

              <section>
                <SectionTitle>Change history</SectionTitle>
                {audit.data?.items.length ? (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Field</TableHead>
                        <TableHead>Change</TableHead>
                        <TableHead>When</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {audit.data.items.map((entry) => (
                        <TableRow key={entry.id}>
                          <TableCell>{entry.field}</TableCell>
                          <TableCell className="text-muted-foreground">
                            {entry.old_value ?? '—'} → {entry.new_value ?? '—'}
                          </TableCell>
                          <TableCell className="text-muted-foreground whitespace-nowrap">
                            {formatDateTime(entry.changed_at)}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                ) : (
                  <p className="text-muted-foreground py-3 text-[13px]">
                    {audit.loading ? 'Loading…' : 'No history'}
                  </p>
                )}
              </section>

              <DialogFooter>
                <Button variant="outline" onClick={() => setEditing(true)} disabled={busy}>
                  <Pencil className="size-4" />
                  Edit
                </Button>
                <Button
                  variant={participant.is_active ? 'destructive' : 'outline'}
                  onClick={() =>
                    participant.is_active
                      ? setConfirmingDeactivate(true)
                      : void reactivate([participant])
                  }
                  disabled={busy}
                >
                  {participant.is_active ? 'Deactivate' : 'Reactivate'}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>

      <DeactivateDialog
        participants={confirmingDeactivate && participant ? [participant] : []}
        busy={busy}
        onClose={() => setConfirmingDeactivate(false)}
        onConfirm={confirmDeactivate}
      />

      <EditParticipantDialog
        participant={editing ? participant : null}
        companies={companies}
        onClose={() => setEditing(false)}
        onSaved={() => {
          // Closes the detail dialog too, same as deactivate/reactivate
          // above - `participant` is a snapshot the parent passed in,
          // so refetching the list alone wouldn't update what's shown
          // here.
          setEditing(false)
          onChanged()
          onClose()
        }}
      />
    </>
  )
}
