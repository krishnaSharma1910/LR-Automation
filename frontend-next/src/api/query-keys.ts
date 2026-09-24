/**
 * =========================================================
 * Query keys
 *
 * Every cached request is identified by a key derived from
 * its path, so call sites keep passing plain path strings and
 * never have to know a cache exists.
 *
 * The keys are structured (an array of path segments, plus an
 * object of query params) rather than the raw path string,
 * and that shape is the whole point: TanStack Query matches
 * invalidations by key *prefix*, so ['participants'] reaches
 * every participants query - page 2, a filtered search, and
 * /participants/5/audit-log alike - without any of them
 * needing to be listed. A flat [path] key would force every
 * mutation to hand-write a string predicate instead, which
 * silently over-matches (/participants also prefixes
 * /participants-export) and has to be kept in step by hand.
 * =========================================================
 */

/**
 * `/participants/5/audit-log?page=2` becomes
 * `['participants', '5', 'audit-log', { page: '2' }]`.
 *
 * Segment values stay strings - `'5'` is never coerced to `5`,
 * because a key built from a path and a key built from a number
 * would then hash differently and quietly miss each other.
 * Params become an object rather than staying in the string so
 * that param order stops mattering: TanStack Query hashes object
 * keys sorted, so `?a=1&b=2` and `?b=2&a=1` are one cache entry.
 */
export function keyFromPath(path: string): readonly unknown[] {
  const [pathname, search] = path.split('?')
  const segments = pathname.split('/').filter(Boolean)

  // A hook that was passed `null` still has to name a key, since
  // hooks can't be called conditionally. This one is deliberately
  // inert: it belongs to no resource, so no invalidation can match
  // it, and nothing ever fetches into it.
  if (!segments.length) return ['idle']

  if (!search) return segments

  return [...segments, Object.fromEntries(new URLSearchParams(search))]
}

/**
 * How long a response stays "fresh" - served from cache with no
 * refetch at all. Past it the cached value is still shown
 * instantly, with a background refresh behind it, so this is a
 * staleness budget rather than an expiry.
 *
 * Longest prefix wins, so a more specific entry can override a
 * broader one.
 */
const STALE_TIME_BY_PREFIX: ReadonlyArray<readonly [string, number]> = [
  // Reference data that changes when someone edits it and
  // essentially never otherwise. This is what stops the company
  // list being re-downloaded on every hop between Participants,
  // Attendance and Companies.
  ['/companies', 10 * 60_000],
  ['/technologies', 10 * 60_000],
  ['/reporting-cycles', 10 * 60_000],
  ['/users', 10 * 60_000],

  // One big aggregate over the whole dataset; only moves after a
  // batch run or a reconciliation decision, both of which
  // invalidate it explicitly.
  ['/analytics', 5 * 60_000],

  // Actively worked on - a stale queue here would have someone
  // reviewing a row a colleague already resolved.
  ['/reconciliation', 0],
  ['/deep-mentoring', 0],
]

export const DEFAULT_STALE_TIME = 30_000

export function staleTimeFor(path: string): number {
  const match = STALE_TIME_BY_PREFIX.filter(([prefix]) => path.startsWith(prefix)).sort(
    (a, b) => b[0].length - a[0].length,
  )[0]

  // An audit log is a record of edits, so showing a cached one
  // after making an edit is exactly the wrong moment to be stale.
  if (path.includes('/audit-log')) return 0

  return match ? match[1] : DEFAULT_STALE_TIME
}
