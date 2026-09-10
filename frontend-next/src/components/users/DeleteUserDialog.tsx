import { useState } from 'react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { usersChanged } from '@/api/invalidate'
import type { User } from '@/api/types'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

/** Confirms before permanently deleting a login account - unlike
 * deactivate/reactivate, this can't be undone from the UI, so it
 * gets an extra step deactivate never needed. */
export function DeleteUserDialog({
  user,
  onOpenChange,
  onDeleted,
}: {
  user: User | null
  onOpenChange: (open: boolean) => void
  onDeleted: () => void
}) {
  const [busy, setBusy] = useState(false)

  async function handleDelete() {
    if (!user) return
    setBusy(true)

    try {
      await api<void>(`/users/${user.id}`, { method: 'DELETE' })
      toast.success(`${user.email} deleted`)
      usersChanged()
      onOpenChange(false)
      onDeleted()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not delete account')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={user !== null} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Delete this account?</DialogTitle>
          <DialogDescription>
            {user && (
              <>
                <span className="font-medium text-foreground">{user.email}</span>{' '}
                will be permanently removed - not deactivated. They won't be
                able to sign in again, and this can't be undone from here.
              </>
            )}
          </DialogDescription>
        </DialogHeader>

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={busy}
            onClick={() => void handleDelete()}
          >
            {busy ? 'Deleting…' : 'Delete account'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
