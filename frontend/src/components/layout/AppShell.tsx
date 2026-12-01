import { FlaskConical, Menu, X } from 'lucide-react'
import { Suspense, useCallback, useEffect, useRef, useState, type MouseEvent } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/primitives'
import { USE_MOCK_API } from '@/config'
import { cn } from '@/lib/cn'
import { Sidebar } from './Sidebar'
import { ThemeToggle } from './ThemeToggle'
import { Wordmark } from './Wordmark'

const COLLAPSED_KEY = 'studypartner.sidebarCollapsed'

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(COLLAPSED_KEY) === '1'
  } catch {
    return false
  }
}

/** The frame around every signed-in page: sidebar on desktop, drawer on phones. */
export function AppShell() {
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const drawerRef = useRef<HTMLDialogElement>(null)
  const mainRef = useRef<HTMLElement>(null)
  const location = useLocation()

  const toggleCollapsed = useCallback(() => {
    setCollapsed((current) => {
      const next = !current
      try {
        localStorage.setItem(COLLAPSED_KEY, next ? '1' : '0')
      } catch {
        // Not remembered: fine.
      }
      return next
    })
  }, [])

  useEffect(() => {
    const drawer = drawerRef.current
    if (!drawer) return
    if (drawerOpen && !drawer.open) drawer.showModal()
    if (!drawerOpen && drawer.open) drawer.close()
  }, [drawerOpen])

  // Start each page at the top.
  useEffect(() => {
    mainRef.current?.scrollTo({ top: 0 })
  }, [location.pathname])

  const closeDrawer = useCallback(() => setDrawerOpen(false), [])

  // The drawer is for small screens only: close it if the window grows.
  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 1024px)')
    const onChange = () => {
      if (desktop.matches) setDrawerOpen(false)
    }
    desktop.addEventListener('change', onChange)
    return () => desktop.removeEventListener('change', onChange)
  }, [])

  const onDrawerClick = (event: MouseEvent<HTMLDialogElement>) => {
    if (event.target === drawerRef.current) closeDrawer()
  }

  return (
    // "relative" on the frame and on <main> matters: visually hidden helper text
    // (screen-reader labels, the accessible copy of each formula) is absolutely
    // positioned, and would otherwise escape the scroll areas and make the
    // whole page scrollable.
    <div className="relative flex h-viewport overflow-hidden bg-background">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:shadow-pop"
      >
        Skip to content
      </a>

      {/* Desktop sidebar */}
      <aside
        className={cn(
          'hidden shrink-0 border-r border-border transition-[width] duration-150 lg:block',
          collapsed ? 'w-14' : 'w-60',
        )}
      >
        <Sidebar collapsed={collapsed} onToggleCollapsed={toggleCollapsed} />
      </aside>

      {/* Mobile drawer */}
      <dialog
        ref={drawerRef}
        aria-label="Navigation"
        onClose={closeDrawer}
        onClick={onDrawerClick}
        className="m-0 h-viewport max-h-none w-72 max-w-[85vw] border-r border-border bg-subtle p-0 text-foreground open:animate-slide-in-left lg:hidden"
      >
        {drawerOpen && (
          <>
            <Sidebar onNavigate={closeDrawer} />
            <Button
              variant="ghost"
              size="icon"
              onClick={closeDrawer}
              aria-label="Close navigation"
              className="absolute right-2 top-3"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          </>
        )}
      </dialog>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile top bar */}
        <header className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-background px-3 lg:hidden">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setDrawerOpen(true)}
            aria-label="Open navigation"
            aria-expanded={drawerOpen}
          >
            <Menu className="h-5 w-5" aria-hidden="true" />
          </Button>
          <Link to="/" className="rounded-md" aria-label="StudyPartner AI home">
            <Wordmark />
          </Link>
          <ThemeToggle className="ml-auto" />
        </header>

        {USE_MOCK_API && (
          <div
            role="note"
            className="flex shrink-0 items-center justify-center gap-2 border-b border-warning/20 bg-warning-soft px-3 py-1.5 text-center text-xs text-foreground"
          >
            <FlaskConical className="h-3.5 w-3.5 shrink-0 text-warning" aria-hidden="true" />
            <span>
              <strong className="font-semibold">Sample data.</strong> Demo mode: nothing is saved or sent to
              AWS, and no AI is called.
            </span>
          </div>
        )}

        <main
          ref={mainRef}
          id="main-content"
          tabIndex={-1}
          className="relative min-h-0 flex-1 overflow-y-auto focus:outline-none"
        >
          <Suspense
            fallback={
              <div className="flex h-full min-h-[40vh] items-center justify-center">
                <Spinner label="Loading…" />
              </div>
            }
          >
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  )
}
