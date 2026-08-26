import {
  BarChart3,
  Building2,
  CalendarCheck,
  CircleCheckBig,
  FileText,
  FlaskConical,
  LayoutDashboard,
  Upload,
  Users,
  type LucideIcon,
} from 'lucide-react'

export type ViewId =
  | 'dashboard'
  | 'analytics'
  | 'participants'
  | 'companies'
  | 'attendance'
  | 'reconciliation'
  | 'upload'
  | 'reports'
  | 'roster-snapshots-beta'

export interface ViewDefinition {
  id: ViewId
  path: string
  title: string
  icon: LucideIcon
  /** Which sidebar group the item sits under. */
  group: 'Overview' | 'Workspace' | 'Beta'
  /**
   * Extra search terms beyond the title, so typing what you are
   * actually thinking about ("approve", "excel", "roster") finds
   * the right page rather than only its exact name.
   */
  keywords: string
}

/**
 * Single source of truth for navigation. The sidebar, the router,
 * the topbar title and the global search all read this, so adding
 * a page means adding one entry rather than editing four lists
 * that then drift - which is how the old build ended up with an
 * Attendance page that had no title.
 */
export const VIEWS: ViewDefinition[] = [
  {
    id: 'dashboard',
    path: '/dashboard',
    title: 'Dashboard',
    icon: LayoutDashboard,
    group: 'Overview',
    keywords: 'home overview stats',
  },
  {
    id: 'analytics',
    path: '/analytics',
    title: 'Analytics',
    icon: BarChart3,
    group: 'Overview',
    keywords: 'charts graphs insights breakdown trends top participants',
  },
  {
    id: 'participants',
    path: '/participants',
    title: 'Participants',
    icon: Users,
    group: 'Workspace',
    keywords: 'people roster students trainees',
  },
  {
    id: 'companies',
    path: '/companies',
    title: 'Companies',
    icon: Building2,
    group: 'Workspace',
    keywords: 'organizations orgs employer',
  },
  {
    id: 'attendance',
    path: '/attendance',
    title: 'Attendance',
    icon: CalendarCheck,
    group: 'Workspace',
    keywords: 'records minutes sessions technology cycle',
  },
  {
    id: 'reconciliation',
    path: '/reconciliation',
    title: 'Reconciliation',
    icon: CircleCheckBig,
    group: 'Workspace',
    keywords: 'review approve reject pending unmatched needs review',
  },
  {
    id: 'upload',
    path: '/upload',
    title: 'Upload',
    icon: Upload,
    group: 'Workspace',
    keywords: 'import batch files zoom lms csv excel',
  },
  {
    id: 'reports',
    path: '/reports',
    title: 'Reports',
    icon: FileText,
    group: 'Workspace',
    keywords: 'download excel export workbook',
  },
  {
    id: 'roster-snapshots-beta',
    path: '/roster-snapshots-beta',
    title: 'Roster Snapshots',
    icon: FlaskConical,
    group: 'Beta',
    keywords: 'sandbox test experimental snapshot regenerate dropout',
  },
]

export const NAV_GROUPS = ['Overview', 'Workspace', 'Beta'] as const

export function viewsInGroup(group: ViewDefinition['group']): ViewDefinition[] {
  return VIEWS.filter((view) => view.group === group)
}

export function findViewByPath(pathname: string): ViewDefinition | undefined {
  return VIEWS.find((view) => pathname.startsWith(view.path))
}
