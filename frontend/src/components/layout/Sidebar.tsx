import { Clock, Home, Library, LogOut, PanelLeftClose, PanelLeftOpen, Plus, Settings } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { Link, NavLink } from 'react-router-dom'
import { useCourses } from '@/api/queries'
import { useAuth } from '@/auth/AuthContext'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { ThemeToggle } from './ThemeToggle'
import { Wordmark } from './Wordmark'

const NAV: { to: string; label: string; icon: LucideIcon; end?: boolean }[] = [
  { to: '/', label: 'Home', icon: Home, end: true },
  { to: '/courses', label: 'My Courses', icon: Library },
  { to: '/recent', label: 'Recent Lectures', icon: Clock },
  { to: '/settings', label: 'Settings', icon: Settings },
]

const MAX_COURSES_SHOWN = 8

type SidebarProps = {
  /** Icons only (desktop). */
  collapsed?: boolean
  onToggleCollapsed?: () => void
  /** Called after a link is chosen, so the mobile drawer can close. */
  onNavigate?: () => void
}

export function Sidebar({ collapsed = false, onToggleCollapsed, onNavigate }: SidebarProps) {
  const { user, signOut } = useAuth()
  const courses = useCourses()

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      'flex h-9 items-center gap-3 rounded-md px-2.5 text-sm font-medium transition-colors',
      collapsed && 'justify-center px-0',
      isActive ? 'bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/70 hover:text-foreground',
    )

  return (
    <div className="flex h-full flex-col bg-subtle">
      <div className={cn('flex h-14 shrink-0 items-center px-4', collapsed && 'justify-center px-0')}>
        <Link to="/" onClick={onNavigate} className="rounded-md" aria-label="StudyPartner AI home">
          <Wordmark compact={collapsed} />
        </Link>
      </div>

      <nav aria-label="Main" className="flex-1 overflow-y-auto px-2.5 pb-4 scrollbar-thin">
        <ul className="space-y-0.5">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <li key={to}>
              <NavLink
                to={to}
                end={end}
                onClick={onNavigate}
                className={linkClass}
                title={collapsed ? label : undefined}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className={cn(collapsed && 'sr-only')}>{label}</span>
              </NavLink>
            </li>
          ))}
        </ul>

        {!collapsed && (
          <div className="mt-6">
            <div className="flex items-center justify-between px-2.5">
              <h2 className="text-xs font-medium uppercase tracking-wide text-subtle-foreground">Courses</h2>
              <Link
                to="/courses?new=1"
                onClick={onNavigate}
                aria-label="Create a course"
                title="Create a course"
                className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
            <ul className="mt-1.5 space-y-0.5">
              {courses.isLoading &&
                [0, 1].map((i) => (
                  <li key={i} className="px-2.5 py-2">
                    <Skeleton className="h-3.5 w-4/5" />
                  </li>
                ))}
              {courses.data?.slice(0, MAX_COURSES_SHOWN).map((course) => (
                <li key={course.course_id}>
                  <NavLink
                    to={`/courses/${course.course_id}`}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        'block truncate rounded-md px-2.5 py-1.5 text-sm transition-colors',
                        isActive
                          ? 'bg-muted font-medium text-foreground'
                          : 'text-muted-foreground hover:bg-muted/70 hover:text-foreground',
                      )
                    }
                  >
                    {course.name}
                  </NavLink>
                </li>
              ))}
              {courses.data && courses.data.length === 0 && (
                <li className="px-2.5 py-1.5 text-[13px] text-subtle-foreground">No courses yet</li>
              )}
              {courses.data && courses.data.length > MAX_COURSES_SHOWN && (
                <li>
                  <Link
                    to="/courses"
                    onClick={onNavigate}
                    className="block rounded-md px-2.5 py-1.5 text-[13px] text-muted-foreground hover:text-foreground"
                  >
                    View all {courses.data.length} courses
                  </Link>
                </li>
              )}
            </ul>
          </div>
        )}
      </nav>

      <div className={cn('shrink-0 border-t border-border p-2.5', collapsed && 'px-0')}>
        {!collapsed && user && (
          <p className="truncate px-2 pb-2 text-[13px] text-muted-foreground" title={user.email}>
            {user.email}
          </p>
        )}
        <div className={cn('flex items-center gap-1', collapsed && 'flex-col')}>
          <ThemeToggle />
          <Button
            variant="ghost"
            size="icon"
            onClick={signOut}
            aria-label="Sign out"
            title="Sign out"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
          </Button>
          {onToggleCollapsed && (
            <Button
              variant="ghost"
              size="icon"
              onClick={onToggleCollapsed}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              className={cn(!collapsed && 'ml-auto')}
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
              ) : (
                <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
              )}
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
