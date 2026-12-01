import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'

type Props = { children: ReactNode }
type State = { failed: boolean }

/**
 * Catches unexpected crashes anywhere in the app and shows a way out instead
 * of a blank page. (This also covers a page failing to download after a new
 * version of the site has been published: reloading fixes it.)
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false }

  static getDerivedStateFromError(): State {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Log the technical details only. Never log lecture content or user data here.
    console.error('Unexpected error:', error.message, info.componentStack)
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main className="flex min-h-viewport items-center justify-center bg-background px-6">
        <div className="max-w-sm text-center">
          <h1 className="text-lg font-semibold text-foreground">Something went wrong</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            The page hit an unexpected problem. Reloading usually fixes it. Your courses and lectures are
            safe.
          </p>
          <Button className="mt-5" onClick={() => window.location.reload()}>
            Reload the page
          </Button>
        </div>
      </main>
    )
  }
}
