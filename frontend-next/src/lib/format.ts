/**
 * Display formatting. Nothing here changes a value's meaning -
 * capping, exclusion and aggregation all happen on the backend
 * and must never be re-implemented in the frontend.
 */

const DATE_TIME = new Intl.DateTimeFormat(undefined, {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
})

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'

  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return '—'

  return DATE_TIME.format(parsed)
}

/** "Cohort 6 Phase 2 — August 2026" */
export function cycleLabel(cycle: {
  cohort: string
  phase: string
  month: string
  year: string
}): string {
  return `Cohort ${cycle.cohort} Phase ${cycle.phase} — ${cycle.month} ${cycle.year}`
}

/** 137 -> "2h 17m". Minutes are the unit the pipeline works in. */
export function formatMinutes(minutes: number): string {
  if (minutes < 60) return `${minutes}m`

  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60

  return rest ? `${hours}h ${rest}m` : `${hours}h`
}

export function pluralise(count: number, singular: string, plural?: string): string {
  return count === 1 ? singular : (plural ?? `${singular}s`)
}
