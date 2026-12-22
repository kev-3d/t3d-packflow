import { useMemo, useState } from 'react'
import { LoaderCircle, Minus, Plus } from 'lucide-react'
import { colorForProduct } from './box3d/sceneBuilder'
import type { BoxType, ManualBoxContents, PackingResult } from '../types'

type Props = {
  result: PackingResult
  boxTypes: BoxType[]
  /** Box shown first: the one selected in the plan. */
  startIndex: number
  busy?: boolean
  /** Saves the edited boxes; resolves with an error message to show, or null when saved. */
  onSave: (boxes: ManualBoxContents[]) => Promise<string | null>
  onCancel: () => void
}

const trim = (value: number) => Number(value.toFixed(1)).toString()
const plural = (count: number) => `${count} unit${count === 1 ? '' : 's'}`

/** Draft of every carton's contents, from the current plan. */
const draftFrom = (result: PackingResult): ManualBoxContents[] =>
  result.boxes.map(box => ({
    box_type_id: box.box_type_id,
    items: Object.fromEntries(box.items.map(item => [item.sku, item.quantity])),
  }))

/**
 * Edit what goes in each box: change quantities, move a product to another box or to a new
 * one, and put the units taken out back somewhere. Every unit of the order must be in a box
 * before saving; the server then checks weight, capacity and the 3D fit of every box.
 */
export function BoxContentsEditor({ result, boxTypes, startIndex, busy, onSave, onCancel }: Props) {
  const [draft, setDraft] = useState<ManualBoxContents[]>(() => draftFrom(result))
  const [current, setCurrent] = useState(Math.min(startIndex, Math.max(0, result.boxes.length - 1)))
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  // Order totals, names and unit volumes per product, from the plan.
  const products = useMemo(() => {
    const info = new Map<string, { name: string; total: number; volume: number }>()
    for (const box of result.boxes) {
      for (const placement of box.placements) {
        const entry = info.get(placement.sku) ?? { name: placement.name, total: 0, volume: 0 }
        entry.total += 1
        entry.volume = placement.dimensions[0] * placement.dimensions[1] * placement.dimensions[2]
        info.set(placement.sku, entry)
      }
    }
    for (const unit of result.unplaced) {
      const entry = info.get(unit.sku) ?? { name: unit.name, total: 0, volume: 0 }
      entry.total += 1
      info.set(unit.sku, entry)
    }
    return info
  }, [result])

  const assigned = (sku: string) => draft.reduce((sum, box) => sum + (box.items[sku] ?? 0), 0)
  const unassigned = [...products.entries()]
    .map(([sku, product]) => ({ sku, name: product.name, count: product.total - assigned(sku) }))
    .filter(entry => entry.count > 0)
  const box = draft[current]
  const lines = Object.entries(box?.items ?? {}).filter(([, quantity]) => quantity > 0)
  const type = boxTypes.find(item => item.id === box?.box_type_id)
  const volume = lines.reduce((sum, [sku, quantity]) => sum + (products.get(sku)?.volume ?? 0) * quantity, 0)
  const boxVolume = type ? type.length_cm * type.width_cm * type.height_cm : null

  const update = (index: number, change: (items: Record<string, number>) => Record<string, number>) => {
    setError('')
    setDraft(boxes => boxes.map((entry, position) => (position === index ? { ...entry, items: change({ ...entry.items }) } : entry)))
  }
  const setQuantity = (sku: string, wanted: number) => update(current, items => {
    const free = (products.get(sku)?.total ?? 0) - assigned(sku) + (items[sku] ?? 0)
    items[sku] = Math.max(0, Math.min(free, Math.floor(wanted) || 0))
    return items
  })
  const moveLine = (sku: string, target: string) => {
    const quantity = box.items[sku] ?? 0
    if (!quantity) return
    const destination = target === 'new' ? draft.length : Number(target)
    setError('')
    setDraft(boxes => {
      const next = boxes.map(entry => ({ ...entry, items: { ...entry.items } }))
      if (destination >= next.length) next.push({ box_type_id: null, items: {} })
      next[current].items[sku] = 0
      next[destination].items[sku] = (next[destination].items[sku] ?? 0) + quantity
      return next
    })
  }
  const addBox = () => {
    setDraft(boxes => [...boxes, { box_type_id: null, items: {} }])
    setCurrent(draft.length)
  }
  const label = (entry: ManualBoxContents, index: number) =>
    `Box ${index + 1} · ${boxTypes.find(item => item.id === entry.box_type_id)?.code ?? 'auto'}`

  const save = async () => {
    setSaving(true)
    const message = await onSave(draft.filter(entry => Object.values(entry.items).some(quantity => quantity > 0)))
    setSaving(false)
    if (message) setError(message)
  }

  return (
    <div className="contents-editor">
      <h3 id="box-contents-title">Edit box contents</h3>
      <p className="contents-editor__hint">Pick a box, then change its products. Every unit must end up in a box.</p>
      <div>
        <span className="contents-editor__section-label">Boxes</span>
        <div className="contents-editor__boxes" role="tablist" aria-label="Boxes being edited">
          {draft.map((entry, index) => {
            const units = Object.values(entry.items).reduce((sum, quantity) => sum + quantity, 0)
            return (
              <button key={index} type="button" role="tab" aria-selected={index === current} className={index === current ? 'active' : ''} onClick={() => setCurrent(index)}>
                <span>{label(entry, index)}</span><small>{plural(units)}</small>
              </button>
            )
          })}
          <button type="button" className="contents-editor__add-box" onClick={addBox}><Plus size={13} /> New box</button>
        </div>
      </div>

      {box && (
        <>
          <label className="contents-editor__type">
            <span className="contents-editor__section-label">Box {current + 1} type</span>
            <select value={box.box_type_id ?? ''} disabled={busy || saving} onChange={event => {
              const value = event.target.value
              setError('')
              setDraft(boxes => boxes.map((entry, index) => (index === current ? { ...entry, box_type_id: value === '' ? null : Number(value) } : entry)))
            }}>
              <option value="">Smallest box that fits</option>
              {boxTypes.filter(item => item.active !== 0).map(item => (
                <option key={item.id} value={item.id}>{item.code} · {trim(item.length_cm)}×{trim(item.width_cm)}×{trim(item.height_cm)} cm</option>
              ))}
            </select>
          </label>

          <div className="contents-editor__lines">
          <span className="contents-editor__section-label">Box {current + 1} contents</span>
          {lines.length === 0 && <p className="contents-editor__empty">This box is empty. Add products from the units not in a box, below; an empty box is removed when you save.</p>}
          {lines.map(([sku, quantity]) => (
            <div className="contents-editor__line" key={sku}>
              <div className="contents-editor__name"><i style={{ background: colorForProduct(sku) }} /><span>{products.get(sku)?.name ?? sku}</span></div>
              <div className="contents-editor__controls">
              <div className="contents-editor__qty">
                <button type="button" aria-label={`One less ${products.get(sku)?.name ?? sku}`} disabled={saving} onClick={() => setQuantity(sku, quantity - 1)}><Minus size={13} /></button>
                <input type="number" min={0} value={quantity} aria-label={`Units of ${products.get(sku)?.name ?? sku} in this box`} disabled={saving} onChange={event => setQuantity(sku, Number(event.target.value))} />
                <button type="button" aria-label={`One more ${products.get(sku)?.name ?? sku}`} disabled={saving || assigned(sku) >= (products.get(sku)?.total ?? 0)} onClick={() => setQuantity(sku, quantity + 1)}><Plus size={13} /></button>
              </div>
              <select value="" aria-label={`Move ${products.get(sku)?.name ?? sku} to another box`} disabled={saving} onChange={event => moveLine(sku, event.target.value)}>
                <option value="" disabled>Move to…</option>
                {draft.map((entry, index) => index !== current && <option key={index} value={index}>{label(entry, index)}</option>)}
                <option value="new">New box</option>
              </select>
              </div>
            </div>
          ))}
          </div>
          {boxVolume !== null && volume > 0 && (
            <p className={`contents-editor__estimate${volume > boxVolume ? ' is-over' : ''}`}>
              Products ≈ {(volume / 1000).toFixed(1)} L of the box's {(boxVolume / 1000).toFixed(1)} L.
              {volume > boxVolume ? ' They do not fit by volume.' : ' Weight, capacity and the 3D fit are checked when you save.'}
            </p>
          )}
        </>
      )}

      <div className={`contents-editor__unassigned${unassigned.length ? '' : ' is-done'}`}>
        <b>{unassigned.length ? `Not in any box: ${plural(unassigned.reduce((sum, entry) => sum + entry.count, 0))}` : 'Every unit is in a box.'}</b>
        {unassigned.map(entry => (
          <div className="contents-editor__unassigned-row" key={entry.sku}>
            <span>{entry.name} ×{entry.count}</span>
            <button type="button" disabled={saving || !box} onClick={() => update(current, items => ({ ...items, [entry.sku]: (items[entry.sku] ?? 0) + entry.count }))}>Add to box {current + 1}</button>
          </div>
        ))}
      </div>

      {error && <p className="contents-editor__error" role="alert">{error}</p>}
      <div className="contents-editor__actions">
        <button type="button" className="button button--ghost button--small" disabled={saving} onClick={onCancel}>Cancel</button>
        <button type="button" className="button button--accent button--small" disabled={saving || busy || unassigned.length > 0} title={unassigned.length ? 'Put every unit in a box first.' : undefined} onClick={save}>
          {saving && <LoaderCircle className="spin" size={14} />} Save contents
        </button>
      </div>
    </div>
  )
}
