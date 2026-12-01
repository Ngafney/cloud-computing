import { Wordmark } from '@/components/layout/Wordmark'
import { Callout, Card } from '@/components/ui/primitives'

/** Shown instead of the app when it doesn't know where the backend is. */
export default function ConfigErrorPage({ missing }: { missing: string[] }) {
  return (
    <main className="flex min-h-viewport items-start justify-center bg-subtle px-4 pt-[10vh]">
      <div className="w-full max-w-lg">
        <Wordmark />
        <Card className="mt-6 p-6">
          <h1 className="text-lg font-semibold tracking-tight text-foreground">The app isn’t set up yet</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            StudyPartner AI doesn’t know the address of its backend, so it can’t start.
          </p>
          <Callout tone="warning" className="mt-4" title="What’s missing">
            <ul className="mt-1 list-disc space-y-1 pl-5">
              <li>
                No <code className="rounded bg-muted px-1 py-0.5 text-[13px]">apiUrl</code> was found in{' '}
                <code className="rounded bg-muted px-1 py-0.5 text-[13px]">/config.json</code>
              </li>
              {missing.map((name) => (
                <li key={name}>
                  <code className="rounded bg-muted px-1 py-0.5 text-[13px]">{name}</code> was not set when the
                  site was built
                </li>
              ))}
            </ul>
          </Callout>
          <div className="mt-4 space-y-2 text-sm text-muted-foreground">
            <p>
              <strong className="font-medium text-foreground">Just want to look around?</strong> Set{' '}
              <code className="rounded bg-muted px-1 py-0.5 text-[13px]">VITE_USE_MOCK_API=true</code> in{' '}
              <code className="rounded bg-muted px-1 py-0.5 text-[13px]">frontend/.env.local</code> and restart{' '}
              <code className="rounded bg-muted px-1 py-0.5 text-[13px]">npm run dev</code> to use sample data.
            </p>
            <p>
              <strong className="font-medium text-foreground">Connecting the real backend?</strong> See{' '}
              <code className="rounded bg-muted px-1 py-0.5 text-[13px]">frontend/README.md</code>.
            </p>
          </div>
        </Card>
      </div>
    </main>
  )
}
