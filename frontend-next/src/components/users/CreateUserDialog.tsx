import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { usersChanged } from '@/api/invalidate'
import type { User } from '@/api/types'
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

// The full set of roles lr/core/roles.py defines - not just the two
// human tiers. service/send_engine are machine accounts (Campaign
// intake relay, Campaign Send Engine) that also only ever get created
// here, since there is no self-service signup.
const ROLE_OPTIONS = [
  { value: 'admin', label: 'Admin' },
  { value: 'super_admin', label: 'Super Admin' },
  { value: 'service', label: 'Service' },
  { value: 'send_engine', label: 'Send engine' },
]

/** Super-Admin-only: creates a new login account directly - no
 * self-service signup exists yet, so this is the only way in. */
export function CreateUserDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreated: () => void
}) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<string | null>('admin')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function reset() {
    setEmail('')
    setPassword('')
    setRole('admin')
    setError(null)
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setBusy(true)

    try {
      await api<User>('/users', {
        method: 'POST',
        body: { email: email.trim(), password, role: role ?? 'admin' },
      })

      toast.success(`Account created for ${email.trim()}`)
      usersChanged()
      reset()
      onOpenChange(false)
      onCreated()
    } catch (err) {
      // A 400 here means a duplicate email or too-short a password
      // - shown inline, since it is a problem with the form.
      setError(err instanceof Error ? err.message : 'Could not create account')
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
            <DialogTitle>New account</DialogTitle>
            <DialogDescription>
              Restricted to @nasscomfoundation.org addresses. Share the
              password with them directly - there's no email delivery yet.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-4">
            <div className="space-y-2">
              <Label htmlFor="cu-email">Email</Label>
              <Input
                id="cu-email"
                type="email"
                required
                placeholder="name@nasscomfoundation.org"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="cu-password">Initial password</Label>
              <Input
                id="cu-password"
                type="text"
                required
                minLength={8}
                placeholder="At least 8 characters"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </div>

            <div className="space-y-2">
              <Label>Role</Label>
              <FilterSelect
                ariaLabel="Role"
                className="w-full"
                value={role}
                onChange={setRole}
                options={ROLE_OPTIONS}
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
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? 'Creating…' : 'Create account'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
