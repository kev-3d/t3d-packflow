import { Button } from './ui/button'
import { AlertTriangle, LoaderCircle, LogOut, Save, X } from 'lucide-react'
import { createPortal } from 'react-dom'
import { useDialogFocus } from '../hooks/useDialogFocus'

interface Props {
  orderNumber: string
  client: string
  /** Save & Finish needs a complete packing plan; otherwise the user can only stay or leave. */
  canSave: boolean
  /** The order was saved before: the button and text say Save & Update. */
  updating?: boolean
  busy: boolean
  error: string
  onStay: () => void
  onLeave: () => void
  onSaveAndFinish: () => void
}

/** Shown when the user leaves a purchase order whose packing plan was not saved with Save & Finish. */
export function UnsavedOrderDialog({ orderNumber, client, canSave, updating = false, busy, error, onStay, onLeave, onSaveAndFinish }: Props) {
  const dialogRef = useDialogFocus(onStay, busy)
  return createPortal(
    <div className="modal-layer" role="alertdialog" aria-modal="true" aria-labelledby="unsaved-order-title" aria-describedby="unsaved-order-description">
      <button className="modal-backdrop" tabIndex={-1} aria-hidden="true" disabled={busy} onClick={onStay} aria-label="Stay on this order" />
      <section className="upload-modal delete-orders-dialog" ref={dialogRef}>
        <header>
          <div><span className="eyebrow">PURCHASE ORDER · {orderNumber}</span><h2 id="unsaved-order-title">Leave without saving?</h2></div>
          <button className="icon-button" disabled={busy} onClick={onStay} aria-label="Stay on this order"><X size={20} /></button>
        </header>
        <div className="delete-orders-body">
          <AlertTriangle size={28} />
          <p id="unsaved-order-description">
            You are leaving purchase order {orderNumber}{client ? ` for ${client}` : ''} without saving it.
            {updating
              ? 'Until you press Save & Update, your changes are not sent to the packing team.'
              : 'Until you press Save & Finish, the packing plan is not sent to the packing team or added to the Export list.'}
            {canSave
              ? ` Do you want to continue anyway, or ${updating ? 'save and update' : 'save and finish'} first?`
              : ` The packing plan is not complete yet, so it cannot be saved${updating ? '' : ' and finished'}. Do you want to continue anyway?`}
          </p>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <footer>
          <Button className="button button--ghost" disabled={busy} onClick={onLeave}><LogOut size={16} /> Continue without saving</Button>
          <Button className="button button--accent" disabled={busy || !canSave} onClick={onSaveAndFinish}>
            {busy ? <LoaderCircle className="spin" size={16} /> : <Save size={16} />}{busy ? 'Saving…' : updating ? 'Save & Update' : 'Save & Finish'}
          </Button>
        </footer>
      </section>
    </div>, document.body,
  )
}
