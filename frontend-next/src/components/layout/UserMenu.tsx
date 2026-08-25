import { LogOut, MoreVertical } from 'lucide-react'

import { useAuth } from '@/auth/auth-context'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'

export function UserMenu({ collapsed }: { collapsed: boolean }) {
  const { email, displayName, signOut } = useAuth()
  const initial = (displayName || email || '?').charAt(0).toUpperCase()

  return (
    <div className="border-sidebar-border border-t p-3">
      <DropdownMenu>
        <DropdownMenuTrigger
          className={cn(
            'hover:bg-sidebar-accent flex w-full items-center gap-2.5 rounded-xl px-2 py-2 text-left transition-colors',
            collapsed && 'justify-center px-0',
          )}
          title={email ?? undefined}
        >
          <span className="bg-primary text-primary-foreground flex size-8 shrink-0 items-center justify-center rounded-full text-[12.5px] font-semibold">
            {initial}
          </span>

          {!collapsed && (
            <>
              <span className="min-w-0 flex-1 leading-tight">
                <span className="text-sidebar-foreground block truncate text-[13px] font-medium">
                  {displayName}
                </span>
                <span className="text-chrome-muted block truncate text-[11.5px]">
                  {email}
                </span>
              </span>
              <MoreVertical className="text-chrome-muted size-4 shrink-0" />
            </>
          )}
        </DropdownMenuTrigger>

        <DropdownMenuContent align="start" side="top" className="w-56">
          <DropdownMenuLabel className="text-muted-foreground truncate text-xs font-normal">
            {email}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => signOut()}>
            <LogOut className="size-4" />
            Log out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}
