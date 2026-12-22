import { lazy, Suspense, useCallback, useMemo, useState, type KeyboardEvent } from 'react'
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Magnet, Redo2, RotateCcw, RotateCw, Undo2 } from 'lucide-react'
import type { LayoutBox, MoveAnswer, PackingResult } from '../types'

export type { MoveAnswer }
import { DEFAULT_MIN_SUPPORT, layoutProblems, nudge, orientations, rotate, toLayout, type DraftBox } from './box3d/layoutEdit'
import { colorForProduct } from './box3d/sceneBuilder'

const BoxScene = lazy(() => import('./box3d/BoxScene'))

type Props = {
  result: PackingResult
  startIndex: number
  busy?: boolean
  /** Resolves with an error to show, or null when saved. */
  onSave: (boxes: LayoutBox[]) => Promise<string | null>
  /** Ask the server for a gap in another box (`to` null: a new box). Rejects with the reason. */
  onMove: (boxes: LayoutBox[], from: number, index: number, to: number | null) => Promise<MoveAnswer>
  onCancel: () => void
}

const HISTORY_LIMIT = 100
const cm = (value: number) => `${Number(value.toFixed(2))}`

function draftOf(result: PackingResult): DraftBox[] {
  return result.boxes.map(box => ({
    box_type_id: box.box_type_id, box_code: box.box_code, box_name: box.box_name,
    dimensions_cm: box.dimensions_cm, placements: box.placements.map(p => ({ ...p })),
  }))
}

/**
 * Move and turn single units inside the boxes of a plan. Every change is checked at once
 * (inside the box, no overlap, full support, nothing on a fragile unit); the server checks
 * everything again, weight and capacity included, when the layout is saved.
 */
export function LayoutEditor({ result, startIndex, busy, onSave, onMove, onCancel }: Props) {
  const original = useMemo(() => draftOf(result), [result])
  const [history, setHistory] = useState<{ steps: DraftBox[][]; at: number }>(() => ({ steps: [original], at: 0 }))
  const boxes = history.steps[history.at]
  const [current, setCurrent] = useState(Math.min(startIndex, original.length - 1))
  const [selected, setSelected] = useState('')
  const [snap, setSnap] = useState(true)
  const [target, setTarget] = useState('')
  const [error, setError] = useState('')
  const [working, setWorking] = useState(false)

  const box = boxes[current] ?? boxes[0]
  const minSupport = result.settings?.manual_min_support ?? DEFAULT_MIN_SUPPORT
  const problems = useMemo(() => boxes.map(draft => layoutProblems(draft, minSupport)), [boxes, minSupport])
  const invalidCount = problems.reduce((sum, found) => sum + Object.keys(found).length, 0)
  const unit = box.placements.find(p => p.uid === selected)
  const unitIndex = box.placements.findIndex(p => p.uid === selected)
  const sceneBox = useMemo(() => {
    const source = result.boxes[current]
    return { ...(source ?? result.boxes[0]), ...box, sequence: current + 1 }
  }, [box, current, result.boxes])

  const commit = useCallback((next: DraftBox[]) => {
    setError('')
    setHistory(({ steps, at }) => {
      const kept = steps.slice(Math.max(0, at + 1 - HISTORY_LIMIT), at + 1)
      return { steps: [...kept, next], at: kept.length }
    })
  }, [])
  const changeBox = (change: (draft: DraftBox) => DraftBox) => commit(boxes.map((draft, index) => (index === current ? change(draft) : draft)))
  const move = (axis: 0 | 1, direction: 1 | -1) => { if (selected) changeBox(draft => nudge(draft, selected, axis, direction, snap)) }
  const turn = () => { if (selected) changeBox(draft => rotate(draft, selected)) }
  const undo = () => setHistory(state => ({ ...state, at: Math.max(0, state.at - 1) }))
  const redo = () => setHistory(state => ({ ...state, at: Math.min(state.steps.length - 1, state.at + 1) }))
  const resetBox = () => {
    // Back to the layout the editor opened with; a box added while editing is emptied.
    const back = original[current]
    if (!back) return
    const ids = new Set(back.placements.map(p => p.uid))
    commit(boxes.map((draft, index) => index === current
      ? { ...back, placements: back.placements.map(p => ({ ...p })) }
      : { ...draft, placements: draft.placements.filter(p => !ids.has(p.uid)) }))
  }

  const moveToBox = async () => {
    if (!unit || target === '') return
    const to = target === 'new' ? null : Number(target)
    setWorking(true); setError('')
    try {
      const answer = await onMove(toLayout(boxes), current, unitIndex, to)
      const placed = { ...unit, position: answer.position, dimensions: answer.dimensions }
      const next = boxes.map((draft, index) => index === current ? { ...draft, placements: draft.placements.filter(p => p.uid !== unit.uid) } : draft)
      if (answer.box >= next.length) {
        next.push({ box_type_id: answer.box_type_id, box_code: answer.box_code, box_name: answer.box_name, dimensions_cm: answer.dimensions_cm, placements: [placed] })
      } else {
        next[answer.box] = { ...next[answer.box], placements: [...next[answer.box].placements, placed] }
      }
      commit(next)
      setCurrent(answer.box)
      setTarget('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The unit could not be moved.')
    } finally { setWorking(false) }
  }

  const save = async () => {
    setWorking(true); setError('')
    const message = await onSave(toLayout(boxes.filter(draft => draft.placements.length)))
    setWorking(false)
    if (message) setError(message)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const key = event.key.toLowerCase()
    if ((event.ctrlKey || event.metaKey) && key === 'z') { event.preventDefault(); if (event.shiftKey) redo(); else undo(); return }
    if ((event.ctrlKey || event.metaKey) && key === 'y') { event.preventDefault(); redo(); return }
    if (!selected) return
    const moves: Record<string, [0 | 1, 1 | -1]> = { arrowleft: [0, -1], arrowright: [0, 1], arrowup: [1, 1], arrowdown: [1, -1] }
    if (moves[key]) { event.preventDefault(); move(...moves[key]) }
    else if (key === 'r') { event.preventDefault(); turn() }
    else if (key === 'escape') setSelected('')
  }

  const disabled = busy || working
  const reason = unit ? problems[current]?.[unit.uid] : undefined
  return (
    <section className="packing-workbench layout-editor pb-3" aria-label="Edit layout">
      <article className="panel box-selector-panel">
        <div className="layout-editor__tabs" role="tablist" aria-label="Boxes">
          {boxes.map((draft, index) => {
            const bad = Object.keys(problems[index] ?? {}).length
            return (
              <button key={index} type="button" role="tab" aria-selected={index === current} className={bad ? 'has-problem' : ''}
                onClick={() => { setCurrent(index); setSelected(''); setTarget('') }}>
                Box {index + 1} · {draft.box_code}<small>{draft.placements.length ? `${draft.placements.length} ${draft.placements.length === 1 ? 'unit' : 'units'}` : 'empty'}{bad ? ` · ${bad} to fix` : ''}</small>
              </button>
            )
          })}
        </div>
        <div className="box-stage py-6 box3d-stage layout-editor__stage" role="region" tabIndex={0} onKeyDown={onKeyDown}
          aria-label="Layout editor 3D view. Click a unit to select it; arrow keys move it, R turns it, Ctrl+Z undoes.">
          <Suspense fallback={<p className="box3d-loading" role="status">Loading 3D view…</p>}>
            <BoxScene key={current} box={sceneBox} top={false} labels={false} layer="all" selected={selected} product=""
              invalid={problems[current]} keepView onSelect={uid => { setSelected(uid); setTarget('') }} onZoomChange={() => {}} />
          </Suspense>
        </div>
      </article>
      <aside className="box-inspector layout-editor__panel">
        <div className="inspector-head"><span>EDIT LAYOUT</span><strong>Box {current + 1}</strong><em>{box.box_name} · {box.dimensions_cm.join('×')} cm</em></div>
        {unit ? (
          <div className={`layout-editor__unit${reason ? ' is-invalid' : ''}`}>
            <p className="layout-editor__name"><i style={{ background: colorForProduct(unit.sku) }} />{unit.name}</p>
            <dl>
              <div><dt>Position x, y, z</dt><dd>{unit.position.map(cm).join(', ')} cm</dd></div>
              <div><dt>Dimensions</dt><dd>{unit.dimensions.map(cm).join(' × ')} cm</dd></div>
            </dl>
            {reason && <p className="layout-editor__reason" role="alert">{reason}</p>}
            <div className="layout-editor__pad" role="group" aria-label="Move the unit">
              <button type="button" className="up" disabled={disabled} onClick={() => move(1, 1)} title="Move back (+y)" aria-label="Move back"><ArrowUp size={16} /></button>
              <button type="button" className="left" disabled={disabled} onClick={() => move(0, -1)} title="Move left (−x)" aria-label="Move left"><ArrowLeft size={16} /></button>
              <button type="button" className="turn" disabled={disabled || orientations(unit).length < 2} onClick={turn} title="Turn to the next allowed orientation (R)" aria-label="Turn"><RotateCw size={16} /></button>
              <button type="button" className="right" disabled={disabled} onClick={() => move(0, 1)} title="Move right (+x)" aria-label="Move right"><ArrowRight size={16} /></button>
              <button type="button" className="down" disabled={disabled} onClick={() => move(1, -1)} title="Move forward (−y)" aria-label="Move forward"><ArrowDown size={16} /></button>
            </div>
            <label className="layout-editor__snap"><input type="checkbox" checked={snap} onChange={event => setSnap(event.target.checked)} /><Magnet size={14} /> Snap to walls and units {snap ? '' : '(0.5 cm steps)'}</label>
            <div className="layout-editor__move">
              <select value={target} disabled={disabled} onChange={event => setTarget(event.target.value)} aria-label="Move to another box">
                <option value="">Move to another box…</option>
                {boxes.map((draft, index) => index === current ? null : <option key={index} value={index}>Box {index + 1} · {draft.box_code}</option>)}
                <option value="new">New box</option>
              </select>
              <button type="button" disabled={disabled || target === ''} onClick={moveToBox}>Move</button>
            </div>
          </div>
        ) : <p className="layout-editor__hint">Click a unit in the 3D view to select it. Units drop until they rest on the floor or on other units; they may overhang if most of the base is supported and its centre is over the units below.</p>}
        {invalidCount > 0 && <p className="layout-editor__summary" role="status">{invalidCount} {invalidCount === 1 ? 'unit is' : 'units are'} shown in red and must be moved before saving.</p>}
        {error && <p className="layout-editor__error" role="alert">{error}</p>}
        <div className="layout-editor__history">
          <button type="button" onClick={undo} disabled={disabled || history.at === 0} title="Undo (Ctrl+Z)"><Undo2 size={14} /> Undo</button>
          <button type="button" onClick={redo} disabled={disabled || history.at === history.steps.length - 1} title="Redo (Ctrl+Y)"><Redo2 size={14} /> Redo</button>
          <button type="button" onClick={resetBox} disabled={disabled || !original[current]} title="Put this box back as it was when editing started"><RotateCcw size={14} /> Reset box</button>
        </div>
        <div className="layout-editor__actions">
          <button type="button" className="secondary" onClick={onCancel} disabled={working}>Cancel</button>
          <button type="button" className="primary" onClick={save} disabled={disabled || invalidCount > 0 || history.at === 0}>{working ? 'Saving…' : 'Save layout'}</button>
        </div>
      </aside>
    </section>
  )
}
