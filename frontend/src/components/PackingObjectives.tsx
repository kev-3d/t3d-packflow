import { Boxes, Check, Euro, LoaderCircle, Maximize2, PackageCheck } from 'lucide-react'
import type { BoxType, PackingObjective, PackingOption } from '../types'

const ICONS: Record<PackingObjective, typeof Boxes> = {
  fewest_boxes: Boxes,
  lowest_dhl_cost: Euro,
  smallest_volume: Maximize2,
}

interface Props {
  options: PackingOption[]
  busy: boolean
  pending?: PackingObjective
  onSelect: (objective: PackingObjective) => void
  allowanceCm: number
  onAllowanceChange: (allowanceCm: number) => void
  /** Active box types the user can pick by hand. */
  boxTypes: BoxType[]
  /** Box type the plan was forced to, or null when it follows a packing goal. */
  manualBox?: { id: number; code: string; name: string } | null
  /** True when the user changed the box type of individual cartons. */
  customBoxes?: boolean
  onBoxChange: (boxTypeId: number | null) => void
}

export const DEFAULT_ALLOWANCE_CM = 0
const ALLOWANCE_PRESETS = [0, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2]
const trim = (value: number) => Number(value.toFixed(1)).toString()

/** Compare the best plan for each packing goal, or pack the whole order in one box type picked by hand. */
export function PackingObjectives({ options, busy, pending, onSelect, allowanceCm, onAllowanceChange, boxTypes, manualBox, customBoxes, onBoxChange }: Props) {
  const presets = ALLOWANCE_PRESETS.includes(allowanceCm) ? ALLOWANCE_PRESETS : [...ALLOWANCE_PRESETS, allowanceCm].sort((a, b) => a - b)
  const best = {
    box_count: Math.min(...options.map(o => o.box_count)),
    total_volume_l: Math.min(...options.map(o => o.total_volume_l)),
    utilization: Math.max(...options.map(o => o.utilization)),
    chargeable_kg: Math.min(...options.map(o => o.chargeable_kg)),
  }
  const activeBoxes = boxTypes.filter(box => box.active).sort((a, b) => a.length_cm * a.width_cm * a.height_cm - b.length_cm * b.width_cm * b.height_cm)
  return (
    <section className="panel packing-objectives" aria-labelledby="packing-objectives-title">
      <header>
        <div>
          <h2 id="packing-objectives-title">Packing goal</h2>
          <p>Pick the recommended plan for a goal, or choose one box type to pack the whole order in.</p>
        </div>
        <div className="packing-objectives__controls">
          <label className="packing-allowance packing-box-choice" title="Pack the whole order in this box type only.">
            <span>Box</span>
            <select value={customBoxes ? 'custom' : manualBox?.id ?? ''} disabled={busy} onChange={event => {
              if (event.target.value !== 'custom') onBoxChange(event.target.value === '' ? null : Number(event.target.value))
            }}>
              {customBoxes && <option value="custom" disabled>Custom boxes</option>}
              <option value="">Recommended boxes</option>
              {activeBoxes.map(box => (
                <option key={box.id} value={box.id}>{box.name} · {trim(box.length_cm)}×{trim(box.width_cm)}×{trim(box.height_cm)} cm · {((box.length_cm * box.width_cm * box.height_cm) / 1000).toFixed(1)} L</option>
              ))}
            </select>
          </label>
          <label className="packing-allowance" title="Space kept free between the products and each carton wall. Less clearance fits more units per box.">
            <span>Wall clearance</span>
            <select value={allowanceCm} disabled={busy} onChange={event => onAllowanceChange(Number(event.target.value))}>
              {presets.map(value => <option key={value} value={value}>{value} cm{value === DEFAULT_ALLOWANCE_CM ? ' (default)' : ''}</option>)}
            </select>
          </label>
        </div>
      </header>
      {customBoxes && (
        <p className="packing-manual-box" role="status">
          <PackageCheck size={16} aria-hidden="true" /> Boxes chosen carton by carton (your choice). Pick a goal below or "Recommended boxes" to go back to the recommended boxes.
        </p>
      )}
      {manualBox && (
        <p className="packing-manual-box" role="status">
          <PackageCheck size={16} aria-hidden="true" /> Packed in <b>{manualBox.name}</b> boxes only (your choice). Pick a goal below to go back to the recommended boxes.
        </p>
      )}
      <div className="packing-objectives__grid" role="radiogroup" aria-label="Packing goal">
        {options.map(option => {
          const Icon = ICONS[option.objective]
          const isPending = pending === option.objective
          return (
            <button
              key={option.objective}
              type="button"
              role="radio"
              aria-checked={option.selected}
              className={`packing-objective${option.selected ? ' packing-objective--selected' : ''}`}
              disabled={busy || option.selected}
              onClick={() => onSelect(option.objective)}
            >
              <span className="packing-objective__title">
                {isPending ? <LoaderCircle className="spin" size={16} /> : option.selected ? <Check size={16} /> : <Icon size={16} />}
                {option.label}
              </span>
              <dl>
                <div className={option.box_count === best.box_count ? 'is-best' : ''}><dt>Boxes</dt><dd>{option.box_count}</dd></div>
                <div className={option.total_volume_l === best.total_volume_l ? 'is-best' : ''}><dt>Carton volume</dt><dd>{option.total_volume_l.toFixed(1)} L</dd></div>
                <div className={option.utilization === best.utilization ? 'is-best' : ''}><dt>Utilization</dt><dd>{option.utilization}%</dd></div>
                <div className={option.chargeable_kg === best.chargeable_kg ? 'is-best' : ''}><dt>Chargeable</dt><dd>{option.chargeable_kg.toFixed(2)} kg</dd></div>
              </dl>
              <small className="packing-objective__boxes">{option.boxes.map(b => `${b.count}× ${b.box_name}`).join(' · ')}</small>
              {!option.complete && <small className="form-error">Some units do not fit.</small>}
              <span className="packing-objective__action">{option.selected ? 'Current plan' : isPending ? 'Calculating…' : 'Use this plan'}</span>
            </button>
          )
        })}
      </div>
    </section>
  )
}
