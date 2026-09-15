import { useState } from 'react'
import { MoreVertical, Plus, ShieldCheck, Trash2, UserCheck, UserX } from 'lucide-react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { usersChanged } from '@/api/invalidate'
import type { User } from '@/api/types'
import { useAuth } from '@/auth/auth-context'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { ActiveBadge } from '@/components/StatusBadge'
import { CreateUserDialog } from '@/components/users/CreateUserDialog'
import { DeleteUserDialog } from '@/components/users/DeleteUserDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useApi } from '@/hooks/useApi'

// An unrecognised role shows its raw value instead of defaulting to
// "Admin", which would misstate what the account is allowed to do.
const ROLE_LABELS: Record<string, string> = {
  super_admin: 'Super Admin',
  admin: 'Admin',
  service: 'Service',
  send_engine: 'Send engine',
}

/**
 * Super-Admin-only account management (see lr/api/routers/users.py
 * - every route here 403s for a plain admin, this page is simply
 * never reachable to see that happen). No self-service signup
 * exists, so this is the only way a new Admin account gets created
 * without a terminal.
 */
export default function UsersPage() {
  const { email: currentUserEmail } = useAuth()

  const { data, error, loading, refetch } = useApi<User[]>('/users')
  const [creating, setCreating] = useState(false)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [deleting, setDeleting] = useState<User | null>(null)

  async function toggleActive(user: User) {
    setBusyId(user.id)

    try {
      await api<User>(`/users/${user.id}/${user.is_active ? 'deactivate' : 'reactivate'}`, {
        method: 'POST',
      })
      toast.success(
        `${user.email} ${user.is_active ? 'deactivated' : 'reactivated'}`,
      )
      usersChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not update account')
    } finally {
      setBusyId(null)
    }
  }

  const users = data ?? []

  return (
    <>
      <PageHeader description="Who can sign in, and at which level. Super Admin can manage config and other accounts; Admin is everything else this app already does.">
        <Button size="sm" onClick={() => setCreating(true)}>
          <Plus className="size-4" />
          New account
        </Button>
      </PageHeader>

      <Card className="overflow-hidden p-0">
        {loading ? (
          <LoadingRows />
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : !users.length ? (
          <EmptyState
            icon={<ShieldCheck className="size-5" strokeWidth={1.7} />}
            title="No accounts yet"
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Email</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="w-px text-right whitespace-nowrap">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>

            <TableBody>
              {users.map((user) => {
                const isSelf = user.email === currentUserEmail

                return (
                  <TableRow key={user.id}>
                    <TableCell className="font-medium">
                      {user.email}
                      {isSelf && (
                        <span className="text-muted-foreground ml-1.5 text-[12px]">
                          (you)
                        </span>
                      )}
                    </TableCell>
                    <TableCell>
                      <Badge variant="secondary">
                        {ROLE_LABELS[user.role] ?? user.role}
                      </Badge>
                    </TableCell>
                    <TableCell>
                      <ActiveBadge active={user.is_active} />
                    </TableCell>
                    <TableCell className="w-px text-right whitespace-nowrap">
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-8"
                            aria-label="More actions"
                            disabled={busyId === user.id || isSelf}
                          >
                            <MoreVertical className="size-4" />
                          </Button>
                        </DropdownMenuTrigger>

                        <DropdownMenuContent align="end">
                          {user.is_active ? (
                            <DropdownMenuItem
                              variant="destructive"
                              onSelect={() => void toggleActive(user)}
                            >
                              <UserX className="size-4" />
                              Deactivate
                            </DropdownMenuItem>
                          ) : (
                            <DropdownMenuItem onSelect={() => void toggleActive(user)}>
                              <UserCheck className="size-4" />
                              Reactivate
                            </DropdownMenuItem>
                          )}
                          <DropdownMenuItem
                            variant="destructive"
                            onSelect={() => setDeleting(user)}
                          >
                            <Trash2 className="size-4" />
                            Delete
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        )}
      </Card>

      <CreateUserDialog
        open={creating}
        onOpenChange={setCreating}
        onCreated={refetch}
      />

      <DeleteUserDialog
        user={deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        onDeleted={refetch}
      />
    </>
  )
}
