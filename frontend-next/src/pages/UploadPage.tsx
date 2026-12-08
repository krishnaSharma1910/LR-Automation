import { useRef, useState, type DragEvent } from 'react'
import {
  CheckCircle2,
  FileSpreadsheet,
  Loader2,
  TriangleAlert,
  UploadCloud,
} from 'lucide-react'
import { toast } from 'sonner'

import { api, LONG_REQUEST_TIMEOUT_MS } from '@/api/client'
import { batchUploadCompleted } from '@/api/invalidate'
import type { BatchUploadResult, Page, ReportingCycle } from '@/api/types'
import { CycleDownloadButton } from '@/components/DownloadButton'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'

const ACCEPTED = '.csv,.xlsx'

/**
 * A file the backend reported on. `status` is the pipeline's own
 * word for what happened, so it is shown rather than mapped to
 * something invented here.
 */
function statusTone(status: string): 'success' | 'danger' | 'muted' {
  const value = status.toLowerCase()
  if (value === 'success') return 'success'
  if (value === 'skipped' || value === 'ignored') return 'muted'
  return 'danger'
}

function StatusBadge({ status }: { status: string }) {
  const tone = statusTone(status)

  return (
    <Badge
      variant="secondary"
      className={cn(
        'capitalize',
        tone === 'success' && 'bg-success-soft text-success',
        tone === 'danger' && 'bg-danger-soft text-danger',
      )}
    >
      {tone === 'success' ? (
        <CheckCircle2 className="size-3.5" />
      ) : tone === 'danger' ? (
        <TriangleAlert className="size-3.5" />
      ) : null}
      {status}
    </Badge>
  )
}

export default function UploadPage() {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [busyCount, setBusyCount] = useState(0)
  const [result, setResult] = useState<BatchUploadResult | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  // null = Automatic: LMS joins the report this upload's Zoom files
  // went to. The LMS export names no month, so running one on its
  // own needs its report chosen here.
  const [lmsCycleId, setLmsCycleId] = useState<string | null>(null)

  const { data: cycles } = useApi<Page<ReportingCycle>>(
    '/reporting-cycles?page=1&page_size=100',
  )
  // Only reports that exist - there is nothing to add LMS to otherwise -
  // and that name a cohort and phase: the LMS export's rows are picked
  // out by cohort, so a blank-cohort report can't take one (the server
  // refuses it too).
  const lmsOptions = (cycles?.items ?? [])
    .filter(
      (cycle) =>
        cycle.output_filename && cycle.cohort?.trim() && cycle.phase?.trim(),
    )
    .map((cycle) => ({
      value: String(cycle.id),
      label: `Cohort ${cycle.cohort} Phase ${cycle.phase} — ${cycle.month} ${cycle.year}`,
    }))

  const uploading = busyCount > 0

  async function upload(fileList: FileList | null) {
    const files = Array.from(fileList ?? [])
    if (!files.length) return

    setBusyCount(files.length)
    setResult(null)
    setFailure(null)

    const form = new FormData()
    // The field name has to be "files" for every entry - that is
    // what FastAPI binds the list parameter from.
    files.forEach((file) => form.append('files', file))
    if (lmsCycleId) form.append('lms_reporting_cycle_id', lmsCycleId)

    try {
      // The backend parses every file inline before responding, so
      // this is minutes, not seconds, for a real batch. Aborting
      // client-side wouldn't stop it either - the server would carry
      // on and a retry would process the same files twice.
      const response = await api<BatchUploadResult>(
        '/batch/files/process-batch',
        { method: 'POST', body: form, timeoutMs: LONG_REQUEST_TIMEOUT_MS },
      )

      setResult(response)
      // Back to Automatic, so the next month's upload can't quietly
      // land in this one's report.
      setLmsCycleId(null)

      // A batch can create participants, write attendance, open
      // reconciliation rows and move every count in the app at
      // once - so nothing cached survives it.
      batchUploadCompleted()

      if (response.needs_attention > 0) {
        toast.warning(
          `${response.succeeded} processed, ${response.needs_attention} need attention`,
        )
      } else {
        toast.success(
          `${response.succeeded} file${response.succeeded === 1 ? '' : 's'} processed`,
        )
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Upload failed'
      setFailure(message)
      toast.error(message)
    } finally {
      setBusyCount(0)
      // Clearing the input matters: without it, picking the same
      // file again fires no change event and looks like the app
      // ignored the click.
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(false)
    if (!uploading) void upload(event.dataTransfer.files)
  }

  return (
    <>
      <PageHeader description="Drop Zoom attendance exports or LMS engagement reports here. Files are processed the same way the command-line pipeline processes them." />

      <div className="space-y-4">
        <Card className="p-0">
          <CardContent className="space-y-4 p-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <span className="text-[13px] font-medium">Report for LMS files</span>
              <FilterSelect
                ariaLabel="Report for LMS files"
                className="w-[300px] max-w-full"
                value={lmsCycleId}
                onChange={setLmsCycleId}
                options={lmsOptions}
                allLabel="Automatic — from this upload's Zoom files"
              />
              <span className="text-muted-foreground text-[12.5px]">
                {lmsCycleId
                  ? 'LMS goes into this report; its other technologies are kept.'
                  : 'Choose a report to upload an LMS file on its own.'}
              </span>
            </div>

            <div
              role="button"
              tabIndex={0}
              aria-disabled={uploading}
              onClick={() => !uploading && inputRef.current?.click()}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault()
                  if (!uploading) inputRef.current?.click()
                }
              }}
              onDragEnter={(event) => {
                event.preventDefault()
                setDragging(true)
              }}
              onDragOver={(event) => {
                event.preventDefault()
                setDragging(true)
              }}
              onDragLeave={(event) => {
                event.preventDefault()
                setDragging(false)
              }}
              onDrop={handleDrop}
              className={cn(
                'group/drop flex cursor-pointer flex-col items-center justify-center gap-4 rounded-2xl border-2 border-dashed px-6 py-16 text-center transition-all duration-300',
                dragging
                  ? 'border-primary bg-primary/8 scale-[1.01]'
                  : 'border-primary/25 bg-primary/[0.025] hover:border-primary/60 hover:bg-primary/[0.05]',
                uploading && 'pointer-events-none opacity-60',
              )}
            >
              <div
                className={cn(
                  'bg-accent-gradient text-primary-foreground shadow-accent flex size-14 items-center justify-center rounded-2xl transition-transform duration-300 group-hover/drop:-translate-y-1',
                  dragging && '-translate-y-1 scale-105',
                )}
              >
                {uploading ? (
                  <Loader2 className="size-6 animate-spin" />
                ) : (
                  <UploadCloud className="size-6" strokeWidth={1.7} />
                )}
              </div>

              <div className="space-y-1">
                <p className="font-heading text-[16px] font-semibold">
                  {uploading
                    ? `Processing ${busyCount} file${busyCount === 1 ? '' : 's'}…`
                    : 'Drop Zoom or LMS files here'}
                </p>
                <p className="text-muted-foreground text-[13px]">
                  {uploading
                    ? 'This runs the full pipeline, so it can take a moment.'
                    : 'or click to browse — .csv / .xlsx, one or many at once'}
                </p>
              </div>

              <input
                ref={inputRef}
                type="file"
                multiple
                accept={ACCEPTED}
                hidden
                onChange={(event) => void upload(event.target.files)}
              />
            </div>
          </CardContent>
        </Card>

        {failure && (
          <Card className="border-danger/40 p-0">
            <CardContent className="text-danger flex items-start gap-3 p-4 text-[13px]">
              <TriangleAlert className="mt-px size-4 shrink-0" />
              <span>{failure}</span>
            </CardContent>
          </Card>
        )}

        {result && (
          <Card className="overflow-hidden p-0">
            <div className="flex items-center gap-2 px-4 py-3">
              <h2 className="text-[14px] font-semibold">Results</h2>
              <Badge variant="secondary" className="bg-success-soft text-success">
                {result.succeeded} processed
              </Badge>
              {result.needs_attention > 0 && (
                <Badge variant="secondary" className="bg-danger-soft text-danger">
                  {result.needs_attention} need attention
                </Badge>
              )}
            </div>

            <Separator />

            <ul className="divide-border divide-y">
              {result.results.map((file, index) => (
                <li
                  key={`${file.file}-${index}`}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    <FileSpreadsheet className="text-muted-foreground size-4 shrink-0" />
                    <span className="truncate text-[13px] font-medium">
                      {file.file}
                    </span>
                  </span>

                  <span className="flex items-center gap-2.5">
                    {file.detail && (
                      <span className="text-muted-foreground text-[12.5px]">
                        {file.detail}
                      </span>
                    )}
                    <StatusBadge status={file.status} />
                  </span>
                </li>
              ))}
            </ul>

            {result.reporting_cycles.length > 0 && (
              <>
                <Separator />
                <div className="bg-muted/40 space-y-3 px-4 py-4">
                  <p className="text-muted-foreground text-[12.5px]">
                    Reports updated by this upload
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {result.reporting_cycles.map((cycle) => (
                      <CycleDownloadButton
                        key={cycle.id}
                        cycle={cycle}
                        variant="secondary"
                        label={`Cohort ${cycle.cohort} Phase ${cycle.phase} — ${cycle.month} ${cycle.year}`}
                      />
                    ))}
                  </div>
                </div>
              </>
            )}
          </Card>
        )}
      </div>
    </>
  )
}
