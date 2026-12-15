import { useState, type FormEvent } from 'react'
import { Plus } from 'lucide-react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { sessionsChanged } from '@/api/invalidate'
import {
  MEETING_FORMATS,
  type ScheduledSession,
  type SessionUpdateRequest,
  type Technology,
  type Trainer,
  type TrainerCreateRequest,
} from '@/api/types'
import { FilterSelect } from '@/components/FilterSelect'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useApi } from '@/hooks/useApi'

type MeetingFormat = (typeof MEETING_FORMATS)[number]['value']

/**
 * Which monthly report a session's attendance goes into, how the
 * meeting is run, and who trains it. Opened with a session; the
 * dialog is keyed on it by the caller, so every open starts from
 * that session's saved values - or, for a session not linked yet,
 * from what its subject says (the server's `suggestion`).
 */
export function SessionEditDialog({
  session,
  onClose,
  onSaved,
}: {
  session: ScheduledSession
  onClose: () => void
  onSaved: (session: ScheduledSession) => void
}) {
  const suggestion = session.suggestion
  const [technologyId, setTechnologyId] = useState<string | null>(
    String(session.technology_id ?? suggestion?.technology_id ?? '') || null,
  )
  const [cohort, setCohort] = useState(session.cohort ?? suggestion?.cohort ?? '')
  const [phase, setPhase] = useState(session.phase ?? suggestion?.phase ?? '')
  // Lecture is preselected - the usual case.
  const [meetingFormat, setMeetingFormat] = useState<MeetingFormat>(
    session.meeting_format ?? 'lecture',
  )
  const [trainerIds, setTrainerIds] = useState<number[]>(
    session.trainers.map((trainer) => trainer.id),
  )
  const [saving, setSaving] = useState(false)

  const [newName, setNewName] = useState('')
  const [newEmail, setNewEmail] = useState('')
  const [newInternal, setNewInternal] = useState(false)
  const [adding, setAdding] = useState(false)

  const { data: technologies } = useApi<Technology[]>('/technologies')
  const { data: trainers, refetch: refetchTrainers } = useApi<Trainer[]>('/trainers')

  // A trainer retired since being picked still shows, so they can be removed.
  const trainerChoices = [
    ...(trainers ?? []),
    ...session.trainers.filter(
      (picked) => !(trainers ?? []).some((trainer) => trainer.id === picked.id),
    ),
  ]

  async function save(event: FormEvent) {
    event.preventDefault()
    setSaving(true)

    const body: SessionUpdateRequest = {
      technology_id: technologyId ? Number(technologyId) : null,
      cohort: cohort.trim() || null,
      phase: phase.trim() || null,
      meeting_format: meetingFormat,
      trainer_ids: trainerIds,
    }

    try {
      const saved = await api<ScheduledSession>(`/sessions/${session.id}`, {
        method: 'PATCH',
        body,
      })
      sessionsChanged()
      toast.success('Session saved')
      onSaved(saved)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not save the session')
    } finally {
      setSaving(false)
    }
  }

  async function addTrainer() {
    setAdding(true)

    const body: TrainerCreateRequest = {
      name: newName.trim(),
      email: newEmail.trim(),
      is_internal: newInternal,
    }

    try {
      const trainer = await api<Trainer>('/trainers', { method: 'POST', body })
      setTrainerIds((ids) => [...ids, trainer.id])
      setNewName('')
      setNewEmail('')
      setNewInternal(false)
      sessionsChanged()
      refetchTrainers()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not add the trainer')
    } finally {
      setAdding(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={save} className="space-y-5">
          <DialogHeader>
            <DialogTitle>Edit session</DialogTitle>
            <DialogDescription className="break-words">
              {session.subject ?? session.webinar_title ?? `Session ${session.id}`}
            </DialogDescription>
          </DialogHeader>

          <section className="space-y-3">
            <div>
              <h3 className="text-[13px] font-semibold">Report</h3>
              <p className="text-muted-foreground text-[12.5px]">
                {session.report_month
                  ? `Attendance goes into the ${session.report_month} ${session.report_year} report for this cohort and phase.`
                  : 'This session has no start time yet, so its month is unknown.'}
                {!session.technology_id &&
                  suggestion &&
                  ' Filled in from the subject - check before saving.'}
              </p>
            </div>

            <div className="grid grid-cols-[1fr_90px_90px] gap-2">
              <div className="space-y-1.5">
                <Label>Technology</Label>
                <FilterSelect
                  ariaLabel="Technology"
                  className="w-full"
                  value={technologyId}
                  onChange={setTechnologyId}
                  placeholder="Choose…"
                  options={(technologies ?? [])
                    .map((technology) => ({
                      value: String(technology.id),
                      label: technology.name,
                    }))
                    .sort((a, b) => a.label.localeCompare(b.label))}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="session-cohort">Cohort</Label>
                <Input
                  id="session-cohort"
                  inputMode="numeric"
                  value={cohort}
                  onChange={(event) => setCohort(event.target.value)}
                  placeholder="6"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="session-phase">Phase</Label>
                <Input
                  id="session-phase"
                  inputMode="numeric"
                  value={phase}
                  onChange={(event) => setPhase(event.target.value)}
                  placeholder="2"
                />
              </div>
            </div>
          </section>

          <section className="space-y-1.5">
            <Label>Meeting format</Label>
            <FilterSelect
              ariaLabel="Meeting format"
              className="w-[200px]"
              value={meetingFormat}
              onChange={(value) => setMeetingFormat((value as MeetingFormat) ?? 'lecture')}
              options={MEETING_FORMATS.map((format) => ({ ...format }))}
            />
          </section>

          <section className="space-y-2">
            <div>
              <h3 className="text-[13px] font-semibold">Trainers</h3>
              <p className="text-muted-foreground text-[12.5px]">
                Left out of this session's attendance and counted separately.
              </p>
            </div>

            {trainerChoices.length > 0 ? (
              <ul className="max-h-40 space-y-1.5 overflow-y-auto">
                {trainerChoices.map((trainer) => (
                  <li key={trainer.id}>
                    <label className="flex items-center gap-2 text-[13px]">
                      <Checkbox
                        checked={trainerIds.includes(trainer.id)}
                        onCheckedChange={(checked) =>
                          setTrainerIds((ids) =>
                            checked
                              ? [...ids, trainer.id]
                              : ids.filter((id) => id !== trainer.id),
                          )
                        }
                      />
                      <span className="font-medium">{trainer.name}</span>
                      <span className="text-muted-foreground truncate">
                        {trainer.email}
                        {trainer.is_internal && ' · Foundation'}
                        {!trainer.active && ' · retired'}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground text-[12.5px]">No trainers yet.</p>
            )}

            <div className="bg-muted/40 space-y-2 rounded-xl p-3">
              <p className="text-[12.5px] font-medium">New trainer</p>
              <div className="grid grid-cols-2 gap-2">
                <Input
                  aria-label="Trainer name"
                  value={newName}
                  onChange={(event) => setNewName(event.target.value)}
                  placeholder="Name"
                />
                <Input
                  aria-label="Trainer email"
                  type="email"
                  value={newEmail}
                  onChange={(event) => setNewEmail(event.target.value)}
                  placeholder="Email"
                />
              </div>
              <div className="flex items-center justify-between gap-2">
                <label className="flex items-center gap-2 text-[12.5px]">
                  <Checkbox
                    checked={newInternal}
                    onCheckedChange={(checked) => setNewInternal(checked === true)}
                  />
                  Foundation staff
                </label>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  disabled={adding || !newName.trim() || !newEmail.trim()}
                  onClick={() => void addTrainer()}
                >
                  <Plus className="size-4" />
                  Add and pick
                </Button>
              </div>
            </div>
          </section>

          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={saving}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
