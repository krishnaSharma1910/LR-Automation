import { useState } from 'react'
import { Download, Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { apiDownload } from '@/api/client'
import { Button } from '@/components/ui/button'
import type { ReportingCycle } from '@/api/types'

/**
 * Downloads a reporting cycle's workbook.
 *
 * The endpoint is authenticated, so this cannot be a plain <a
 * href> - an anchor cannot send the Bearer header. The client
 * fetches the bytes and hands them to a synthetic click instead.
 *
 * A cycle with no `output_filename` has never had a report
 * written for it, and the endpoint 404s in that case. Rather than
 * offering a button that is guaranteed to fail, it is disabled
 * and says why.
 */
export function CycleDownloadButton({
  cycle,
  variant = 'outline',
  size = 'sm',
  label,
  basePath = '/reporting-cycles',
}: {
  cycle: ReportingCycle
  variant?: 'outline' | 'secondary' | 'default'
  size?: 'sm' | 'default'
  label?: string
  /** Lets the roster-snapshot beta page point this at /beta/reporting-cycles instead. */
  basePath?: string
}) {
  const [busy, setBusy] = useState(false)
  const available = Boolean(cycle.output_filename)

  async function handleClick() {
    setBusy(true)

    try {
      await apiDownload(
        `${basePath}/${cycle.id}/download`,
        cycle.output_filename ?? 'report.xlsx',
      )
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Download failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Button
      variant={variant}
      size={size}
      onClick={handleClick}
      disabled={busy || !available}
      title={
        available
          ? cycle.output_filename ?? undefined
          : 'No report has been generated for this cycle yet'
      }
    >
      {busy ? (
        <Loader2 className="size-4 animate-spin" />
      ) : (
        <Download className="size-4" />
      )}
      {label ?? (available ? 'Download' : 'Not generated')}
    </Button>
  )
}
