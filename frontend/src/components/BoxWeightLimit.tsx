import { useState, type FormEvent } from 'react'
import { api } from '../api'

type Props = { value: number | null; canEdit: boolean; onSaved: (value: number | null) => void }

/** The weight limit shared by every box: a box holds the lower of this and its own maximum. */
export function BoxWeightLimit({ value, canEdit, onSaved }: Props) {
  const [text, setText] = useState(value === null ? '' : String(value))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const next = text.trim() === '' ? null : Number(text)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true); setError('')
    try {
      onSaved((await api.updateBoxSettings({ max_parcel_kg: next })).max_parcel_kg)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The limit could not be saved.')
    } finally { setBusy(false) }
  }

  return (
    <form className="box-weight-limit" onSubmit={submit}>
      <label htmlFor="box-weight-limit"><b>General weight limit per box</b><small>Applies to every box, even if its own max. weight is higher. Leave blank to use only each box's max. weight.</small></label>
      {canEdit
        ? <div><input id="box-weight-limit" className="box-cell-input" type="number" min="0.01" max="1000" step="0.01" placeholder="No limit" value={text} disabled={busy} onChange={event => setText(event.target.value)} /> kg
          <button type="submit" className="button button--accent button--small" disabled={busy || next === value}>{busy ? 'Saving…' : 'Save limit'}</button></div>
        : <strong>{value === null ? 'No limit' : `${value} kg`}</strong>}
      {error && <p className="box-cell-error" role="alert">{error}</p>}
    </form>
  )
}
