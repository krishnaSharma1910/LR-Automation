import type { ReactNode } from 'react'

/**
 * The lead-in above a page's content. The topbar already shows
 * the page name, so this carries the one-line explanation of what
 * the page is for plus any page-level actions.
 */
export function PageHeader({
  description,
  children,
}: {
  description: string
  children?: ReactNode
}) {
  return (
    <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
      <p className="text-muted-foreground text-[13.5px]">{description}</p>
      {children && <div className="flex items-center gap-2">{children}</div>}
    </div>
  )
}
