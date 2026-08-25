import { useMemo } from 'react'

import type { Company, ReportingCycle, Technology } from '@/api/types'
import type { FilterOption } from '@/components/FilterSelect'
import { cycleLabel } from '@/lib/format'
import { useApi } from './useApi'
import { useAllPages } from './useAllPages'

/**
 * The reference lists filter dropdowns are built from.
 *
 * These go through useAllPages rather than one oversized request:
 * page_size is capped at 100 and asking for more is a 422, which
 * surfaces as an empty dropdown rather than an error. A filter
 * missing an option is worse than no filter, because there is
 * nothing on screen to say anything is missing.
 */

export function useCompanyOptions(): {
  options: FilterOption[]
  companies: Company[]
  error: string | null
} {
  const { items, error } = useAllPages<Company>('/companies')

  return useMemo(() => {
    const companies = [...items].sort((a, b) => a.name.localeCompare(b.name))

    return {
      companies,
      error,
      options: companies.map((company) => ({
        value: String(company.id),
        label: company.name,
      })),
    }
  }, [items, error])
}

export function useTechnologyOptions(): FilterOption[] {
  // /technologies returns a plain array, not a page - it is the
  // one reference list that is not paginated at all.
  const { data } = useApi<Technology[]>('/technologies')

  return useMemo(
    () =>
      [...(data ?? [])]
        .sort((a, b) => a.name.localeCompare(b.name))
        .map((technology) => ({
          value: String(technology.id),
          label: technology.name,
        })),
    [data],
  )
}

export function useCycleOptions(): FilterOption[] {
  const { items } = useAllPages<ReportingCycle>('/reporting-cycles')

  return useMemo(
    () =>
      items.map((cycle) => ({
        value: String(cycle.id),
        label: cycleLabel(cycle),
      })),
    [items],
  )
}

/** The pipeline's four attendance statuses, in reporting order. */
export const STATUS_OPTIONS: FilterOption[] = [
  { value: 'Present', label: 'Present' },
  { value: 'Absent', label: 'Absent' },
  { value: 'Ignored', label: 'Ignored' },
  { value: 'Review', label: 'Review' },
]
