import { BarChart3, Download, LogOut, Monitor, Moon, Sun, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { api } from '@/api/client'
import { errorMessage } from '@/api/errors'
import { useMetrics } from '@/api/queries'
import { useAuth } from '@/auth/AuthContext'
import { Button } from '@/components/ui/button'
import { Badge, Callout, Card, PageContainer, PageHeader, SectionTitle, Skeleton } from '@/components/ui/primitives'
import { useToast } from '@/components/ui/toast'
import { cn } from '@/lib/cn'
import { formatCost, formatDuration, formatNumber } from '@/lib/format'
import { useDocumentTitle } from '@/lib/hooks'
import { MODE_LABELS, STATUS_LABELS } from '@/lib/lecture'
import { useTheme, type ThemeChoice } from '@/lib/theme'

const THEMES: { value: ThemeChoice; label: string; icon: LucideIcon }[] = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'Match my device', icon: Monitor },
]

function saveTextFile(filename: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Give the browser a moment to start the download before releasing the data.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function MetricsSection() {
  const metrics = useMetrics()
  const toast = useToast()
  const [downloading, setDownloading] = useState(false)
  const rows = metrics.data ?? []

  const downloadCsv = async () => {
    setDownloading(true)
    try {
      const csv = await api.getMetricsCsv()
      saveTextFile(`studypartner-metrics-${new Date().toISOString().slice(0, 10)}.csv`, csv, 'text/csv;charset=utf-8')
    } catch (error) {
      toast.error("Couldn't download the CSV", errorMessage(error))
    } finally {
      setDownloading(false)
    }
  }

  return (
    <section aria-labelledby="metrics-heading">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div>
          <SectionTitle>
            <span id="metrics-heading">Processing metrics</span>
          </SectionTitle>
          <p className="mt-0.5 text-[13px] text-muted-foreground">
            Time, tokens and estimated cost for each lecture. Used for the project’s cost and latency write-up.
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={downloadCsv} loading={downloading} disabled={metrics.isLoading}>
          {!downloading && <Download className="h-4 w-4" aria-hidden="true" />}
          Download CSV
        </Button>
      </div>

      {metrics.isError && (
        <Callout
          tone="danger"
          title="We couldn’t load the metrics"
          action={
            <Button variant="secondary" size="sm" onClick={() => metrics.refetch()}>
              Try again
            </Button>
          }
        >
          {errorMessage(metrics.error)}
        </Callout>
      )}

      {metrics.isLoading && (
        <Card className="space-y-3 p-4" aria-busy="true" aria-label="Loading metrics">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-4 w-full" />
          ))}
        </Card>
      )}

      {metrics.isSuccess && rows.length === 0 && (
        <Card className="flex flex-col items-center px-6 py-10 text-center">
          <BarChart3 className="h-5 w-5 text-muted-foreground" aria-hidden="true" />
          <p className="mt-3 text-sm font-medium text-foreground">No metrics yet</p>
          <p className="mt-1 text-[13px] text-muted-foreground">Numbers appear here after a lecture has been processed.</p>
        </Card>
      )}

      {metrics.isSuccess && rows.length > 0 && (
        <Card className="overflow-x-auto scrollbar-thin">
          <table className="w-full min-w-[60rem] text-left text-[13px]">
            <caption className="sr-only">Processing metrics for each lecture</caption>
            <thead>
              <tr className="border-b border-border text-xs text-muted-foreground">
                {[
                  ['Lecture', ''],
                  ['Status', ''],
                  ['Mode', ''],
                  ['Slides', 'text-right'],
                  ['Text / image', 'text-right'],
                  ['Tokens in', 'text-right'],
                  ['Tokens out', 'text-right'],
                  ['AI calls', 'text-right'],
                  ['Retries', 'text-right'],
                  ['AI time', 'text-right'],
                  ['Total time', 'text-right'],
                  ['Est. cost', 'text-right'],
                  ['Model', ''],
                ].map(([label, align]) => (
                  <th key={label} scope="col" className={cn('whitespace-nowrap px-3 py-2.5 font-medium', align)}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((row) => (
                <tr key={row.lecture_id} className="tabular-nums">
                  <th scope="row" className="max-w-[16rem] truncate px-3 py-2.5 font-medium text-foreground" title={row.title}>
                    {row.title}
                    {row.deduplicated_from && (
                      <Badge className="ml-2" title="Results were reused from an identical upload, so no AI cost">
                        Reused
                      </Badge>
                    )}
                  </th>
                  <td className="whitespace-nowrap px-3 py-2.5">
                    <Badge
                      tone={row.status === 'completed' ? 'success' : row.status === 'failed' ? 'danger' : 'accent'}
                    >
                      {STATUS_LABELS[row.status]}
                    </Badge>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-muted-foreground">{MODE_LABELS[row.processing_mode]}</td>
                  <td className="px-3 py-2.5 text-right">{formatNumber(row.slide_count)}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right">
                    {formatNumber(row.text_slides)} / {formatNumber(row.multimodal_slides)}
                  </td>
                  <td className="px-3 py-2.5 text-right">{formatNumber(row.input_tokens)}</td>
                  <td className="px-3 py-2.5 text-right">{formatNumber(row.output_tokens)}</td>
                  <td className="px-3 py-2.5 text-right">{formatNumber(row.model_invocations)}</td>
                  <td className="px-3 py-2.5 text-right">{formatNumber(row.retries)}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right">{formatDuration(row.inference_ms)}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right">{formatDuration(row.processing_ms)}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right">{formatCost(row.estimated_cost_usd)}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-muted-foreground">{row.model_id || '–'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </section>
  )
}

export default function SettingsPage() {
  useDocumentTitle('Settings')
  const { choice, setChoice } = useTheme()
  const { user, signOut } = useAuth()

  return (
    <PageContainer>
      <PageHeader title="Settings" />

      <div className="space-y-10">
        <section aria-labelledby="appearance-heading">
          <SectionTitle className="mb-3">
            <span id="appearance-heading">Appearance</span>
          </SectionTitle>
          <Card className="p-4">
            <fieldset>
              <legend className="text-sm font-medium text-foreground">Theme</legend>
              <div className="mt-3 grid gap-2 sm:grid-cols-3">
                {THEMES.map(({ value, label, icon: Icon }) => (
                  <label
                    key={value}
                    className={cn(
                      'flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2.5 text-sm transition-colors',
                      'has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring',
                      choice === value
                        ? 'border-primary bg-accent-soft/60 font-medium text-foreground'
                        : 'border-border text-muted-foreground hover:border-border-strong hover:text-foreground',
                    )}
                  >
                    <input
                      type="radio"
                      name="theme"
                      value={value}
                      checked={choice === value}
                      onChange={() => setChoice(value)}
                      className="sr-only"
                    />
                    <Icon className="h-4 w-4" aria-hidden="true" />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
          </Card>
        </section>

        <section aria-labelledby="account-heading">
          <SectionTitle className="mb-3">
            <span id="account-heading">Account</span>
          </SectionTitle>
          <Card className="flex flex-wrap items-center justify-between gap-4 p-4">
            <div className="min-w-0">
              <p className="text-[13px] text-muted-foreground">Signed in as</p>
              <p className="truncate text-sm font-medium text-foreground">{user?.email}</p>
            </div>
            <Button variant="secondary" onClick={signOut}>
              <LogOut className="h-4 w-4" aria-hidden="true" />
              Sign out
            </Button>
          </Card>
          <p className="mt-2 text-[13px] text-muted-foreground">
            Accounts are created by the project owner. Ask them if you need your password changed.
          </p>
        </section>

        <MetricsSection />
      </div>
    </PageContainer>
  )
}
