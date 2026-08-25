import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

/**
 * Radix refuses an empty string as a SelectItem value - it uses
 * "" internally to mean "nothing selected" - so "no filter"
 * needs a sentinel. Keeping that detail in here means every
 * caller can just use `null` for "unset" and never think about
 * it again.
 */
const UNSET = '__all__'

export interface FilterOption {
  value: string
  label: string
}

export function FilterSelect({
  value,
  onChange,
  options,
  allLabel,
  placeholder,
  className = 'w-[190px]',
  ariaLabel,
}: {
  value: string | null
  onChange: (value: string | null) => void
  options: FilterOption[]
  /** Omit to make the filter required (no "all" entry). */
  allLabel?: string
  placeholder?: string
  className?: string
  ariaLabel: string
}) {
  // Only substitute the sentinel when there is an item to match
  // it. A required select (no "all" entry) must be left genuinely
  // unset instead: given a value matching no item, Radix renders
  // neither that value nor the placeholder, and the field comes
  // out blank with no hint that anything needs choosing.
  const selectValue = value ?? (allLabel ? UNSET : undefined)

  return (
    <Select
      value={selectValue}
      onValueChange={(next) => onChange(next === UNSET ? null : next)}
    >
      <SelectTrigger className={className} size="sm" aria-label={ariaLabel}>
        <SelectValue placeholder={placeholder ?? allLabel ?? 'Select'} />
      </SelectTrigger>

      <SelectContent>
        {allLabel && <SelectItem value={UNSET}>{allLabel}</SelectItem>}
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
