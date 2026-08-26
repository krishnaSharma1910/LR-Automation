import { useRef, useState, type FormEvent } from 'react'
import { FlaskConical, RefreshCcw, TriangleAlert, UploadCloud } from 'lucide-react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import type {
  BetaRegenerateResult,
  BetaUploadResult,
  Page,
  ReportingCycle,
  Technology,
} from '@/api/types'
import { CycleDownloadButton } from '@/components/DownloadButton'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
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
 * "Upload" here is a plain email,minutes CSV, not a real Zoom/LMS
 * export - see lr/api/services/beta_report_service.py's module
 * docstring for why. This page exists to prove the roster-
 * snapshot mechanism itself (a cycle's roster freezes; a later
 * cycle correctly excludes someone deactivated in between;
 * Regenerate rebuilds a cycle from nothing but the database),
 * against a sandbox database completely separate from production
 * - see ROSTER_SNAPSHOTS.md Phase 4.
 */
export default function RosterSnapshotsBetaPage() {
  const technologies = useApi<Technology[]>('/beta/technologies')
  const cycles = useApi<Page<ReportingCycle>>(
    '/beta/reporting-cycles?page=1&page_size=50',
  )

  const inputRef = useRef<HTMLInputElement>(null)

  const [cohort, setCohort] = useState('6')
  const [phase, setPhase] = useState('2')
  const [month, setMonth] = useState('June')
  const [year, setYear] = useState('2026')
  const [technologyId, setTechnologyId] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)

  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [lastResult, setLastResult] = useState<BetaUploadResult | null>(null)

  const [regeneratingId, setRegeneratingId] = useState<number | null>(null)
  const [confirmingReset, setConfirmingReset] = useState(false)
  const [resetting, setResetting] = useState(false)

  async function handleUpload(event: FormEvent) {
    event.preventDefault()
    if (!technologyId || !file) return

    setUploading(true)
    setUploadError(null)

    const form = new FormData()
    form.append('cohort', cohort.trim())
    form.append('phase', phase.trim())
    form.append('month', month.trim())
    form.append('year', year.trim())
    form.append('technology_id', technologyId)
    form.append('file', file)

    try {
      const result = await api<BetaUploadResult>('/beta/reporting-cycles/upload', {
        method: 'POST',
        body: form,
      })

      setLastResult(result)

      if (result.unmatched_emails.length > 0) {
        toast.warning(
          `${result.matched_count} matched, ${result.unmatched_emails.length} unmatched`,
        )
      } else {
        toast.success(`${result.matched_count} matched`)
      }

      cycles.refetch()
      setFile(null)
      if (inputRef.current) inputRef.current.value = ''
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setUploading(false)
    }
  }

  async function handleRegenerate(cycle: ReportingCycle) {
    setRegeneratingId(cycle.id)

    try {
      const summary = await api<BetaRegenerateResult>(
        `/beta/reporting-cycles/${cycle.id}/regenerate`,
        { method: 'POST' },
      )

      toast.success(
        `Regenerated — ${summary.attendance_records_applied} attendance value(s) ` +
          `applied across ${summary.worksheets_touched} worksheet(s)`,
      )
      cycles.refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Regenerate failed')
    } finally {
      setRegeneratingId(null)
    }
  }

  async function handleReset() {
    setResetting(true)

    try {
      await api('/beta/reset', { method: 'POST' })
      toast.success('Sandbox reset to its seeded state')
      setConfirmingReset(false)
      setLastResult(null)
      cycles.refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Reset failed')
    } finally {
      setResetting(false)
    }
  }

  return (
    <>
      <PageHeader description="A sandboxed test area for the per-cycle roster snapshot feature — separate database, separate files, zero effect on real data or reports.">
        <Button variant="outline" size="sm" onClick={() => setConfirmingReset(true)}>
          <RefreshCcw className="size-4" />
          Reset sandbox
        </Button>
      </PageHeader>

      <Card className="border-primary/30 bg-primary/5 mb-4 p-0">
        <CardContent className="flex items-start gap-3 p-4 text-[13px]">
          <FlaskConical className="text-primary mt-0.5 size-4 shrink-0" />
          <p className="text-muted-foreground">
            Everything on this page reads and writes a separate sandbox database
            and separate output files under{' '}
            <code className="bg-muted rounded px-1 py-0.5 text-[12px]">
              data/output/beta
            </code>
            . Nothing here can affect the real roster, real reports, or the
            Participants/Reports pages. "Upload" takes a simple{' '}
            <code className="bg-muted rounded px-1 py-0.5 text-[12px]">
              email,minutes
            </code>{' '}
            CSV rather than a real Zoom/LMS export — this page proves the
            snapshot mechanism, not file parsing.
          </p>
        </CardContent>
      </Card>

      <Card className="mb-4 overflow-hidden p-0">
        <div className="px-4 py-3">
          <h2 className="text-[14px] font-semibold">Upload attendance</h2>
        </div>
        <Separator />
        <form onSubmit={handleUpload}>
          <CardContent className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-2">
              <Label htmlFor="rsb-cohort">Cohort</Label>
              <Input
                id="rsb-cohort"
                required
                value={cohort}
                onChange={(event) => setCohort(event.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="rsb-phase">Phase</Label>
              <Input
                id="rsb-phase"
                required
                value={phase}
                onChange={(event) => setPhase(event.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="rsb-month">Month</Label>
              <Input
                id="rsb-month"
                required
                value={month}
                onChange={(event) => setMonth(event.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="rsb-year">Year</Label>
              <Input
                id="rsb-year"
                required
                value={year}
                onChange={(event) => setYear(event.target.value)}
              />
            </div>

            <div className="space-y-2 sm:col-span-2">
              <Label>Technology</Label>
              <FilterSelect
                ariaLabel="Technology"
                className="w-full"
                placeholder="Choose a technology"
                value={technologyId}
                onChange={setTechnologyId}
                options={(technologies.data ?? []).map((tech) => ({
                  value: String(tech.id),
                  label: tech.name,
                }))}
              />
            </div>

            <div className="space-y-2 sm:col-span-2">
              <Label htmlFor="rsb-file">Attendance CSV (email, minutes)</Label>
              <Input
                id="rsb-file"
                ref={inputRef}
                type="file"
                accept=".csv"
                required
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </div>

            {uploadError && (
              <p
                role="alert"
                className="bg-danger-soft text-danger rounded-lg px-3 py-2 text-[12.5px] sm:col-span-2 lg:col-span-4"
              >
                {uploadError}
              </p>
            )}
          </CardContent>
          <Separator />
          <div className="flex justify-end p-4">
            <Button type="submit" disabled={uploading || !technologyId || !file}>
              <UploadCloud className="size-4" />
              {uploading ? 'Uploading…' : 'Upload'}
            </Button>
          </div>
        </form>
      </Card>

      {lastResult && (
        <Card className="mb-4 overflow-hidden p-0">
          <div className="flex flex-wrap items-center gap-2 px-4 py-3">
            <h2 className="text-[14px] font-semibold">Last upload</h2>
            <Badge variant="secondary" className="bg-success-soft text-success">
              {lastResult.matched_count} matched
            </Badge>
            {lastResult.unmatched_emails.length > 0 && (
              <Badge variant="secondary" className="bg-danger-soft text-danger">
                {lastResult.unmatched_emails.length} unmatched
              </Badge>
            )}
          </div>
          <Separator />
          <CardContent className="space-y-3 p-4 text-[13px]">
            <p>
              <span className="text-muted-foreground">Processed companies: </span>
              {lastResult.processed_companies.length
                ? lastResult.processed_companies.join(', ')
                : '—'}
            </p>
            {lastResult.skipped_companies.length > 0 && (
              <p>
                <span className="text-muted-foreground">Skipped: </span>
                {lastResult.skipped_companies
                  .map((entry) => `${entry.company} (${entry.reason})`)
                  .join(', ')}
              </p>
            )}
            {lastResult.unmatched_emails.length > 0 && (
              <p>
                <span className="text-muted-foreground">
                  Unmatched emails (inactive, SPOC, or not on the sandbox roster):{' '}
                </span>
                {lastResult.unmatched_emails.join(', ')}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      <Card className="overflow-hidden p-0">
        <div className="px-4 py-3">
          <h2 className="text-[14px] font-semibold">Beta reporting cycles</h2>
        </div>
        <Separator />

        {!cycles.data?.items.length ? (
          <p className="text-muted-foreground p-4 text-[13px]">
            {cycles.loading ? 'Loading…' : 'No beta cycles yet — upload attendance above to create one.'}
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Cycle</TableHead>
                <TableHead>Report</TableHead>
                <TableHead className="w-px text-right">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {cycles.data.items.map((cycle) => (
                <TableRow key={cycle.id}>
                  <TableCell className="font-medium">
                    Cohort {cycle.cohort} Phase {cycle.phase} — {cycle.month} {cycle.year}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {cycle.output_filename ?? 'Not generated'}
                  </TableCell>
                  <TableCell className="flex justify-end gap-2 whitespace-nowrap">
                    <CycleDownloadButton cycle={cycle} basePath="/beta/reporting-cycles" />
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={regeneratingId === cycle.id || !cycle.output_filename}
                      onClick={() => void handleRegenerate(cycle)}
                    >
                      {regeneratingId === cycle.id ? 'Regenerating…' : 'Regenerate'}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>

      <Dialog open={confirmingReset} onOpenChange={setConfirmingReset}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <TriangleAlert className="text-danger size-4" />
              Reset the sandbox?
            </DialogTitle>
            <DialogDescription>
              Wipes every beta reporting cycle and participant change, and
              reseeds a fresh test roster. This only ever affects the sandbox —
              real data is untouched.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmingReset(false)}>
              Cancel
            </Button>
            <Button variant="destructive" disabled={resetting} onClick={() => void handleReset()}>
              {resetting ? 'Resetting…' : 'Reset sandbox'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
