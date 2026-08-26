export interface SettledFailure {
  label: string
  message: string
}

export interface SettledSummary {
  succeeded: number
  failed: SettledFailure[]
}

/**
 * Runs `run` for every item and reports which succeeded and
 * which didn't, instead of stopping at the first failure.
 *
 * Used for bulk actions built on single-item endpoints (the API
 * has no bulk activate/deactivate route): each request is
 * independent, so one bad row - a stale ID, a race with someone
 * else's edit - should not lose the other nine. `Promise.all`
 * would abort the whole batch on the first rejection; this
 * always resolves and hands back both lists.
 */
export async function settleAll<T>(
  items: T[],
  label: (item: T) => string,
  run: (item: T) => Promise<unknown>,
): Promise<SettledSummary> {
  const results = await Promise.allSettled(items.map(run))

  const failed: SettledFailure[] = []
  let succeeded = 0

  results.forEach((result, index) => {
    if (result.status === 'fulfilled') {
      succeeded += 1
    } else {
      const reason = result.reason
      failed.push({
        label: label(items[index]),
        message: reason instanceof Error ? reason.message : 'Failed',
      })
    }
  })

  return { succeeded, failed }
}
