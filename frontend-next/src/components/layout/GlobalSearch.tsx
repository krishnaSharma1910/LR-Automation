import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search } from 'lucide-react'

import { isViewVisible, VIEWS } from '@/app/routes'
import { useAuth } from '@/auth/auth-context'
import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'

/**
 * "Jump to page" search.
 *
 * Rendered as a fixed-width trigger centred in the topbar. The
 * width is fixed deliberately: it used to size to its content,
 * which made the whole bar shift every time the page title
 * changed length.
 */
export function GlobalSearch() {
  const navigate = useNavigate()
  const { roles } = useAuth()
  const [open, setOpen] = useState(false)
  const [term, setTerm] = useState('')

  // "/" focuses search, matching the old build. Guarded so it does
  // not steal the key while someone is typing into a form field.
  useEffect(() => {
    function handleKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null
      const typing =
        target?.tagName === 'INPUT' ||
        target?.tagName === 'TEXTAREA' ||
        target?.isContentEditable

      if (event.key === '/' && !typing) {
        event.preventDefault()
        setOpen(true)
      }

      if (event.key === 'k' && (event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        setOpen(true)
      }
    }

    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [])

  function go(path: string) {
    setOpen(false)
    setTerm('')
    navigate(path)
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="border-border bg-surface text-muted-foreground hover:border-primary/40 flex h-9 w-full max-w-md items-center gap-2 rounded-xl border px-3 text-[13px] transition-colors"
      >
        <Search className="size-4 shrink-0" />
        <span className="flex-1 text-left">Search pages…</span>
        <kbd className="bg-muted text-text-faint rounded px-1.5 py-0.5 text-[10.5px] font-medium">
          /
        </kbd>
      </button>

      <CommandDialog
        open={open}
        onOpenChange={setOpen}
        title="Search pages"
        description="Jump to any page in the app"
      >
        {/* CommandDialog only supplies the Dialog shell - it does
            not wrap its children in a Command root, and every
            primitive below needs cmdk's store from that context.
            Without this the dialog throws on open and never
            appears at all. */}
        <Command>
          <CommandInput
            placeholder="Search pages…"
            value={term}
            onValueChange={setTerm}
          />
          <CommandList>
            <CommandEmpty>No page matches that.</CommandEmpty>
            <CommandGroup heading="Pages">
              {VIEWS.filter((view) => isViewVisible(view, roles)).map((view) => (
                <CommandItem
                  key={view.id}
                  value={view.title}
                  // cmdk scores against these too, so typing
                  // "approve" or "excel" finds the right page
                  // rather than only its exact name.
                  keywords={view.keywords.split(' ')}
                  onSelect={() => go(view.path)}
                >
                  <view.icon className="size-4" strokeWidth={1.7} />
                  {view.title}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </CommandDialog>
    </>
  )
}
