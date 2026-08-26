import type { LucideIcon } from 'lucide-react'

import { Card } from '@/components/ui/card'

/**
 * A single headline number.
 *
 * The hint line carries the exclusions. "691 active participants"
 * and "691 active participants, excluding SPOCs" are different
 * claims, and only one of them is true - so the qualifier is part
 * of the card, not a footnote somewhere else.
 */
export function StatCard({
  icon: Icon,
  value,
  label,
  hint,
}: {
  icon: LucideIcon
  value: string | number
  label: string
  hint?: string
}) {
  return (
    <Card className="gap-0 p-5">
      <div className="bg-primary/12 text-primary mb-3 flex size-9 items-center justify-center rounded-xl">
        <Icon className="size-[18px]" strokeWidth={1.8} />
      </div>

      <p className="text-[26px] leading-none font-semibold tracking-tight tabular-nums">
        {typeof value === 'number' ? value.toLocaleString() : value}
      </p>

      <p className="text-muted-foreground mt-1.5 text-[12.5px] font-medium">
        {label}
      </p>

      {hint && <p className="text-text-faint mt-0.5 text-[11.5px]">{hint}</p>}
    </Card>
  )
}
