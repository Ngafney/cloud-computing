import { Home, Library, LogOut, PanelLeftClose, PanelLeftOpen, Plus, Settings } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { Link, NavLink, useMatch } from 'react-router-dom'
import { useCourses, useLecture } from '@/api/queries'
import { useAuth } from '@/auth/AuthContext'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { coursePath } from '@/lib/routes'
import { ThemeToggle } from './ThemeToggle'
import { Wordmark } from './Wordmark'

const MAX_COURSES_SHOWN = 8

type SidebarProps = {
  /** Icons only (desktop). */
  collapsed?: boolean
  onToggleCollapsed?: () => void
  /** Called after a link is chosen, so the mobile drawer can close. */
  onNavigate?: () => void
}

/**
 * The course the current page belongs to: the course in the address, or the
 * course of the lecture that is open. It is highlighted in the list, so it is
 * always clear where you are.
 */
function useCurrentCourseId(): string | undefined {
  const courseMatch = useMatch('/courses/:courseId/*')
  const lectureMatch = useMatch('/lectures/:lectureId/*')
  // Reads the same cached lecture as the lecture page: no extra request.
  const lecture = useLecture(lectureMatch?.params.lectureId)
  return courseMatch?.params.courseId ?? lecture.data?.course_id
}

export function Sidebar({ collapsed = false, onToggleCollapsed, onNavigate }: SidebarProps) {
  const { user, signOut } = useAuth()
  const courses = useCourses()
  const currentCourseId = useCurrentCourseId()

  const rowClass = (isActive: boolean) =>
    cn(
      'flex h-9 items-center gap-3 rounded-md px-2.5 text-sm font-medium transition-colors',
      collapsed && 'justify-center px-0',
      isActive ? 'bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/70 hover:text-foreground',
    )

  const item = (to: string, label: string, Icon: LucideIcon, active?: boolean) => (
    <NavLink
      to={to}
      end
      onClick={onNavigate}
      // "active" overrides the address match: Courses stays lit while a course or lecture is open (icons-only mode).
      className={({ isActive }) => rowClass(active ?? isActive)}
      title={collapsed ? label : undefined}
    >
      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
      <span className={cn(collapsed && 'sr-only')}>{label}</span>
    </NavLink>
  )

  return (
    <div className="flex h-full flex-col bg-subtle">
      <div className={cn('flex h-14 shrink-0 items-center px-4', collapsed && 'justify-center px-0')}>
        <Link to="/" onClick={onNavigate} className="rounded-md" aria-label="StudyPartner AI home">
          <Wordmark compact={collapsed} />
        </Link>
      </div>

      <nav aria-label="Main" className="flex min-h-0 flex-1 flex-col px-2.5 pb-2.5">
        <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto scrollbar-thin">
          <li>{item('/', 'Home', Home)}</li>
          <li>
            {/* With the list hidden (icons only), the Courses icon stands in for the open course. */}
            {item('/courses', 'Courses', Library, collapsed && currentCourseId ? true : undefined)}

            {!collapsed && (
              <ul className="mb-1 ml-[1.1rem] mt-0.5 space-y-0.5 border-l border-border pl-2" aria-label="Your courses">
                {courses.isLoading &&
                  [0, 1].map((i) => (
                    <li key={i} className="px-2.5 py-2">
                      <Skeleton className="h-3.5 w-4/5" />
                    </li>
                  ))}
                {courses.data?.slice(0, MAX_COURSES_SHOWN).map((course) => {
                  const current = course.course_id === currentCourseId
                  return (
                    <li key={course.course_id}>
                      <Link
                        to={coursePath(course.course_id)}
                        onClick={onNavigate}
                        aria-current={current ? 'true' : undefined}
                        title={course.name}
                        className={cn(
                          'block truncate rounded-md px-2.5 py-1.5 text-[13px] transition-colors',
                          current
                            ? 'bg-muted font-medium text-foreground'
                            : 'text-muted-foreground hover:bg-muted/70 hover:text-foreground',
                        )}
                      >
                        {course.name}
                      </Link>
                    </li>
                  )
                })}
                {courses.data && courses.data.length > MAX_COURSES_SHOWN && (
                  <li>
                    <Link
                      to="/courses"
                      onClick={onNavigate}
                      className="block rounded-md px-2.5 py-1.5 text-[13px] text-muted-foreground hover:text-foreground"
                    >
                      All {courses.data.length} courses
                    </Link>
                  </li>
                )}
                {courses.data && (
                  <li>
                    <Link
                      to="/courses?new=1"
                      onClick={onNavigate}
                      className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[13px] text-subtle-foreground transition-colors hover:bg-muted/70 hover:text-foreground"
                    >
                      <Plus className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      New course
                    </Link>
                  </li>
                )}
              </ul>
            )}
          </li>
        </ul>

        <div className="shrink-0 pt-2">{item('/settings', 'Settings', Settings)}</div>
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
