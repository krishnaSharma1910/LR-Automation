/**
 * =========================================================
 * Cache invalidation
 *
 * What each kind of write invalidates, in one place.
 *
 * Before there was a cache, every mutation just re-fetched its
 * own list and that was enough - nothing else was holding a
 * copy. That is no longer true: a participant's company shows
 * up in a count on Companies and a total on the Dashboard, and
 * those pages now keep what they last read. So the question a
 * mutation has to answer is not "what list am I looking at"
 * but "what else in the app is now wrong", and that answer
 * belongs somewhere it can be read as a whole rather than
 * rebuilt from memory at thirteen call sites.
 *
 * Invalidating more than strictly necessary is cheap here -
 * it marks entries stale so they refresh on next use, it does
 * not blank the screen or fire requests for pages nobody is
 * looking at. Invalidating too little is the expensive
 * mistake: it shows someone a number that is quietly wrong.
 * These are deliberately generous for that reason.
 * =========================================================
 */

import { queryClient } from './query-client'

function invalidate(...resources: string[]): void {
  for (const resource of resources) {
    void queryClient.invalidateQueries({ queryKey: [resource] })
  }
}

/**
 * Creating, editing, activating or deactivating a participant.
 * Reaches further than it first appears: company cards show
 * active/SPOC counts, the dashboard shows a total, and analytics
 * aggregates over the roster.
 */
export function participantsChanged(): void {
  invalidate('participants', 'companies', 'attendance', 'analytics')
}

/** Creating, deleting, deactivating or reactivating a login. */
export function usersChanged(): void {
  invalidate('users')
}

/**
 * Approving, rejecting or resetting a pending reconciliation row.
 * Approving writes real attendance against a participant, so it
 * moves far more than the queue it came from - and the dashboard's
 * "needs review" card counts the queue itself.
 */
export function reconciliationChanged(): void {
  invalidate('reconciliation', 'attendance', 'participants', 'analytics')
}

/**
 * Resetting or replacing a cycle's roster snapshot, or
 * regenerating its workbook. A snapshot decides who a cycle
 * covers, which is an input to the analytics aggregate.
 */
export function reportingCyclesChanged(): void {
  invalidate('reporting-cycles', 'analytics')
}

/**
 * A batch upload finished. This one clears everything, honestly
 * rather than lazily: a batch can create participants, write
 * attendance, open reconciliation rows and move every count in
 * the app at once. Enumerating that would be a longer list than
 * the app has resources, and any omission shows up as a stale
 * number after the single most significant action here.
 */
export function batchUploadCompleted(): void {
  void queryClient.invalidateQueries()
}

/**
 * Uploading a Deep Mentoring attendance file, or resolving a
 * review row (either kind). Reaches every /deep-mentoring query -
 * an upload can open new review rows and a resolution can close
 * one - rather than trying to name the exact session/group
 * affected each time.
 */
export function deepMentoringChanged(): void {
  invalidate('deep-mentoring')
}

/** Editing a session's report link, format or trainers, adding a
 * trainer, or fetching a session's attendance from Graph. */
export function sessionsChanged(): void {
  invalidate('sessions', 'trainers')
}
