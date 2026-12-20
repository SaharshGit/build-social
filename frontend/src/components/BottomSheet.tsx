// A panel that slides up from the bottom of the screen with a few actions, the usual phone pattern for "more"
// menus (⋯). Tapping outside it, Esc, or Cancel closes it. It's drawn into <body> so no parent can clip it.
import { useEffect } from 'react'
import { createPortal } from 'react-dom'

type SheetProps = {
  open: boolean
  onClose: () => void
  title?: string
  subtitle?: string
  children: React.ReactNode
}

export function BottomSheet({ open, onClose, title, subtitle, children }: SheetProps) {
  useEffect(() => {
    if (!open) return
    // Capture phase + stopPropagation: Esc closes only this sheet, not the menu drawer underneath it.
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose() } }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open, onClose])

  if (!open) return null
  return createPortal(
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="sheet-handle" />
        {(title || subtitle) && (
          <div className="sheet-head">
            {title && <div className="sheet-title">{title}</div>}
            {subtitle && <div className="sheet-sub">{subtitle}</div>}
          </div>
        )}
        {children}
        <button className="sheet-item sheet-cancel" onClick={onClose}>Cancel</button>
      </div>
    </div>,
    document.body,
  )
}

type ItemProps = {
  onClick: () => void
  children: React.ReactNode
  note?: string
  danger?: boolean
  disabled?: boolean
}

/** One action in a sheet, with an optional line explaining what it does. */
export function SheetItem({ onClick, children, note, danger, disabled }: ItemProps) {
  return (
    <button className={`sheet-item${danger ? ' danger' : ''}`} onClick={onClick} disabled={disabled}>
      <span className="sheet-item-label">{children}</span>
      {note && <span className="sheet-item-note">{note}</span>}
    </button>
  )
}
