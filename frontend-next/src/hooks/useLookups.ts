import { useMemo } from 'react'

import type { Company } from '@/api/types'
import type { FilterOption } from '@/components/FilterSelect'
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
