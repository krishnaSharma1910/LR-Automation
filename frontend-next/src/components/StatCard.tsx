import { useEffect, useState } from 'react'
import type { LucideIcon } from 'lucide-react'

import { Card } from '@/components/ui/card'

/**
 * Counts a number up from zero on first appearance. Anything that
 * is not a plain number (a duration like "6655h 9m", a dash while
 * loading) is shown as-is - animating a formatted string would
 * mean re-implementing its formatting here.
 */
function useCountUp(target: number, duration = 900): number {
  const [still] = useState(
    () => window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  )
  const [value, setValue] = useState(0)

  useEffect(() => {
    if (still) return

    let frame = 0
    const start = performance.now()

    const tick = (now: number) => {
      const progress = Math.min((now - start) / duration, 1)
      const eased = 1 - Math.pow(1 - progress, 3)
      setValue(Math.round(target * eased))
      if (progress < 1) frame = requestAnimationFrame(tick)
    }

    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [target, duration, still])

  return still ? target : value
}

function AnimatedNumber({ value }: { value: number }) {
  return <>{useCountUp(value).toLocaleString()}</>
}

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
    <Card className="group/stat hover:shadow-lift relative gap-0 overflow-hidden p-5 [transition:transform_260ms_var(--ease-out-token),box-shadow_260ms] hover:-translate-y-0.5">
      {/* Palette-tinted glow in the corner; it brightens on hover. */}
      <div
        aria-hidden
        className="bg-accent-gradient pointer-events-none absolute -top-14 -right-14 size-40 rounded-full opacity-[0.08] blur-2xl transition-opacity duration-500 group-hover/stat:opacity-[0.18]"
      />

      <div className="relative flex items-start justify-between gap-3">
        <p className="text-muted-foreground pt-1 text-[13px] font-medium">{label}</p>
        <div className="bg-accent-gradient text-primary-foreground shadow-accent flex size-10 shrink-0 items-center justify-center rounded-xl">
          <Icon className="size-[19px]" strokeWidth={1.9} />
        </div>
      </div>

      <p className="font-heading relative mt-1 text-[34px] leading-none font-bold tracking-tight tabular-nums">
        {typeof value === 'number' ? <AnimatedNumber value={value} /> : value}
      </p>

      {hint && <p className="text-text-faint relative mt-2.5 text-[12px]">{hint}</p>}
    </Card>
  )
}
