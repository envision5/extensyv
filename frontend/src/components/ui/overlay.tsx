import { forwardRef, useState, type ComponentPropsWithoutRef, type ReactNode } from 'react'
import * as TooltipPrimitive from '@radix-ui/react-tooltip'
import * as MenuPrimitive from '@radix-ui/react-dropdown-menu'
import * as DialogPrimitive from '@radix-ui/react-dialog'
import * as PopoverPrimitive from '@radix-ui/react-popover'
import { Check, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { cn } from './cn'
import { Button, type Size, type Variant } from './Button'

/* ---------------------------------------------------------------- tooltip */

export const TooltipProvider = TooltipPrimitive.Provider

const TIP = 'z-50 max-w-xs rounded-md bg-inverse px-2 py-1 text-xs text-on-inverse shadow-pop animate-fade-in'

/** Hover/focus hint. The trigger keeps its own accessible name; the tip adds detail. */
export function Tooltip({ content, children, side = 'top', align, asChild = true }: {
  content: ReactNode; children: ReactNode; side?: 'top' | 'right' | 'bottom' | 'left'; align?: 'start' | 'center' | 'end'; asChild?: boolean
}) {
  if (content == null || content === '') return <>{children}</>
  // a provider per tooltip keeps every tooltip usable on its own (tests, portals); delays match across the app
  return (
    <TooltipPrimitive.Provider delayDuration={350} skipDelayDuration={200}>
      <TooltipPrimitive.Root>
        <TooltipPrimitive.Trigger asChild={asChild}>{children}</TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content side={side} align={align} sideOffset={6} className={TIP}>
            {content}
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  )
}

/* ---------------------------------------------------------------- dropdown menu */

export const Menu = MenuPrimitive.Root
export const MenuTrigger = MenuPrimitive.Trigger
export const MenuGroup = MenuPrimitive.Group
export const MenuRadioGroup = MenuPrimitive.RadioGroup

const POP = 'z-50 rounded-lg border border-border bg-raised p-1 text-fg shadow-pop animate-fade-in'

export const MenuContent = forwardRef<HTMLDivElement, ComponentPropsWithoutRef<typeof MenuPrimitive.Content>>(
  function MenuContent({ className, sideOffset = 6, ...p }, ref) {
    return (
      <MenuPrimitive.Portal>
        <MenuPrimitive.Content ref={ref} sideOffset={sideOffset} collisionPadding={8} {...p} className={cn(POP, 'min-w-56', className)} />
      </MenuPrimitive.Portal>
    )
  },
)

const ITEM = cn(
  'relative flex h-8 cursor-default select-none items-center gap-2 rounded-md px-2 text-base text-fg outline-none',
  'data-[highlighted]:bg-hover data-[disabled]:text-faint pointer-coarse:h-11',
)

export const MenuItem = forwardRef<HTMLDivElement, ComponentPropsWithoutRef<typeof MenuPrimitive.Item> & { danger?: boolean }>(
  function MenuItem({ className, danger, ...p }, ref) {
    return <MenuPrimitive.Item ref={ref} {...p} className={cn(ITEM, danger && 'text-danger', className)} />
  },
)

export const MenuRadioItem = forwardRef<HTMLDivElement, ComponentPropsWithoutRef<typeof MenuPrimitive.RadioItem>>(
  function MenuRadioItem({ className, children, ...p }, ref) {
    return (
      <MenuPrimitive.RadioItem ref={ref} {...p} className={cn(ITEM, 'pr-8', className)}>
        {children}
        <MenuPrimitive.ItemIndicator className="absolute right-2 inline-flex">
          <Check aria-hidden className="h-4 w-4 text-fg" strokeWidth={1.75} />
        </MenuPrimitive.ItemIndicator>
      </MenuPrimitive.RadioItem>
    )
  },
)

export function MenuLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <MenuPrimitive.Label className={cn('px-2 pt-2 pb-1 text-xs font-medium text-muted', className)}>{children}</MenuPrimitive.Label>
}
export const MenuSeparator = () => <MenuPrimitive.Separator className="-mx-1 my-1 h-px bg-border" />

/* ---------------------------------------------------------------- dialog */

const SCRIM = 'fixed inset-0 z-40 bg-[var(--scrim)] animate-fade-in'

/** A modal dialog: focus is trapped and returns to the opener; Escape and the scrim close it. */
export function Dialog({ open, onClose, title, description, children, footer, size = 'md', initialFocus }: {
  open: boolean; onClose: () => void; title: ReactNode; description?: ReactNode; children?: ReactNode; footer?: ReactNode
  size?: 'sm' | 'md' | 'lg'; initialFocus?: () => HTMLElement | null
}) {
  const { t } = useTranslation()
  return (
    <DialogPrimitive.Root open={open} onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className={SCRIM} />
        <DialogPrimitive.Content
          onOpenAutoFocus={initialFocus ? (e) => { const el = initialFocus(); if (el) { e.preventDefault(); el.focus() } } : undefined}
          className={cn(
            // A column with a ceiling: the body scrolls, the header and footer stay put. Without the ceiling a tall
            // dialog (a poll, a signature request, a course) puts its primary button below the viewport while the
            // page behind it is scroll-locked, so the action cannot be reached at all on a laptop.
            'fixed top-[12vh] left-1/2 z-50 flex max-h-[calc(100vh-16vh)] w-[calc(100vw-24px)] -translate-x-1/2 flex-col rounded-xl border border-border bg-raised text-fg shadow-pop animate-fade-in',
            size === 'sm' ? 'max-w-sm' : size === 'lg' ? 'max-w-2xl' : 'max-w-lg',
          )}
        >
          <div className="flex shrink-0 items-start justify-between gap-4 px-5 pt-4">
            <div className="min-w-0">
              <DialogPrimitive.Title className="text-md font-semibold">{title}</DialogPrimitive.Title>
              {description
                ? <DialogPrimitive.Description className="mt-1 text-base text-muted">{description}</DialogPrimitive.Description>
                : <DialogPrimitive.Description className="sr-only">{typeof title === 'string' ? title : 'Dialog'}</DialogPrimitive.Description>}
            </div>
            <DialogPrimitive.Close className="-mr-2 inline-flex h-7 w-7 items-center justify-center rounded-md text-muted hover:bg-hover hover:text-fg" aria-label={t('common.close')}>
              <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
            </DialogPrimitive.Close>
          </div>
          <div className="min-h-0 overflow-y-auto px-5 pt-3 pb-5 text-base">{children}</div>
          {footer && <div className="flex shrink-0 flex-wrap justify-end gap-2 rounded-b-xl border-t border-border bg-subtle/60 px-5 py-3">{footer}</div>}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

/** A button that asks before it acts (destructive or hard-to-reverse actions). */
export function ConfirmButton({ title, body, confirmLabel, onConfirm, children, variant = 'secondary', size = 'md', disabled, ...p }: {
  title: ReactNode; body?: ReactNode; confirmLabel: string; onConfirm: () => void; children: ReactNode
  variant?: Variant; size?: Size; disabled?: boolean; 'data-testid'?: string
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button {...p} variant={variant} size={size} disabled={disabled} onClick={() => setOpen(true)}>{children}</Button>
      <Dialog
        open={open} onClose={() => setOpen(false)} title={title} size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)} autoFocus>{t('common.cancel')}</Button>
            <Button variant={variant === 'danger' ? 'danger' : 'primary'} onClick={() => { setOpen(false); onConfirm() }}>{confirmLabel}</Button>
          </>
        }
      >
        {body && <p className="text-muted">{body}</p>}
      </Dialog>
    </>
  )
}

/* ---------------------------------------------------------------- sheet (side drawer) */

export function Sheet({ open, onClose, title, side = 'right', children, className }: {
  open: boolean; onClose: () => void; title: ReactNode; side?: 'left' | 'right'; children: ReactNode; className?: string
}) {
  const { t } = useTranslation()
  return (
    <DialogPrimitive.Root open={open} onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className={SCRIM} />
        <DialogPrimitive.Content
          className={cn(
            'fixed inset-y-0 z-50 flex w-[min(360px,calc(100vw-40px))] flex-col border-border bg-panel shadow-pop animate-fade-in',
            side === 'right' ? 'right-0 border-l' : 'left-0 border-r', className,
          )}
        >
          <div className="flex h-12 shrink-0 items-center justify-between border-b border-border px-4">
            <DialogPrimitive.Title className="text-base font-semibold">{title}</DialogPrimitive.Title>
            <DialogPrimitive.Description className="sr-only">{typeof title === 'string' ? title : 'Panel'}</DialogPrimitive.Description>
            <DialogPrimitive.Close className="-mr-2 inline-flex h-8 w-8 items-center justify-center rounded-md text-muted hover:bg-hover hover:text-fg" aria-label={t('common.close')}>
              <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
            </DialogPrimitive.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

/* ---------------------------------------------------------------- popover */

export const Popover = PopoverPrimitive.Root
export const PopoverTrigger = PopoverPrimitive.Trigger
export const PopoverContent = forwardRef<HTMLDivElement, ComponentPropsWithoutRef<typeof PopoverPrimitive.Content>>(
  function PopoverContent({ className, sideOffset = 6, ...p }, ref) {
    return (
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content ref={ref} sideOffset={sideOffset} collisionPadding={8} {...p} className={cn(POP, 'p-3', className)} />
      </PopoverPrimitive.Portal>
    )
  },
)
