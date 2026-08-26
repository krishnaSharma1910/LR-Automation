import type { ReactNode } from 'react'

/**
 * Shared tooltip shell.
 *
 * Values go in as React children, never as HTML - a company name
 * containing markup is data, not markup, and JSX escapes it
 * automatically. The old build hand-assembled tooltip HTML and
 * had to escape twice, in the right order, to stay safe.
 */
export function TooltipShell({
  title,
  rows,
}: {
  title: string
  rows: (ReactNode | null | false)[]
}) {
  const visible = rows.filter(Boolean)

  return (
    <div className="border-border bg-popover text-popover-foreground min-w-[9rem] rounded-xl border px-3 py-2 shadow-lg">
      <p className="text-[12.5px] font-semibold">{title}</p>
      {visible.length > 0 && (
        <div className="text-muted-foreground mt-1 space-y-0.5 text-[12px]">
          {visible.map((row, index) => (
            <div key={index}>{row}</div>
          ))}
        </div>
      )}
    </div>
  )
}
