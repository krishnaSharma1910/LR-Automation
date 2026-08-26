import type { ReactNode } from 'react'

/** The shape Recharts actually hands a tooltip renderer. */
interface RechartsTooltipProps {
  active?: boolean
  payload?: readonly { payload?: unknown }[]
}

/**
 * Adapts a typed row renderer to what Recharts' `content` prop
 * expects.
 *
 * Recharts types tooltip content loosely - its payload is
 * `unknown` as far as our data model is concerned - so the cast
 * happens once, here, instead of in every chart. Taking
 * `unknown` as the parameter is what makes the result assignable
 * to Recharts' own narrower signature.
 */
export function tooltipFor<T>(
  render: (row: T) => ReactNode,
): (props: unknown) => ReactNode {
  return (props: unknown) => {
    const { active, payload } = props as RechartsTooltipProps
    if (!active || !payload?.length) return null

    const row = payload[0]?.payload as T | undefined
    return row ? render(row) : null
  }
}

/**
 * Same idea for axis and label formatters: Recharts passes these
 * a loosely typed value, and each chart knows what it really is.
 */
export function numberFormatter(
  format: (value: number) => string,
): (value: unknown) => string {
  return (value: unknown) => (typeof value === 'number' ? format(value) : '')
}
