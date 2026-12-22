import { AlertCircle, CheckCircle2, FileText, LoaderCircle, Mail, Paperclip, RotateCcw, Truck, X } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { api, ApiError, type PickupEmailDraft, type PickupResult } from '../../api'
import { attachmentProblem, carrierLabel, formatBytes, packageTitle, type Package } from '../../checklist/model'
import { useDialogFocus } from '../../hooks/useDialogFocus'
import { Button } from '../ui/button'
import { Input } from '../ui/input'

type Props = {
  pkg: Package
  onClose: () => void
  /** Called once the pickup is recorded (whatever happened to the e-mail). */
  onPickedUp: (result: PickupResult) => void
}

/**
 * Confirm pickup: records that the carrier collected the package and, optionally, e-mails the client
 * from the shipping mailbox with the package details and attachments.
 */
export function PickupEmailDialog({ pkg, onClose, onPickedUp }: Props) {
  const titleId = useId()
  const [draft, setDraft] = useState<PickupEmailDraft | null>(null)
  const [loadError, setLoadError] = useState('')
  const [to, setTo] = useState('')
  const [subject, setSubject] = useState('')
  const [note, setNote] = useState('')
  const [attachPackingList, setAttachPackingList] = useState(true)
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState<'send' | 'skip' | null>(null)
  const [error, setError] = useState('')
  // After a failed send the pickup is already recorded: the dialog switches to "retry".
  const [failed, setFailed] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const dialogRef = useDialogFocus<HTMLFormElement>(onClose, busy !== null)

  useEffect(() => {
    let active = true
    api.pickupEmailDraft(pkg.id)
      .then(result => {
        if (!active) return
        setDraft(result)
        setTo(result.to.join(', '))
        setSubject(result.subject)
        setAttachPackingList(Boolean(result.packing_list))
      })
      .catch(err => { if (active) setLoadError(err instanceof Error ? err.message : 'The e-mail draft could not be loaded.') })
    return () => { active = false }
  }, [pkg.id])

  const fileProblem = draft ? attachmentProblem(files, draft.limits, attachPackingList && draft.packing_list ? 1 : 0) : null
  const canEmail = Boolean(draft?.configured)

  const addFiles = (list: FileList | null) => {
    if (!list) return
    // Copy now: the FileList is live and empties when the input is reset below.
    const picked = Array.from(list)
    setFiles(current => {
      const names = new Set(current.map(file => `${file.name}:${file.size}`))
      return [...current, ...picked.filter(file => !names.has(`${file.name}:${file.size}`))]
    })
    if (fileInput.current) fileInput.current.value = ''
  }

  const emailInput = () => ({ to, subject, note, attach_packing_list: attachPackingList && Boolean(draft?.packing_list), files })

  const run = async (mode: 'send' | 'skip') => {
    setError('')
    if (mode === 'send') {
      if (!to.trim()) { setError('Add at least one recipient, or confirm the pickup without e-mail.'); return }
      if (fileProblem) { setError(fileProblem); return }
    }
    setBusy(mode)
    try {
      const result = failed !== null
        ? await api.resendPickupEmail(pkg.id, emailInput())
        : await api.confirmPickup(pkg.id, { ...emailInput(), send_email: mode === 'send' })
      if (failed === null) onPickedUp(result)
      if (result.email.status === 'failed') {
        setFailed(result.email.error ?? 'The e-mail could not be sent.')
        setBusy(null)
        return
      }
      onClose()
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : 'The pickup could not be saved. Try again.')
      setBusy(null)
    }
  }

  const submit = (event: FormEvent) => { event.preventDefault(); run('send') }
  const title = packageTitle(pkg)

  return createPortal(
    <div className="modal-layer" role="dialog" aria-modal="true" aria-labelledby={titleId}>
      <button className="modal-backdrop" tabIndex={-1} aria-hidden="true" disabled={busy !== null} onClick={onClose} aria-label="Close" />
      <form ref={dialogRef} className="catalog-form client-form pickup-form" onSubmit={submit} noValidate>
        <header>
          <div>
            <span className="eyebrow">CHECKLIST / PICKUP</span>
            <h2 id={titleId}>{failed !== null ? 'Pickup recorded' : 'Confirm pickup'}</h2>
            <p className="pickup-form__package"><b>{title}</b> · {pkg.customer} · {carrierLabel(pkg.carrier)}</p>
          </div>
          <button type="button" disabled={busy !== null} className="icon-button" aria-label="Close" onClick={onClose}><X /></button>
        </header>

        {!draft && !loadError && <div className="pickup-form__state" role="status"><LoaderCircle className="spin" size={18} aria-hidden="true" /> Preparing the e-mail…</div>}
        {loadError && (
          <div className="pickup-form__body">
            <p className="pickup-notice pickup-notice--warn" role="alert"><AlertCircle size={16} aria-hidden="true" />{loadError} You can still confirm the pickup without e-mail.</p>
          </div>
        )}

        {draft && (
          <div className="pickup-form__body">
            {failed !== null && (
              <p className="pickup-notice pickup-notice--error" role="alert">
                <AlertCircle size={16} aria-hidden="true" />
                <span><b>The package is marked as picked up, but the e-mail was not sent.</b> {failed}</span>
              </p>
            )}
            {!canEmail && (
              <p className="pickup-notice pickup-notice--warn">
                <AlertCircle size={16} aria-hidden="true" />
                <span>E-mail is not set up on the server (SMTP_USER and SMTP_PASSWORD), so only the pickup can be recorded.</span>
              </p>
            )}
            {canEmail && (
              <>
                <p className="pickup-form__from"><Mail size={15} aria-hidden="true" /> From <b>{draft.sender}</b></p>
                <label className="pickup-field">
                  <span>To</span>
                  <Input value={to} onChange={event => setTo(event.target.value)} placeholder="client@example.com" aria-describedby={`${titleId}-to-hint`} autoComplete="off" />
                  <small id={`${titleId}-to-hint`} className={draft.to.length ? undefined : 'pickup-field__warn'}>
                    {draft.to.length
                      ? 'From Clients. Separate several addresses with commas.'
                      : draft.client_found
                        ? `${draft.client} has no e-mail in Clients. Type the address, or confirm without e-mail.`
                        : `${draft.client} is not in Clients. Type the address, or confirm without e-mail.`}
                  </small>
                </label>
                <label className="pickup-field">
                  <span>Subject</span>
                  <Input value={subject} onChange={event => setSubject(event.target.value)} maxLength={200} />
                </label>
                <details className="pickup-preview">
                  <summary>Preview e-mail</summary>
                  {/* sandbox="" : the preview can show HTML but never run scripts or open links. */}
                  <iframe title={`E-mail preview for ${draft.client}`} sandbox="" srcDoc={draft.preview_html} className="pickup-preview__frame" />
                  <p className="pickup-field__hint pickup-preview__note">Your message (if any) is added above "When it arrives". Pickup date shown as today.</p>
                </details>
                <label className="pickup-field">
                  <span>Message (optional)</span>
                  <textarea rows={2} value={note} maxLength={2000} onChange={event => setNote(event.target.value)} placeholder="Added after the package details" />
                </label>
                <fieldset className="pickup-attachments">
                  <legend>Attachments</legend>
                  {draft.packing_list
                    ? <label className="pickup-check"><input type="checkbox" checked={attachPackingList} onChange={event => setAttachPackingList(event.target.checked)} /><FileText size={15} aria-hidden="true" /> Packing list ({draft.packing_list.filename})</label>
                    : <p className="pickup-field__hint">No saved packing list for this order.</p>}
                  {files.length > 0 && (
                    <ul className="pickup-files">
                      {files.map((file, index) => (
                        <li key={`${file.name}-${index}`}>
                          <Paperclip size={14} aria-hidden="true" /><span>{file.name}</span><small>{formatBytes(file.size)}</small>
                          <button type="button" className="icon-button" aria-label={`Remove ${file.name}`} onClick={() => setFiles(current => current.filter((_, i) => i !== index))}><X size={14} /></button>
                        </li>
                      ))}
                    </ul>
                  )}
                  <input ref={fileInput} id={`${titleId}-files`} type="file" multiple className="sr-only" accept={draft.limits.extensions.join(',')} onChange={event => addFiles(event.target.files)} />
                  <Button type="button" variant="secondary" className="pickup-add-file" onClick={() => fileInput.current?.click()}><Paperclip size={15} aria-hidden="true" /> Add files</Button>
                  <small className="pickup-field__hint">PDF, images, Excel, Word, CSV or text · up to {formatBytes(draft.limits.max_bytes)} in total.</small>
                  {fileProblem && <p className="pickup-field__warn" role="alert">{fileProblem}</p>}
                </fieldset>
                {failed === null && <p className="pickup-field__hint"><RotateCcw size={13} aria-hidden="true" /> A pickup can be undone for a few seconds only when no e-mail is sent.</p>}
              </>
            )}
          </div>
        )}

        {error && <p role="alert" className="form-error pickup-form__error">{error}</p>}
        <footer>
          {failed !== null ? (
            <>
              <Button type="button" className="button button--ghost" disabled={busy !== null} onClick={onClose}>Close</Button>
              <Button type="submit" className="button button--accent" disabled={busy !== null || !canEmail}>
                {busy ? <LoaderCircle className="spin" size={16} /> : <Mail size={16} />}{busy ? 'Sending…' : 'Try sending again'}
              </Button>
            </>
          ) : (
            <>
              <Button type="button" className="button button--ghost" disabled={busy !== null} onClick={onClose}>Cancel</Button>
              <Button type="button" className="button button--ghost" disabled={busy !== null || (!draft && !loadError)} onClick={() => run('skip')}>
                {busy === 'skip' ? <LoaderCircle className="spin" size={16} /> : <Truck size={16} />}Confirm without e-mail
              </Button>
              {canEmail && (
                <Button type="submit" className="button button--accent" disabled={busy !== null}>
                  {busy === 'send' ? <LoaderCircle className="spin" size={16} /> : <CheckCircle2 size={16} />}{busy === 'send' ? 'Sending…' : 'Confirm & send e-mail'}
                </Button>
              )}
            </>
          )}
        </footer>
      </form>
    </div>, document.body,
  )
}
