import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { participantsChanged } from '@/api/invalidate'
import type { Company, Participant } from '@/api/types'
import { useAuth } from '@/auth/auth-context'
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

export function CreateParticipantDialog({
  open,
  onOpenChange,
  companies,
  onCreated,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  companies: Company[]
  onCreated: () => void
}) {
  const { email: currentUser } = useAuth()

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [companyId, setCompanyId] = useState<string | null>(null)
  const [isSpoc, setIsSpoc] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function reset() {
    setName('')
    setEmail('')
    setCompanyId(null)
    setIsSpoc(false)
    setError(null)
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setError(null)

    if (!companyId) {
      setError('Choose a company')
      return
    }

    setBusy(true)

    try {
      await api<Participant>('/participants', {
        method: 'POST',
        body: {
          name: name.trim(),
          email: email.trim(),
          company_id: Number(companyId),
          is_spoc: isSpoc,
          changed_by: currentUser ?? 'api',
        },
      })

      toast.success('Participant created')
      participantsChanged()
      reset()
      onOpenChange(false)
      onCreated()
    } catch (err) {
      // A 409 here means the email already exists. Shown inline
      // rather than as a toast: it is a problem with the form,
      // and the form is where it can be fixed.
      setError(err instanceof Error ? err.message : 'Could not create participant')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset()
        onOpenChange(next)
      }}
    >
      <DialogContent className="sm:max-w-md">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>New participant</DialogTitle>
            <DialogDescription>
              Adds someone to the roster. Their attendance is matched by email.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-4">
            <div className="space-y-2">
              <Label htmlFor="cp-name">Name</Label>
              <Input
                id="cp-name"
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="cp-email">Email</Label>
              <Input
                id="cp-email"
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

            <label className="flex items-start gap-2.5">
              <Checkbox
                checked={isSpoc}
                onCheckedChange={(checked) => setIsSpoc(checked === true)}
                className="mt-0.5"
              />
              <span className="text-[13px] leading-snug">
                SPOC
                <span className="text-muted-foreground block text-[12px]">
                  Attends sessions but is excluded from every count and average.
                </span>
              </span>
            </label>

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
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? 'Creating…' : 'Create participant'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
