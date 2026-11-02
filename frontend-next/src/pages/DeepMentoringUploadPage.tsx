import { useRef, useState, type DragEvent, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  TriangleAlert,
  UploadCloud,
} from 'lucide-react'
import { toast } from 'sonner'

import { api, apiDownload } from '@/api/client'
import { deepMentoringChanged } from '@/api/invalidate'
import type { DeepMentoringAttendanceImportResult, DeepMentoringGroup } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'

/**
 * Picks a group, enters the session number the admin has already
 * chosen for it (D3 - never inferred), and uploads that session's
 * Zoom export. Mirrors UploadPage.tsx's dropzone, single-file
 * instead of many, since the group/session it belongs to has to be
 * picked first.
 */
export default function DeepMentoringUploadPage() {
  const { data: groups, error: groupsError, loading: groupsLoading } =
    useApi<DeepMentoringGroup[]>('/deep-mentoring/groups')

  const inputRef = useRef<HTMLInputElement>(null)
  const [groupId, setGroupId] = useState<string | null>(null)
  const [sequenceNumber, setSequenceNumber] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [dragging, setDragging] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [result, setResult] = useState<DeepMentoringAttendanceImportResult | null>(null)
  const [failure, setFailure] = useState<string | null>(null)

  function pickFile(fileList: FileList | null) {
    const picked = fileList?.[0] ?? null
    setFile(picked)
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(false)
    if (!uploading) pickFile(event.dataTransfer.files)
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()

    if (!groupId || !sequenceNumber || !file) return

    setUploading(true)
    setResult(null)
    setFailure(null)

    const form = new FormData()
    form.append('file', file)

    try {
      const response = await api<DeepMentoringAttendanceImportResult>(
        `/deep-mentoring/groups/${groupId}/sessions/${sequenceNumber}/attendance`,
        { method: 'POST', body: form },
      )

      setResult(response)
      deepMentoringChanged()

      if (response.review_created > 0) {
        toast.warning(
          `${response.present} present, ${response.review_created} need review`,
        )
      } else {
        toast.success(`${response.present} present`)
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Upload failed'
      setFailure(message)
      toast.error(message)
    } finally {
      setUploading(false)
      setFile(null)
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  async function handleDownload() {
    setDownloading(true)
    try {
      await apiDownload('/deep-mentoring/workbook', 'Deep_Mentoring_Attendance.xlsx')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Download failed')
    } finally {
      setDownloading(false)
    }
  }

  const groupOptions = (groups ?? []).map((group) => ({
    value: String(group.id),
    label: group.name,
  }))

  const canSubmit = Boolean(groupId && sequenceNumber && file) && !uploading

  return (
    <>
      <PageHeader description="Upload a Deep Mentoring Zoom export against one group and session.">
        <Button variant="outline" size="sm" onClick={handleDownload} disabled={downloading}>
          {downloading ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <Download className="size-4" />
          )}
          Download workbook
        </Button>
      </PageHeader>

      <div className="space-y-4">
        <Card>
          <CardContent>
            {groupsLoading ? (
              <LoadingRows rows={2} />
            ) : groupsError ? (
              <ErrorState message={groupsError} />
            ) : !groupOptions.length ? (
              <EmptyState
                title="No Deep Mentoring groups yet"
                hint="Run the roster import (python -m lr.deep_mentoring.import_roster) before uploading attendance."
              />
            ) : (
              <form onSubmit={handleSubmit} className="space-y-4">
                <div className="flex flex-wrap items-end gap-4">
                  <div className="space-y-2">
                    <Label htmlFor="dm-group">Group</Label>
                    <FilterSelect
                      value={groupId}
                      onChange={setGroupId}
                      options={groupOptions}
                      placeholder="Select a group"
                      className="w-[280px]"
                      ariaLabel="Group"
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="dm-session">Session number</Label>
                    <Input
                      id="dm-session"
                      type="number"
                      min={1}
                      inputMode="numeric"
                      className="w-[140px]"
                      value={sequenceNumber}
                      onChange={(event) => setSequenceNumber(event.target.value)}
                      placeholder="e.g. 1"
                    />
                  </div>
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
                    'group/drop flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-6 py-10 text-center transition-all duration-300',
                    dragging
                      ? 'border-primary bg-primary/8 scale-[1.01]'
                      : 'border-primary/25 bg-primary/[0.025] hover:border-primary/60 hover:bg-primary/[0.05]',
                    uploading && 'pointer-events-none opacity-60',
                  )}
                >
                  <span className="bg-accent-gradient text-primary-foreground shadow-accent mb-1 flex size-12 items-center justify-center rounded-2xl transition-transform duration-300 group-hover/drop:-translate-y-1">
                    <UploadCloud className="size-6" strokeWidth={1.8} />
                  </span>
                  <p className="text-[14px] font-medium">
                    {file ? file.name : 'Drop the Zoom export here, or click to browse'}
                  </p>
                  <p className="text-muted-foreground text-[12.5px]">.csv</p>

                  <input
                    ref={inputRef}
                    type="file"
                    accept=".csv"
                    hidden
                    onChange={(event) => pickFile(event.target.files)}
                  />
                </div>

                <Button type="submit" disabled={!canSubmit}>
                  {uploading ? (
                    <Loader2 className="size-4 animate-spin" />
                  ) : (
                    <FileSpreadsheet className="size-4" />
                  )}
                  {uploading ? 'Processing…' : 'Upload attendance'}
                </Button>
              </form>
            )}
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
            <div className="flex flex-wrap items-center gap-2 px-4 py-3">
              <h2 className="text-[14px] font-semibold">Result</h2>
              <Badge variant="secondary" className="bg-success-soft text-success">
                <CheckCircle2 className="size-3.5" />
                {result.present} present
              </Badge>
              {result.review_created > 0 && (
                <Badge variant="secondary" className="bg-danger-soft text-danger">
                  <TriangleAlert className="size-3.5" />
                  {result.review_created} need review
                </Badge>
              )}
              {result.review_existing > 0 && (
                <Badge variant="secondary">{result.review_existing} already open</Badge>
              )}
            </div>

            <Separator />

            <div className="text-muted-foreground space-y-1.5 px-4 py-3 text-[13px]">
              <p>
                Attendance: {result.attendance_created} created,{' '}
                {result.attendance_updated} updated.
              </p>
              {result.warnings.length > 0 && (
                <ul className="list-inside list-disc">
                  {result.warnings.map((warning, index) => (
                    <li key={index}>{warning}</li>
                  ))}
                </ul>
              )}
            </div>

            {result.review_created > 0 && (
              <>
                <Separator />
                <div className="bg-muted/40 px-4 py-3">
                  <Button asChild variant="secondary" size="sm">
                    <Link to={`/deep-mentoring/review?session=${result.session_id}`}>
                      Review the {result.review_created} unmatched attendee
                      {result.review_created === 1 ? '' : 's'}
                    </Link>
                  </Button>
                </div>
              </>
            )}
          </Card>
        )}
      </div>
    </>
  )
}
