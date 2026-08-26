import { useMemo, useState } from 'react'
import { Clock, MonitorPlay, TrendingUp, Users } from 'lucide-react'

import type { AnalyticsOverview, TechnologyMinutes } from '@/api/types'
import { ChartCard } from '@/components/charts/ChartCard'
import {
  CompanyEngagementChart,
  CycleTrendChart,
  ParticipantsByCompanyChart,
  ParticipationSpreadChart,
  TechnologyMinutesChart,
  TopParticipantsList,
} from '@/components/charts/Charts'
import { ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { StatCard } from '@/components/StatCard'
import { Card } from '@/components/ui/card'
import { useApi } from '@/hooks/useApi'
import { formatMinutes } from '@/lib/format'

/** Trend windows. Values are counts of the most recent cycles. */
const RANGE_OPTIONS = [
  { value: '3', label: 'Last 3 months' },
  { value: '6', label: 'Last 6 months' },
  { value: '12', label: 'Last 12 months' },
]

/**
 * Merges one cycle's technology figures onto the canonical
 * all-cycles ordering.
 *
 * The order is pinned deliberately: re-sorting on every filter
 * change makes a column jump out from under the cursor, and a
 * technology nobody attended in the selected cycle must render
 * at zero rather than vanish - "nobody did this in August" is a
 * finding, and a disappearing column looks like a bug.
 */
function technologyRowsForCycle(
  canonical: TechnologyMinutes[],
  slice: TechnologyMinutes[] | undefined,
): TechnologyMinutes[] {
  if (!slice) return canonical

  const byName = new Map(slice.map((row) => [row.technology_name, row]))

  return canonical.map(
    (row) =>
      byName.get(row.technology_name) ?? {
        technology_name: row.technology_name,
        total_minutes: 0,
        average_minutes: 0,
        attendee_count: 0,
      },
  )
}

export default function AnalyticsPage() {
  const { data, error, loading, refetch } =
    useApi<AnalyticsOverview>('/analytics/overview')

  const [techCycle, setTechCycle] = useState<string | null>(null)
  const [companyCycle, setCompanyCycle] = useState<string | null>(null)
  const [range, setRange] = useState<string | null>(null)

  const cycleOptions = useMemo(
    () => (data?.cycles ?? []).map((c) => ({ value: String(c.id), label: c.label })),
    [data],
  )

  const technologyRows = useMemo(() => {
    if (!data) return []
    if (!techCycle) return data.minutes_by_technology
    return technologyRowsForCycle(
      data.minutes_by_technology,
      data.minutes_by_technology_by_cycle[techCycle],
    )
  }, [data, techCycle])

  const companyRows = useMemo(() => {
    if (!data) return []
    if (!companyCycle) return data.engagement_by_company
    return data.engagement_by_company_by_cycle[companyCycle] ?? []
  }, [data, companyCycle])

  const trendRows = useMemo(() => {
    if (!data) return []
    const all = data.engagement_by_cycle
    if (!range) return all
    // Cycles arrive oldest-first, so the window is the tail.
    return all.slice(-Number(range))
  }, [data, range])

  if (loading) {
    return (
      <Card className="p-0">
        <LoadingRows rows={8} />
      </Card>
    )
  }

  if (error || !data) {
    return <ErrorState message={error ?? 'No analytics available'} onRetry={refetch} />
  }

  const smallSampleShown = companyRows.some((row) => row.is_small_sample)

  return (
    <>
      <PageHeader description="How the programme is going: who is taking part, where the time goes, and which companies are most invested." />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          icon={Users}
          value={data.total_active_participants}
          label="Active participants"
          hint="Excludes SPOCs and inactive people"
        />
        <StatCard
          icon={Clock}
          value={formatMinutes(data.session_total_minutes)}
          label="Total session time"
          hint={`${data.average_session_minutes} min average per participant`}
        />
        <StatCard
          icon={TrendingUp}
          value={`${data.attendance_rate}%`}
          label="Attendance rate"
          hint="Present ÷ (present + absent)"
        />
        <StatCard
          icon={MonitorPlay}
          value={formatMinutes(data.portal_total_minutes)}
          label="LMS portal time"
          hint={`${data.portal_attendee_count.toLocaleString()} people — self-paced, not a session`}
        />
      </div>

      <div className="grid gap-3">
        <ChartCard
          title="Time spent by technology"
          description="Taught sessions only."
          filter={{
            ariaLabel: 'Filter technologies by cycle',
            value: techCycle,
            onChange: setTechCycle,
            options: cycleOptions,
            allLabel: 'All cycles',
          }}
          footer={
            <>
              LMS is excluded here — it is self-paced portal time, not a taught
              technology, and it is uncapped where sessions are capped. It is
              reported separately above. Columns keep their order across cycles;
              a technology with no attendance in the selected cycle shows zero.
            </>
          }
        >
          <TechnologyMinutesChart data={technologyRows} />
        </ChartCard>

        <div className="grid gap-3 lg:grid-cols-2">
          <ChartCard
            title="Participants by company"
            description="Where the roster comes from."
            footer="Smaller companies are grouped into “Other”."
          >
            <ParticipantsByCompanyChart data={data.participants_by_company} />
          </ChartCard>

          <ChartCard
            title="Participation spread"
            description="How many sessions people actually attended."
            footer="Each point is a band of session counts, across the whole programme."
          >
            <ParticipationSpreadChart data={data.participation_bands} />
          </ChartCard>
        </div>

        <ChartCard
          title="Most engaged companies"
          description="By attendance rate."
          filter={{
            ariaLabel: 'Filter companies by cycle',
            value: companyCycle,
            onChange: setCompanyCycle,
            options: cycleOptions,
            allLabel: 'All cycles',
          }}
          footer={
            smallSampleShown
              ? 'Faded bars are small samples — they rank last regardless of rate, so a single perfect attendee cannot outrank a large, genuinely engaged company.'
              : 'Rate is present ÷ (present + absent); rows the pipeline could not attribute are excluded.'
          }
        >
          {companyRows.length ? (
            <CompanyEngagementChart data={companyRows} />
          ) : (
            <p className="text-muted-foreground px-5 py-10 text-center text-[13px]">
              No engagement data for this cycle
            </p>
          )}
        </ChartCard>

        <div className="grid gap-3 lg:grid-cols-2">
          <ChartCard
            title="Engagement across cycles"
            description="Total session time per reporting cycle."
            filter={{
              ariaLabel: 'Filter trend by range',
              value: range,
              onChange: setRange,
              options: RANGE_OPTIONS,
              allLabel: 'All time',
              className: 'w-[150px]',
            }}
            footer="Session time only — LMS portal time is not included."
          >
            <CycleTrendChart data={trendRows} />
          </ChartCard>

          <ChartCard
            title="Top participants"
            description="Most session time across the programme."
            footer="SPOCs are excluded from this ranking."
          >
            <TopParticipantsList data={data.top_participants} />
          </ChartCard>
        </div>
      </div>
    </>
  )
}
