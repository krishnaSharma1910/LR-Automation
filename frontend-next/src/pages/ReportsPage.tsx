import { FileSpreadsheet, RefreshCw } from 'lucide-react'

import type { Page, ReportingCycle } from '@/api/types'
import { CycleDownloadButton } from '@/components/DownloadButton'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useApi } from '@/hooks/useApi'

/**
 * Every reporting cycle, newest first, each with a link to the
 * workbook the pipeline actually produced for it.
 *
 * Deliberately not paginated. There is one cycle per month, so
 * even years of history fits on a page, and paging would hide the
 * most useful thing about the list: how far back the data goes.
 */
export default function ReportsPage() {
  const { data, error, loading, fetching, refetch } =
    useApi<Page<ReportingCycle>>('/reporting-cycles?page=1&page_size=100')

  return (
    <>
      <PageHeader description="Download the generated Excel workbook for any reporting cycle.">
        <Button
          variant="outline"
          size="sm"
          onClick={refetch}
          disabled={fetching}
          title="Refresh the list"
        >
          <RefreshCw className={fetching ? 'size-4 animate-spin' : 'size-4'} />
          Refresh
        </Button>
      </PageHeader>

      <Card className="overflow-hidden p-0">
        {loading ? (
          <LoadingRows />
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : !data?.items.length ? (
          <EmptyState
            icon={<FileSpreadsheet className="size-5" strokeWidth={1.7} />}
            title="No reports yet"
            hint="Reports appear here once attendance files have been uploaded and processed."
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Period</TableHead>
                <TableHead>Cohort</TableHead>
                <TableHead>Phase</TableHead>
                <TableHead>File</TableHead>
                <TableHead className="w-px text-right whitespace-nowrap">
                  <span className="sr-only">Download</span>
                </TableHead>
              </TableRow>
            </TableHeader>

            <TableBody>
              {data.items.map((cycle) => (
                <TableRow key={cycle.id}>
                  <TableCell className="font-medium">
                    {cycle.month} {cycle.year}
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary">Cohort {cycle.cohort}</Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary">Phase {cycle.phase}</Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground max-w-[26rem] truncate text-[12.5px]">
                    {cycle.output_filename ?? 'Not generated yet'}
                  </TableCell>
                  <TableCell className="w-px text-right whitespace-nowrap">
                    <CycleDownloadButton cycle={cycle} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
    </>
  )
}
