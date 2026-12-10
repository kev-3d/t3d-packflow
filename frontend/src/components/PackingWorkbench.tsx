import type { ReactNode } from 'react'
import { BoxNavigation } from './BoxNavigation'
import { BoxVisual } from './BoxVisual'
import { colorForProduct } from './box3d/sceneBuilder'
import { Gauge } from './charts/gauge'
import type { BoxType, PackingResult } from '../types'

type Props = {
  result: PackingResult
  /** Changes when another plan is shown, so the 3D view starts fresh. */
  planKey: string | number
  selectedIndex: number
  onSelect: (index: number) => void
  highlighted: string
  onHighlight: (sku: string) => void
  /** Optional action under the box contents (e.g. "Print label for box N"). */
  boxAction?: (sequence: number) => ReactNode
  /** Box types offered in the selected box's "Change box" picker; with onBoxTypeChange, the picker is shown. */
  boxTypes?: BoxType[]
  /** Change the box type of one carton; the order is then repacked in the chosen boxes. */
  onBoxTypeChange?: (sequence: number, boxTypeId: number) => void
  busy?: boolean
}

const trim = (value: number) => Number(value.toFixed(1)).toString()

/**
 * The packing plan of an order, one box at a time: box tabs, the 3D view and the box inspector
 * (utilization, weight, capacity, units, dimensions, contents). Used on the order page and in the
 * Checklist's plan dialog, so both always show the same thing.
 */
export function PackingWorkbench({ result, planKey, selectedIndex, onSelect, highlighted, onHighlight, boxAction, boxTypes, onBoxTypeChange, busy }: Props) {
  const box = result.boxes[selectedIndex]
  if (!box) return null
  const choices = (boxTypes ?? []).filter(type => type.active !== 0)
  return (
    <section id="selected-box-details" className="packing-workbench pb-3" aria-labelledby={`select-box-${box.sequence}`}>
      <article className="panel box-selector-panel">
        <div className="box-switcher box-switcher--cards"><BoxNavigation boxes={result.boxes} selectedIndex={selectedIndex} onSelect={index => { onSelect(index); onHighlight('') }} /></div>
        <BoxVisual key={`${planKey}-${box.sequence}`} box={box} product={highlighted} onProductChange={onHighlight} />
      </article>
      <aside className="box-inspector">
        <div className="inspector-head"><span>BOX {String(box.sequence).padStart(2, '0')}</span><strong>{box.box_code}</strong><em>{box.box_name}</em></div>
        {onBoxTypeChange && choices.length > 0 && (
          <label className="inspector-box-change" title="Use another box type for this carton; the whole order is repacked in the chosen boxes.">
            <span>Change box</span>
            <select value={box.box_type_id} disabled={busy} onChange={event => onBoxTypeChange(box.sequence, Number(event.target.value))}>
              {choices.map(type => (
                <option key={type.id} value={type.id}>{type.code} · {type.name} · {trim(type.length_cm)}×{trim(type.width_cm)}×{trim(type.height_cm)} cm</option>
              ))}
            </select>
          </label>
        )}
        <div className="utilization-readout"><div className="box-gauge" role="img" aria-label={`${box.utilization}% volume utilization`}><Gauge value={box.utilization} width={90} height={90} totalNotches={40} spacing={45} activeFill="#389D9B" inactiveFill="#E5E5E3" /><strong>{box.utilization}%</strong></div><div><b>Volume utilization</b><p>{box.remaining_volume_l} L available</p></div></div>
        <div className="inspector-metrics"><span><small>GROSS WEIGHT</small><b>{box.gross_weight_kg} kg</b></span><span><small>CAPACITY</small><b>{box.max_weight_kg} kg</b></span><span><small>UNITS</small><b>{box.placements.length}</b></span><span><small>DIMENSIONS</small><b>{box.dimensions_cm.join('×')}</b></span></div>
        <div className="contents-list"><h3 id="box-contents-title">Contents</h3><div className="box-legend box-legend--inspector" role="group" aria-labelledby="box-contents-title">{box.items.map(item => <button key={item.sku} type="button" aria-pressed={highlighted === item.sku} title="Highlight this product in the 3D view" onClick={() => onHighlight(highlighted === item.sku ? '' : item.sku)}><i style={{ background: colorForProduct(item.sku) }} /><span>{item.name}</span><b>×{item.quantity}</b></button>)}</div></div>
        {boxAction?.(box.sequence)}
      </aside>
    </section>
  )
}
