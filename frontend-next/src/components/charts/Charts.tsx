import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Pie,
  PieChart,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import type {
  CompanyEngagement,
  CompanyShare,
  CycleEngagement,
  TechnologyMinutes,
  TopParticipant,
} from '@/api/types'
import { formatMinutes } from '@/lib/format'
import { TooltipShell } from './ChartTooltip'
import { numberFormatter, tooltipFor } from './chart-utils'

/**
 * One palette, used in a fixed order, so a series keeps its
 * colour across every chart on the page. --chart-1 follows the
 * active accent; the rest are fixed so a multi-series chart stays
 * legible whatever the brand colour is.
 */
const PALETTE = [
  'var(--chart-1)',
  'var(--chart-2)',
  'var(--chart-3)',
  'var(--chart-4)',
  'var(--chart-5)',
  'var(--chart-6)',
  'var(--chart-7)',
]

const AXIS = {
  stroke: 'var(--text-faint)',
  fontSize: 11,
  tickLine: false,
  axisLine: false,
} as const

const asHours = numberFormatter((value) => `${Math.round(value / 60)}h`)
const asPercent = numberFormatter((value) => `${value}%`)

// =====================================================================
// Participants by company
// =====================================================================

export function ParticipantsByCompanyChart({ data }: { data: CompanyShare[] }) {
  const total = data.reduce((sum, row) => sum + row.count, 0)

  return (
    <div className="flex flex-wrap items-center gap-6 px-3 py-2">
      <ResponsiveContainer width={240} height={240}>
        <PieChart>
          <Pie
            data={data}
            dataKey="count"
            nameKey="label"
            innerRadius={62}
            outerRadius={104}
            paddingAngle={2}
            stroke="var(--surface)"
            strokeWidth={2}
            animationDuration={600}
          >
            {data.map((_, index) => (
              <Cell key={index} fill={PALETTE[index % PALETTE.length]} />
            ))}
          </Pie>
          <Tooltip
            content={tooltipFor<CompanyShare>((row) => (
              <TooltipShell
                title={row.label}
                rows={[
                  `${row.count.toLocaleString()} participants`,
                  total ? `${Math.round((row.count / total) * 100)}% of total` : null,
                ]}
              />
            ))}
          />
        </PieChart>
      </ResponsiveContainer>

      <ul className="min-w-[12rem] flex-1 space-y-1.5">
        {data.map((row, index) => (
          <li key={row.label} className="flex items-center gap-2.5 text-[12.5px]">
            <span
              className="size-2.5 shrink-0 rounded-full"
              style={{ background: PALETTE[index % PALETTE.length] }}
            />
            <span className="min-w-0 flex-1 truncate">{row.label}</span>
            <span className="text-muted-foreground pl-3 tabular-nums">
              {row.count.toLocaleString()}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

// =====================================================================
// Time spent by technology
// =====================================================================

/**
 * Columns, not a pie: these are magnitudes to compare, and a
 * reader compares heights far better than angles.
 *
 * Column order is pinned by the caller and never re-sorts when
 * the cycle filter changes, so a technology keeps its position
 * instead of jumping under the cursor. Technologies absent from
 * the selected cycle render at zero rather than disappearing -
 * "nobody did this in August" is a finding, and a vanishing
 * column looks like a bug.
 */
export function TechnologyMinutesChart({ data }: { data: TechnologyMinutes[] }) {
  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={data} margin={{ top: 22, right: 12, left: 4, bottom: 4 }}>
        <defs>
          <linearGradient id="tech-bar-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--chart-1)" stopOpacity={1} />
            <stop offset="100%" stopColor="var(--chart-1)" stopOpacity={0.55} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} stroke="var(--border)" strokeOpacity={0.6} />
        <XAxis dataKey="technology_name" interval={0} height={44} {...AXIS} />
        <YAxis width={48} tickFormatter={asHours} {...AXIS} />
        <Tooltip
          cursor={{ fill: 'var(--accent)', opacity: 0.06, radius: 8 }}
          content={tooltipFor<TechnologyMinutes>((row) => (
            <TooltipShell
              title={row.technology_name}
              rows={[
                `${formatMinutes(row.total_minutes)} total`,
                row.attendee_count > 0 &&
                  `${row.average_minutes} min average · ${row.attendee_count.toLocaleString()} attendees`,
              ]}
            />
          ))}
        />
        <Bar
          dataKey="total_minutes"
          fill="url(#tech-bar-fill)"
          radius={[8, 8, 0, 0]}
          maxBarSize={54}
          animationDuration={600}
        >
          <LabelList
            dataKey="total_minutes"
            position="top"
            className="fill-foreground"
            fontSize={10.5}
            formatter={numberFormatter((value) =>
              value > 0 ? `${Math.round(value / 60)}h` : '',
            )}
          />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

// =====================================================================
// Most engaged companies
// =====================================================================

/**
 * Horizontal bars, because company names are long: a vertical
 * axis would either truncate or tilt them.
 *
 * Small-sample companies are shown and flagged, never hidden and
 * never silently promoted - one person at 100% is not a more
 * engaged company than two hundred at 60%, which is why the
 * backend already sorts them last.
 */
export function CompanyEngagementChart({ data }: { data: CompanyEngagement[] }) {
  return (
    <ResponsiveContainer width="100%" height={Math.max(data.length * 38 + 40, 200)}>
      <BarChart
        data={data}
        layout="vertical"
        margin={{ top: 4, right: 46, left: 8, bottom: 4 }}
      >
        <defs>
          <linearGradient id="company-bar-fill" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="var(--chart-1)" stopOpacity={0.55} />
            <stop offset="100%" stopColor="var(--chart-1)" stopOpacity={1} />
          </linearGradient>
        </defs>
        <CartesianGrid horizontal={false} stroke="var(--border)" strokeOpacity={0.6} />
        <XAxis type="number" domain={[0, 100]} tickFormatter={asPercent} {...AXIS} />
        <YAxis
          type="category"
          dataKey="company_name"
          width={150}
          tickFormatter={(value: string) =>
            value.length > 22 ? `${value.slice(0, 21)}…` : value
          }
          {...AXIS}
        />
        <Tooltip
          cursor={{ fill: 'var(--accent)', opacity: 0.06, radius: 8 }}
          content={tooltipFor<CompanyEngagement>((row) => (
            <TooltipShell
              title={row.company_name}
              rows={[
                `${row.attendance_rate}% attendance rate`,
                `${row.participant_count} participants · ${formatMinutes(row.total_minutes)}`,
                row.is_small_sample && 'Small sample — ranked last regardless of rate',
              ]}
            />
          ))}
        />
        <Bar dataKey="attendance_rate" radius={[0, 8, 8, 0]} animationDuration={600}>
          {data.map((row, index) => (
            <Cell
              key={index}
              fill="url(#company-bar-fill)"
              fillOpacity={row.is_small_sample ? 0.4 : 1}
            />
          ))}
          <LabelList
            dataKey="attendance_rate"
            position="right"
            className="fill-foreground"
            fontSize={11}
            formatter={asPercent}
          />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

// =====================================================================
// Engagement across cycles
// =====================================================================

export function CycleTrendChart({ data }: { data: CycleEngagement[] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <AreaChart data={data} margin={{ top: 16, right: 16, left: 4, bottom: 4 }}>
        <defs>
          <linearGradient id="cycle-trend-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--chart-1)" stopOpacity={0.34} />
            <stop offset="100%" stopColor="var(--chart-1)" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} stroke="var(--border)" strokeOpacity={0.6} />
        <XAxis dataKey="label" {...AXIS} />
        <YAxis width={48} tickFormatter={asHours} {...AXIS} />
        <Tooltip
          content={tooltipFor<CycleEngagement>((row) => (
            <TooltipShell
              title={row.label}
              rows={[`${formatMinutes(row.total_minutes)} of session time`]}
            />
          ))}
        />
        <Area
          type="monotone"
          dataKey="total_minutes"
          stroke="var(--chart-1)"
          strokeWidth={2.5}
          fill="url(#cycle-trend-fill)"
          dot={{ r: 3.5, fill: 'var(--surface)', strokeWidth: 2 }}
          activeDot={{ r: 5 }}
          animationDuration={600}
        />
      </AreaChart>
    </ResponsiveContainer>
  )
}

// =====================================================================
// Participation spread
// =====================================================================

/**
 * Six bands on a hexagon. A pie would imply the bands are parts
 * of a whole competing for share; a radar reads as a shape, so
 * you can see at a glance whether participation is concentrated
 * at the ends or spread evenly.
 */
export function ParticipationSpreadChart({ data }: { data: CompanyShare[] }) {
  return (
    <ResponsiveContainer width="100%" height={290}>
      <RadarChart data={data} outerRadius="72%">
        <PolarGrid stroke="var(--border)" />
        <PolarAngleAxis
          dataKey="label"
          tick={{ fill: 'var(--text-muted)', fontSize: 11.5 }}
        />
        <PolarRadiusAxis
          tick={{ fill: 'var(--text-faint)', fontSize: 10 }}
          axisLine={false}
        />
        <Tooltip
          content={tooltipFor<CompanyShare>((row) => (
            <TooltipShell
              title={`${row.label} sessions`}
              rows={[`${row.count.toLocaleString()} participants`]}
            />
          ))}
        />
        <Radar
          dataKey="count"
          stroke="var(--chart-1)"
          strokeWidth={2.5}
          fill="var(--chart-1)"
          fillOpacity={0.22}
          animationDuration={600}
        />
      </RadarChart>
    </ResponsiveContainer>
  )
}

// =====================================================================
// Top participants
// =====================================================================

/**
 * A ranked list rather than a chart. Ten names with a magnitude
 * each is a table; drawing it as bars would spend a lot of space
 * to say the same thing less precisely.
 */
export function TopParticipantsList({ data }: { data: TopParticipant[] }) {
  const max = Math.max(...data.map((row) => row.total_minutes), 1)

  return (
    <ol className="space-y-1 px-3 py-2">
      {data.map((row, index) => (
        <li
          key={`${row.participant_name}-${index}`}
          className="hover:bg-muted/50 flex items-center gap-3 rounded-lg px-2 py-2 transition-colors"
        >
          <span className="text-muted-foreground w-5 shrink-0 text-right text-[12px] tabular-nums">
            {index + 1}
          </span>

          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-medium">
              {row.participant_name}
            </span>
            <span className="text-muted-foreground block truncate text-[11.5px]">
              {row.company_name ?? '—'}
            </span>
            <span
              className="bg-chart-1/70 mt-1.5 block h-1 rounded-full"
              style={{ width: `${(row.total_minutes / max) * 100}%` }}
            />
          </span>

          <span className="shrink-0 text-[12.5px] font-medium tabular-nums">
            {formatMinutes(row.total_minutes)}
          </span>
        </li>
      ))}
    </ol>
  )
}
