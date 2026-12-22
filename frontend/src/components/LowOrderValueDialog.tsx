import { AlertTriangle, ArrowRight, LoaderCircle, Trash2 } from 'lucide-react'
import { createPortal } from 'react-dom'
import { useDialogFocus } from '../hooks/useDialogFocus'
import { formatEur, MIN_ORDER_VALUE_EUR } from '../orderValue'
import { Button } from './ui/button'

interface Props {
  total: number
  orderNumber?: string
  /** True when the order was already extracted and saved (PDF/email): discarding deletes it. */
  alreadySaved: boolean
  busy: boolean
  error: string
  onContinue: () => void
  onDiscard: () => void
  /** Escape: the non-destructive choice (back to the form, or keep the extracted order). */
  onDismiss: () => void
}

/** Centered confirmation shown when a new purchase order is worth less than the EUR minimum. */
export function LowOrderValueDialog({ total, orderNumber, alreadySaved, busy, error, onContinue, onDiscard, onDismiss }: Props) {
  const dialogRef = useDialogFocus<HTMLElement>(onDismiss, busy)
  const po = orderNumber ? `Purchase order ${orderNumber}` : 'This purchase order'
  return createPortal(
    <div className="modal-layer low-value-layer" role="alertdialog" aria-modal="true" aria-labelledby="low-value-title" aria-describedby="low-value-description">
      <div className="modal-backdrop" aria-hidden="true" />
      <section className="upload-modal delete-orders-dialog low-value-dialog" ref={dialogRef}>
        <header><div><span className="eyebrow">ORDER VALUE CHECK</span><h2 id="low-value-title">Order value below {formatEur(MIN_ORDER_VALUE_EUR)}</h2></div></header>
        <div className="delete-orders-body">
          <AlertTriangle size={28} />
          <div id="low-value-description">
            <p>{po} totals <strong>{formatEur(total)}</strong>, which is below the minimum order value of {formatEur(MIN_ORDER_VALUE_EUR)}.</p>
            <p>{alreadySaved
              ? 'Do you want to continue with this order, or discard it? Discarding deletes the extracted order.'
              : 'Do you want to continue creating this order, or abandon it?'}</p>
          </div>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <footer>
          <Button className="button button--danger-ghost" disabled={busy} onClick={onDiscard}>
            {busy ? <LoaderCircle className="spin" size={16} /> : <Trash2 size={16} />}{alreadySaved ? 'Discard order' : 'Abandon order'}
          </Button>
          <Button className="button button--accent" disabled={busy} onClick={onContinue}>
            Continue anyway <ArrowRight size={16} />
          </Button>
        </footer>
      </section>
    </div>, document.body,
  )
}
