import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { participantsChanged } from '@/api/invalidate'
import type { Company, Participant } from '@/api/types'
import { useAuth } from '@/auth/auth-context'
import { FilterSelect } from '@/components/FilterSelect'
import { Button } from '@/components/ui/button'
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

/**
 * Name / email / company only, matching ROSTER_SNAPSHOTS.md's
 * explicit scope for this dialog - SPOC and program phase stay
 * editable only via direct DB access for now, not because they
 * matter less, but because widening scope here wasn't asked for.
 *
 * This is the first place in the app that calls
 * `PATCH /participants/{id}` - before this dialog existed, a
 * genuine correction (e.g. a mistyped registered email) had no
 * UI path at all and needed a direct, one-off fix.
 */
export function EditParticipantDialog({
  participant,
  companies,
  onClose,
  onSaved,
}: {
  participant: Participant | null
  companies: Company[]
  onClose: () => void
  /** Called after a successful save the list/detail view needs to reflect. */
  onSaved: () => void
}) {
  const { email: currentUser } = useAuth()

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [companyId, setCompanyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Re-seeds the form fields whenever a different participant is
  // opened, without an effect - same "compare during render"
  // pattern ParticipantsPage uses for its selection reset.
  const [loadedFor, setLoadedFor] = useState<number | null>(null)
  if (participant && participant.id !== loadedFor) {
    setLoadedFor(participant.id)
    setName(participant.name)
    setEmail(participant.email)
    setCompanyId(String(participant.company_id))
    setError(null)
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!participant || !companyId) return

    setError(null)
    setBusy(true)

    try {
      await api<Participant>(`/participants/${participant.id}`, {
        method: 'PATCH',
        body: {
          name: name.trim(),
          email: email.trim(),
          company_id: Number(companyId),
          changed_by: currentUser ?? 'api',
        },
      })

      toast.success(`${name.trim()} updated`)
      participantsChanged()
      onClose()
      onSaved()
    } catch (err) {
      // A 409 here means the new email collides with someone
      // else's record - shown inline, since it's a problem with
      // the form, not a background failure.
      setError(err instanceof Error ? err.message : 'Could not save changes')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={participant !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>Edit participant</DialogTitle>
            <DialogDescription>
              Changes are logged to this participant's history and take effect
              immediately.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-4">
            <div className="space-y-2">
              <Label htmlFor="ep-name">Name</Label>
              <Input
                id="ep-name"
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="ep-email">Email</Label>
              <Input
                id="ep-email"
                type="email"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </div>

            <div className="space-y-2">
              <Label>Company</Label>
              <FilterSelect
                ariaLabel="Company"
                className="w-full"
                placeholder="Choose a company"
                value={companyId}
                onChange={setCompanyId}
                options={companies.map((company) => ({
                  value: String(company.id),
                  label: company.name,
                }))}
              />
            </div>

            {error && (
              <p
                role="alert"
                className="bg-danger-soft text-danger rounded-lg px-3 py-2 text-[12.5px]"
              >
                {error}
              </p>
            )}
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? 'Saving…' : 'Save changes'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
