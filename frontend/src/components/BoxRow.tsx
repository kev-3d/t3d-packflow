import { useState, type KeyboardEvent, type ReactNode } from 'react'
import { Box, Check, LoaderCircle, Pencil, Ruler, Trash2, X } from 'lucide-react'
import { api } from '../api'
import type { BoxType } from '../types'
import { Badge } from './ui/badge'

type Field = 'length_cm' | 'width_cm' | 'height_cm' | 'empty_weight_kg' | 'max_weight_kg' | 'reference_50ml' | 'reference_250ml'
type Draft = Record<Field, string>

const FIELDS: Record<Field, { label: string; step: string; min: string; optional?: boolean }> = {
  length_cm: { label: 'Length (cm)', step: '0.01', min: '0.01' },
  width_cm: { label: 'Width (cm)', step: '0.01', min: '0.01' },
  height_cm: { label: 'Height (cm)', step: '0.01', min: '0.01' },
  empty_weight_kg: { label: 'Empty weight (kg)', step: '0.001', min: '0' },
  max_weight_kg: { label: 'Max. weight (kg)', step: '0.01', min: '0.01' },
  reference_50ml: { label: '50 ml reference (units, blank for none)', step: '1', min: '0', optional: true },
  reference_250ml: { label: '250 ml reference (units, blank for none)', step: '1', min: '0', optional: true },
}
const NAMES = Object.keys(FIELDS) as Field[]
const draftOf = (box: BoxType) => Object.fromEntries(NAMES.map(name => [name, box[name] === null ? '' : String(box[name])])) as Draft
const litres = (length: number, width: number, height: number) => (length * width * height) / 1000

type Props = {
  box: BoxType
  isAdmin: boolean
  /** General limit of every box (kg), or null when there is none. */
  weightLimit: number | null
  onSaved: () => void
  onEdit: () => void
  onDelete: () => void
}

/** One box type of the catalog. Administrators click any value to edit the row in place. */
export function BoxRow({ box, isAdmin, weightLimit, onSaved, onEdit, onDelete }: Props) {
  const [draft, setDraft] = useState<Draft | null>(null)
  const [focus, setFocus] = useState<Field>('length_cm')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const open = (field: Field) => {
    // Narrow screens hide the column titles: use the labelled form there.
    if (window.matchMedia('(max-width: 1100px)').matches) { onEdit(); return }
    setFocus(field); setError(''); setDraft(draftOf(box))
  }
  const close = () => { setDraft(null); setError('') }

  const save = async () => {
    if (!draft || busy) return
    for (const name of NAMES) {
      const { label, min, step, optional } = FIELDS[name], text = draft[name].trim(), value = Number(text)
      if (optional && text === '') continue
      if (text === '' || !Number.isFinite(value) || value < Number(min) || (step === '1' && !Number.isInteger(value))) {
        setError(`${label}: enter ${step === '1' ? 'a whole number' : 'a number'} of ${min} or more.`)
        return
      }
    }
    setBusy(true); setError('')
    try {
      const values = Object.fromEntries(NAMES.map(name => [name, draft[name].trim() === '' ? null : Number(draft[name])]))
      await api.updateBox(box.id, { code: box.code, name: box.name, ...values })
      setDraft(null)
      onSaved()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The box could not be saved.')
    } finally { setBusy(false) }
  }

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Enter') { event.preventDefault(); void save() }
    if (event.key === 'Escape' && !busy) close()
  }
  const input = (name: Field) => draft && (
    <input type="number" className="box-cell-input" aria-label={`${FIELDS[name].label}, ${box.code}`} title={FIELDS[name].label}
      step={FIELDS[name].step} min={FIELDS[name].min} value={draft[name]} disabled={busy} autoFocus={focus === name}
      onFocus={event => event.target.select()} onKeyDown={onKeyDown}
      onChange={event => { const { value } = event.target; setDraft(current => current && { ...current, [name]: value }) }} />
  )
  const cell = (name: Field, text: ReactNode) => isAdmin
    ? <button type="button" className="box-cell-button" title="Click to edit" aria-label={`Edit ${FIELDS[name].label}, ${box.code}`} onClick={() => open(name)}>{text}</button>
    : text

  const label = <span><i className="box-icon-mini"><Box size={16} /></i><b>{box.code}</b><small>{box.name}</small></span>
  if (draft) {
    const volume = litres(Number(draft.length_cm), Number(draft.width_cm), Number(draft.height_cm))
    return (
      <div className="catalog-row catalog-row--editing">
        {label}
        <span className="box-cell-dimensions">{input('length_cm')}×{input('width_cm')}×{input('height_cm')}</span>
        <span>{input('empty_weight_kg')}</span><span>{input('max_weight_kg')}</span>
        <span title="Calculated from the dimensions">{Number.isFinite(volume) ? volume.toFixed(1) : '—'} L</span>
        <span>{input('reference_50ml')}</span><span>{input('reference_250ml')}</span>
        <div className="catalog-row-end">
          <button type="button" className="row-delete-button row-edit-button" aria-label={`Save ${box.code}`} title="Save (Enter)" disabled={busy} onClick={save}>{busy ? <LoaderCircle className="spin" size={16} /> : <Check size={16} />}</button>
          <button type="button" className="row-delete-button row-edit-button" aria-label={`Cancel editing ${box.code}`} title="Cancel (Esc)" disabled={busy} onClick={close}><X size={16} /></button>
        </div>
        {error && <p className="box-cell-error" role="alert">{error}</p>}
      </div>
    )
  }
  const capped = weightLimit !== null && box.max_weight_kg > weightLimit
  return (
    <div className="catalog-row">
      {label}
      <span>{cell('length_cm', <><Ruler size={15} /> {box.length_cm} × {box.width_cm} × {box.height_cm} cm</>)}</span>
      <span>{cell('empty_weight_kg', `${Number(box.empty_weight_kg.toFixed(3))} kg`)}</span>
      <span>{cell('max_weight_kg', `${Number(box.max_weight_kg.toFixed(2))} kg`)}{capped && <small className="box-cell-capped" title="The general weight limit is lower than this box's maximum">Limited to {weightLimit} kg</small>}</span>
      <span title="Calculated from the dimensions">{cell('length_cm', `${litres(box.length_cm, box.width_cm, box.height_cm).toFixed(1)} L`)}</span>
      <span>{cell('reference_50ml', box.reference_50ml ?? '—')}</span>
      <span>{cell('reference_250ml', box.reference_250ml ?? '—')}</span>
      <div className="catalog-row-end"><Badge className="status-pill status-pill--packed"><i />Active</Badge>{isAdmin && <><button type="button" className="row-delete-button row-edit-button" aria-label={`Edit box ${box.code}`} title="Edit box" onClick={onEdit}><Pencil size={16} /></button><button type="button" className="row-delete-button" aria-label={`Delete box ${box.code}`} title="Delete box" onClick={onDelete}><Trash2 size={16} /></button></>}</div>
    </div>
  )
}
