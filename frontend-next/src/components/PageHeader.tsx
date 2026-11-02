import type { ReactNode } from 'react'
import { useLocation } from 'react-router-dom'

import { findViewByPath } from '@/app/routes'

/**
 * The lead-in above a page's content: the page's name as a real
 * heading, the one-line explanation of what the page is for, and
 * any page-level actions.
 *
 * The title comes from the route table rather than a prop, so it
 * can never disagree with the sidebar entry that led here.
 */
export function PageHeader({
  description,
  children,
}: {
  description: string
  children?: ReactNode
}) {
  const { pathname } = useLocation()
  const title = findViewByPath(pathname)?.title

  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="max-w-3xl min-w-0 space-y-1.5">
        {title && (
          <h1 className="text-[26px] leading-tight font-bold tracking-tight">{title}</h1>
        )}
        <p className="text-muted-foreground text-[14px] leading-relaxed">{description}</p>
      </div>
      {children && <div className="flex items-center gap-2">{children}</div>}
    </div>
  )
}
