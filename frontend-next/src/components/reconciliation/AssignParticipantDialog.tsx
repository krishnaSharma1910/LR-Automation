import { useState } from 'react'
import { Search } from 'lucide-react'

import { query } from '@/api/client'
import type { Page, Participant } from '@/api/types'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { useApi } from '@/hooks/useApi'
import { useDebounced } from '@/hooks/useDebounced'

const MIN_SEARCH = 2

/**
 * Picks the participant an unmatched attendee should be linked
 * to, for the case where the pipeline suggested nobody or
 * suggested the wrong person.
 *
 * Searches the whole roster rather than only the suggestions:
 * the reason a row is here is usually that automatic matching
 * failed, so restricting the choice to what it proposed would
 * rule out the answer.
 */
export function AssignParticipantDialog({
  zoomEmail,
  guest = false,
  onClose,
  onPick,
}: {
  /** Null when closed. The attendee's email, or a guest's name. */
  zoomEmail: string | null
  /** A Teams guest with no email: credited for one session only. */
  guest?: boolean
  onClose: () => void
  onPick: (participant: Participant) => void
}) {
  const [term, setTerm] = useState('')
  const debounced = useDebounced(term, 300)

  const ready = debounced.trim().length >= MIN_SEARCH

  const { data, loading } = useApi<Page<Participant>>(
    zoomEmail && ready
      ? `/participants${query({ search: debounced.trim(), page: 1, page_size: 10 })}`
      : null,
  )

  return (
    <Dialog
      open={zoomEmail !== null}
      onOpenChange={(open) => {
        if (!open) {
          setTerm('')
          onClose()
        }
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Assign to a participant</DialogTitle>
          <DialogDescription className="break-all">
            {guest ? (
              <>
                Credits <span className="font-medium">{zoomEmail}</span>'s minutes
                for this one session to whoever you choose. They joined with no
                email, so nothing is saved for later sessions.
              </>
            ) : (
              <>
                Links <span className="font-medium">{zoomEmail}</span> to whoever
                you choose, and backfills their attendance.
              </>
            )}
          </DialogDescription>
        </DialogHeader>

        <div className="relative">
          <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
          <Input
            autoFocus
            value={term}
            onChange={(event) => setTerm(event.target.value)}
            placeholder="Search name or email…"
            className="pl-8"
            aria-label="Search participants"
          />
        </div>

        <div className="max-h-[45svh] min-h-[9rem] overflow-y-auto">
          {!ready ? (
            <p className="text-muted-foreground py-8 text-center text-[13px]">
              Type at least {MIN_SEARCH} characters
            </p>
          ) : loading ? (
            <p className="text-muted-foreground py-8 text-center text-[13px]">
              Searching…
            </p>
          ) : !data?.items.length ? (
            <p className="text-muted-foreground py-8 text-center text-[13px]">
              No participants match
            </p>
          ) : (
            <ul className="divide-border divide-y">
              {data.items.map((participant) => (
                <li key={participant.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setTerm('')
                      onPick(participant)
                    }}
                    className="hover:bg-muted/60 w-full rounded-lg px-3 py-2.5 text-left transition-colors"
                  >
                    <span className="block text-[13px] font-medium">
                      {participant.name}
                    </span>
                    <span className="text-muted-foreground block text-[12px]">
                      {participant.email} · {participant.company_name}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
