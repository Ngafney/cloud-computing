import type { LucideIcon } from 'lucide-react'
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/lib/cn'
import { Button } from './button'

export type MenuItem = {
  label: string
  icon?: LucideIcon
  onSelect: () => void
  /** Red text, for actions that delete things. */
  danger?: boolean
}

type MenuProps = {
  /** What the button is for, read out by screen readers: "More actions for this course". */
  label: string
  /** The button's content, usually an icon. */
  children: ReactNode
  items: MenuItem[]
  className?: string
}

function actionsIn(list: HTMLElement | null): HTMLElement[] {
  return Array.from(list?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])
}

/**
 * A small "more actions" menu: a button that opens a short list under it.
 * Arrow keys move through the list, Escape or a click elsewhere closes it,
 * and focus goes back to the button afterwards.
 */
export function Menu({ label, children, items, className }: MenuProps) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const menuId = useId()

  // Opened: start on the first action. Close when the pointer or focus goes elsewhere.
  useEffect(() => {
    if (!open) return
    actionsIn(listRef.current)[0]?.focus()
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const onFocusIn = (event: FocusEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('focusin', onFocusIn)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('focusin', onFocusIn)
    }
  }, [open])

  const close = () => {
    setOpen(false)
    buttonRef.current?.focus()
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const options = actionsIn(listRef.current)
    const current = options.indexOf(document.activeElement as HTMLElement)
    // Wraps around at both ends.
    const focusItem = (index: number) => options[(index + options.length) % options.length]?.focus()
    switch (event.key) {
      case 'Escape':
        close()
        break
      case 'ArrowDown':
        focusItem(current + 1)
        break
      case 'ArrowUp':
        focusItem(current - 1)
        break
      case 'Home':
        focusItem(0)
        break
      case 'End':
        focusItem(options.length - 1)
        break
      case 'Tab':
        setOpen(false)
        return // let focus move on
      default:
        return
    }
    event.preventDefault()
    event.stopPropagation()
  }

  return (
    <div ref={rootRef} className={cn('relative', className)}>
      <Button
        ref={buttonRef}
        variant="ghost"
        size="icon"
        className="h-9 w-9"
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((current) => !current)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' && !open) {
            event.preventDefault()
            setOpen(true)
          }
        }}
      >
        {children}
      </Button>

      {open && (
        <div
          ref={listRef}
          id={menuId}
          role="menu"
          aria-label={label}
          onKeyDown={onKeyDown}
          className="absolute right-0 top-full z-20 mt-1.5 min-w-[11rem] animate-pop-in rounded-lg border border-border bg-surface p-1 shadow-pop"
        >
          {items.map(({ label: itemLabel, icon: Icon, onSelect, danger }) => (
            <button
              key={itemLabel}
              type="button"
              role="menuitem"
              tabIndex={-1}
              onClick={() => {
                close()
                onSelect()
              }}
              className={cn(
                'flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm transition-colors',
                'focus-visible:-outline-offset-2',
                danger
                  ? 'text-danger hover:bg-danger-soft focus:bg-danger-soft'
                  : 'text-foreground hover:bg-muted focus:bg-muted',
              )}
            >
              {Icon && <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />}
              {itemLabel}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
