import { X } from 'lucide-react'
import { useEffect, useId, useRef, type MouseEvent, type ReactNode, type SyntheticEvent } from 'react'
import { cn } from '@/lib/cn'
import { Button } from './button'

type DialogProps = {
  open: boolean
  onClose: () => void
  title: string
  description?: ReactNode
  children?: ReactNode
  /** Buttons shown at the bottom, right-aligned. */
  footer?: ReactNode
  /** Set to false while saving, so Escape or a stray click can't close it. */
  dismissible?: boolean
  className?: string
}

/**
 * A modal window built on the browser's own <dialog>, which takes care of
 * keeping keyboard focus inside, closing on Escape and blocking the page behind.
 */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  dismissible = true,
  className,
}: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const descriptionId = useId()

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) {
      dialog.showModal()
      // Put the cursor where the user will most likely want it.
      dialog.querySelector<HTMLElement>('[data-autofocus]')?.focus()
    }
    if (!open && dialog.open) dialog.close()
  }, [open])

  // Clicking the dimmed area outside the panel closes the dialog.
  const onBackdropClick = (event: MouseEvent<HTMLDialogElement>) => {
    if (dismissible && event.target === ref.current) onClose()
  }

  // Escape key.
  const onCancel = (event: SyntheticEvent<HTMLDialogElement>) => {
    if (!dismissible) event.preventDefault()
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onClose={onClose}
      onCancel={onCancel}
      onClick={onBackdropClick}
      className={cn(
        'w-[calc(100vw-2rem)] max-w-md rounded-xl border border-border bg-surface p-0 text-foreground shadow-pop',
        'open:animate-pop-in',
        className,
      )}
    >
      {open && (
        <div className="p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <h2 id={titleId} className="text-base font-semibold leading-6">
              {title}
            </h2>
            <Button
              variant="ghost"
              size="icon"
              onClick={onClose}
              disabled={!dismissible}
              aria-label="Close"
              className="-mr-2 -mt-1.5"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>
          {description && (
            <div id={descriptionId} className="mt-1.5 text-sm text-muted-foreground">
              {description}
            </div>
          )}
          {children && <div className="mt-4">{children}</div>}
          {footer && <div className="mt-6 flex flex-wrap justify-end gap-2">{footer}</div>}
        </div>
      )}
    </dialog>
  )
}

type ConfirmDialogProps = {
  open: boolean
  onClose: () => void
  onConfirm: () => void
  title: string
  description: ReactNode
  confirmLabel: string
  /** Shows a spinner on the confirm button and keeps the dialog open. */
  busy?: boolean
}

/** "Are you sure?" for actions that delete things. */
export function ConfirmDialog({
  open,
  onClose,
  onConfirm,
  title,
  description,
  confirmLabel,
  busy = false,
}: ConfirmDialogProps) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      dismissible={!busy}
      title={title}
      description={description}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy} data-autofocus>
            Cancel
          </Button>
          <Button variant="danger" onClick={onConfirm} loading={busy}>
            {confirmLabel}
          </Button>
        </>
      }
    />
  )
}
