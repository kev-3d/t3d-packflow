import { useEffect, useRef, useState } from 'react'
import { Check, ExternalLink, FileCheck2, LoaderCircle, Plus, RefreshCw, RotateCcw, Save, Trash2, X } from 'lucide-react'
import { Button } from './ui/button'
import { api } from '../api'
import type { BoxType } from '../types'
import { DateInput } from './ui/date-input'
import {
  compute, kg, newBox, newLine, numberOrNull, removeLine,
  type Dims, type PackingListBox, type PackingListDraft, type PackingListLine, type PackingListState, type SignatoryOptions,
} from '../packingList'
import { formatDate } from '../dates'

type Section = 'details' | 'boxes'

/** Number input bound to a nullable number (blank = null). */
function NumberInput({ value, onChange, label, step = 'any', min = '0' }: {
  value: number | null; onChange: (value: number | null) => void; label: string; step?: string; min?: string
}) {
  return <input type="number" inputMode="decimal" min={min} step={step} aria-label={label} value={value ?? ''}
    onChange={e => { const parsed = numberOrNull(e.target.value); onChange(parsed === null || Number.isFinite(parsed) ? parsed : null) }} />
}

/** Dropdown of shared choices with an "Add" button at the end of its label to add a new one. */
function OptionSelect({ label, value, options, placeholder, onChange, onAdd }: {
  label: string; value: string; options: string[]; placeholder: string
  onChange: (value: string) => void; onAdd: (value: string) => Promise<void>
}) {
  const [adding, setAdding] = useState(false)
  const [text, setText] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const choices = value && !options.includes(value) ? [value, ...options] : options
  const close = () => { setAdding(false); setText(''); setError('') }
  const save = async () => {
    const clean = text.trim().replace(/\s+/g, ' ')
    if (!clean) { setError('Enter a value.'); return }
    setSaving(true); setError('')
    try { await onAdd(clean); onChange(clean); close() }
    catch (err) { setError(err instanceof Error ? err.message : 'The option could not be added.') }
    finally { setSaving(false) }
  }
  return <div className="pl-option">
    <div className="pl-option__head"><span>{label}</span>
      {!adding && <button type="button" className="text-link pl-option__add" onClick={() => setAdding(true)}><Plus size={13} /> Add</button>}
    </div>
    {adding ? <div className="pl-option__new">
      <input autoFocus value={text} maxLength={200} aria-label={`New ${label.toLowerCase()}`} placeholder={`New ${label.toLowerCase()}`}
        onChange={e => setText(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); save() } else if (e.key === 'Escape') close() }} />
      <button type="button" className="icon-button" aria-label={`Save ${label.toLowerCase()}`} disabled={saving} onClick={save}>{saving ? <LoaderCircle className="spin" size={14} /> : <Check size={15} />}</button>
      <button type="button" className="icon-button" aria-label="Cancel" disabled={saving} onClick={close}><X size={15} /></button>
    </div> : <select aria-label={label} value={value} onChange={e => onChange(e.target.value)}>
      <option value="">{placeholder}</option>
      {choices.map(option => <option key={option} value={option}>{option}</option>)}
    </select>}
    {error && <small className="field-error">{error}</small>}
  </div>
}

function DimsInput({ value, onChange, label }: { value: Dims; onChange: (value: Dims) => void; label: string }) {
  return <span className="pl-dims">
    {(['L', 'W', 'H'] as const).map((axis, i) => (
      <NumberInput key={axis} label={`${label} ${axis} (cm)`} value={value[i]}
        onChange={v => { const next = [...value] as Dims; next[i] = v; onChange(next) }} />
    ))}
  </span>
}

export function PackingListEditor({ orderId, orderNumber, boxTypes, notify }: {
  orderId: number
  orderNumber: string
  boxTypes: BoxType[]
  notify: (message: string, error?: boolean) => void
}) {
  const [state, setState] = useState<PackingListState>()
  const [draft, setDraft] = useState<PackingListDraft>()
  const [confirmed, setConfirmed] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [section, setSection] = useState<Section>('boxes')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [signatories, setSignatories] = useState<SignatoryOptions>({ names: [], titles: [] })
  useEffect(() => {
    let cancelled = false
    api.signatoryOptions().then(options => { if (!cancelled) setSignatories(options) }).catch(() => { /* the lists stay empty; Add still works */ })
    return () => { cancelled = true }
  }, [])
  const addSignatory = async (kind: keyof SignatoryOptions, value: string) => setSignatories(await api.addSignatoryOption(kind, value))

  const adopt = (loaded: PackingListState) => {
    setState(loaded); setDraft(loaded.draft); setConfirmed(loaded.final); setDirty(false)
  }
  useEffect(() => {
    let cancelled = false
    setState(undefined); setDraft(undefined); setError('')
    api.packingList(orderId).then(loaded => { if (!cancelled) adopt(loaded) })
      .catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : 'The packing list could not be loaded.') })
    return () => { cancelled = true }
  }, [orderId])

  // Any edit invalidates the final review.
  const edit = (update: (current: PackingListDraft) => PackingListDraft) => {
    setDraft(current => (current ? update(current) : current)); setConfirmed(false); setDirty(true)
  }
  const editLine = (id: string, patch: Partial<PackingListLine>) =>
    edit(d => ({ ...d, lines: d.lines.map(line => (line.id === id ? { ...line, ...patch } : line)) }))
  const editBox = (id: string, update: (box: PackingListBox) => PackingListBox) =>
    edit(d => ({ ...d, boxes: d.boxes.map(box => (box.id === id ? update(box) : box)) }))
  const setAllocation = (boxId: string, lineId: string, quantity: number | null) =>
    editBox(boxId, box => {
      const allocations = { ...box.allocations }
      if (quantity === null) delete allocations[lineId]
      else allocations[lineId] = Math.max(0, Math.round(quantity))
      return { ...box, allocations }
    })

  const result = draft ? compute(draft, state?.context) : undefined
  const ready = !!result && result.errors.length === 0

  // Live PDF preview of the unsaved list, refreshed shortly after the user stops typing.
  const [previewUrl, setPreviewUrl] = useState('')
  const [previewBusy, setPreviewBusy] = useState(false)
  const [previewError, setPreviewError] = useState('')
  const [previewNonce, setPreviewNonce] = useState(0)
  const previewUrlRef = useRef('')
  const refreshNow = useRef(false)
  useEffect(() => {
    if (!draft) return
    const controller = new AbortController()
    const delay = refreshNow.current ? 0 : 900
    refreshNow.current = false
    const timer = window.setTimeout(async () => {
      setPreviewBusy(true)
      try {
        const blob = await api.packingListPreview(orderId, draft, confirmed, controller.signal)
        if (controller.signal.aborted) return
        const url = URL.createObjectURL(blob)
        if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current)
        previewUrlRef.current = url
        setPreviewUrl(url); setPreviewError('')
      } catch (err) {
        if (!controller.signal.aborted) setPreviewError(err instanceof Error ? err.message : 'The preview could not be generated.')
      } finally {
        if (!controller.signal.aborted) setPreviewBusy(false)
      }
    }, delay)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [orderId, draft, confirmed, previewNonce])
  useEffect(() => () => { if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current) }, [])
  const refreshPreview = () => { refreshNow.current = true; setPreviewNonce(n => n + 1) }

  const run = async (action: 'save' | 'draft' | 'final' | 'reset') => {
    if (!draft || !state) return
    if (action === 'reset' && !window.confirm('Discard the saved packing list and rebuild it from the latest packing plan? Your edits will be lost.')) return
    setBusy(true); setError('')
    try {
      if (action === 'reset') {
        adopt(await api.resetPackingList(orderId)); notify('Packing list rebuilt from the packing plan.')
        return
      }
      const final = action === 'final' || (action !== 'draft' && confirmed)
      adopt(await api.savePackingList(orderId, draft, final, state.revision))
      if (action === 'save') notify(final ? 'Final packing list saved.' : 'Packing list saved as draft.')
      else {
        await api.packingListPdf(orderId, `${orderNumber}${final ? '' : '-DRAFT'}`)
        notify(final ? 'Final packing list downloaded and marked as done in Export.' : 'Draft packing list downloaded.')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The packing list could not be saved.')
    } finally { setBusy(false) }
  }

  if (!draft || !state || !result) {
    return <article className="panel pl-panel"><div className="tsca-body">
      {error ? <p role="alert" className="form-error">{error}</p> : <p role="status"><LoaderCircle className="spin" size={16} /> Loading packing list…</p>}
    </div></article>
  }

  const lineName = (line: PackingListLine) => [line.code, line.description].filter(Boolean).join(' · ') || line.id
  const text = (value: string, onChange: (v: string) => void, label: string, wide = false, multiline = false) => (
    <label className={wide ? 'wide' : undefined}><span>{label}</span>
      {multiline ? <textarea rows={3} value={value} onChange={e => onChange(e.target.value)} />
        : <input value={value} onChange={e => onChange(e.target.value)} />}
    </label>
  )
  const status = state.final && !dirty ? 'Final' : state.saved ? (dirty ? 'Unsaved changes' : 'Saved draft') : dirty ? 'Unsaved changes' : 'From packing plan · not saved'

  return (
    <article className="panel pl-panel">
      <header className="panel-header">
        <div><span className="panel-index">04</span><div><h2>Packing list</h2>
          <p>Adjust boxes, contents and measured weights before issuing the shipment document. <b className="pl-status">{status}</b>
            {state.updated_by && !dirty ? <small> · {state.updated_by}, {formatDate(state.updated_at)}</small> : null}</p></div></div>
        <div className="pl-actions">
          <Button type="button" className="button button--ghost" disabled={busy || !state.saved} onClick={() => run('reset')} title="Rebuild from the latest packing plan"><RotateCcw size={15} /> Reset to plan</Button>
          <Button type="button" className="button button--ghost" disabled={busy} onClick={() => run('save')}><Save size={15} /> Save</Button>
          <Button type="button" className="button button--ghost" disabled={busy} onClick={() => run('draft')}>Draft PDF</Button>
          <Button type="button" className="button button--accent" disabled={busy || !ready || !confirmed} onClick={() => run('final')}>
            {busy ? <LoaderCircle className="spin" size={16} /> : <FileCheck2 size={16} />} Final PDF
          </Button>
        </div>
      </header>

      <div className="pl-stats" aria-label="Packing list totals">
        <div><span>Invoice units</span><strong>{result.totals.invoice_units}</strong></div>
        <div><span>Assigned</span><strong>{result.totals.assigned_units}</strong></div>
        <div className={result.totals.unassigned_units ? 'is-warning' : ''}><span>Unassigned</span><strong>{result.totals.unassigned_units}</strong></div>
        <div><span>Boxes</span><strong>{result.totals.boxes}</strong></div>
        <div><span>Net kg</span><strong>{kg(result.totals.net_kg)}</strong></div>
        <div><span>Gross kg</span><strong>{kg(result.totals.gross_kg)}</strong></div>
        <div><span>Volume m³</span><strong>{kg(result.totals.volume_m3, 4)}</strong></div>
      </div>

      <div className="tsca-layout pl-layout">
        <div className="tsca-body">
          {!state.plan_complete && !state.saved && <p className="tsca-note">The packing plan is not complete: units it could not place are left unassigned. Add boxes or allocate them by hand.</p>}
          <div className="plan-tabs pl-tabs" role="tablist" aria-label="Packing list sections">
            <button type="button" role="tab" aria-selected={section === 'boxes'} className={section === 'boxes' ? 'active' : ''} onClick={() => setSection('boxes')}>Boxes &amp; contents</button>
            <button type="button" role="tab" aria-selected={section === 'details'} className={section === 'details' ? 'active' : ''} onClick={() => setSection('details')}>Invoice &amp; details</button>
          </div>

          {section === 'details' ? (
            <div className="pl-details">
              <fieldset><legend>Invoice</legend><div className="pl-grid">
                {text(draft.invoice_number, v => edit(d => ({ ...d, invoice_number: v })), 'Invoice number')}
                <label><span>Invoice date</span><DateInput value={draft.invoice_date} onChange={value => edit(d => ({ ...d, invoice_date: value }))} /></label>
                {text(draft.reference, v => edit(d => ({ ...d, reference: v })), 'Reference (PO)')}
                {text(draft.dispatch, v => edit(d => ({ ...d, dispatch: v })), 'Method of dispatch')}
                {text(draft.origin_country, v => edit(d => ({ ...d, origin_country: v })), 'Country of origin')}
                {text(draft.destination_country, v => edit(d => ({ ...d, destination_country: v })), 'Final destination')}
                {text(draft.packing_info, v => edit(d => ({ ...d, packing_info: v })), 'Packing information', true)}
              </div></fieldset>
              <fieldset><legend>Consignee</legend><div className="pl-grid">
                {text(draft.consignee.name, v => edit(d => ({ ...d, consignee: { ...d.consignee, name: v } })), 'Name')}
                {text(draft.consignee.contact, v => edit(d => ({ ...d, consignee: { ...d.consignee, contact: v } })), 'Contact')}
                {text(draft.consignee.phone, v => edit(d => ({ ...d, consignee: { ...d.consignee, phone: v } })), 'Phone')}
                {text(draft.consignee.email, v => edit(d => ({ ...d, consignee: { ...d.consignee, email: v } })), 'Email')}
                {text(draft.consignee.address, v => edit(d => ({ ...d, consignee: { ...d.consignee, address: v } })), 'Address', true, true)}
              </div></fieldset>
              <fieldset><legend>Exporter</legend><div className="pl-grid">
                {text(draft.exporter.company, v => edit(d => ({ ...d, exporter: { ...d.exporter, company: v } })), 'Company')}
                {text(draft.exporter.contact, v => edit(d => ({ ...d, exporter: { ...d.exporter, contact: v } })), 'Contact')}
                {text(draft.exporter.phone, v => edit(d => ({ ...d, exporter: { ...d.exporter, phone: v } })), 'Phone')}
                {text(draft.exporter.address, v => edit(d => ({ ...d, exporter: { ...d.exporter, address: v } })), 'Address', true, true)}
              </div></fieldset>
              <fieldset><legend>Signature &amp; notes</legend><div className="pl-grid">
                <OptionSelect label="Authorized signatory" placeholder="Choose an authorized person…" value={draft.signatory_name}
                  options={signatories.names} onChange={v => edit(d => ({ ...d, signatory_name: v }))} onAdd={v => addSignatory('names', v)} />
                <OptionSelect label="Title" placeholder="Choose a title…" value={draft.signatory_title}
                  options={signatories.titles} onChange={v => edit(d => ({ ...d, signatory_title: v }))} onAdd={v => addSignatory('titles', v)} />
                <label><span>Email</span><input type="email" value={draft.signatory_email} onChange={e => edit(d => ({ ...d, signatory_email: e.target.value }))} /></label>
                {text(draft.additional_info, v => edit(d => ({ ...d, additional_info: v })), 'Additional information', true, true)}
              </div></fieldset>
            </div>
          ) : (
            <>
              <section className="pl-lines" aria-label="Invoice lines">
                <div className="tsca-products__head"><h3>Invoice lines ({draft.lines.length})</h3>
                  <Button type="button" className="button button--ghost" disabled={busy} onClick={() => edit(d => ({ ...d, lines: [...d.lines, newLine(d.lines)] }))}><Plus size={15} /> Add line</Button>
                </div>
                <div className="pl-table-wrap"><table className="pl-table">
                  <thead><tr><th>Code</th><th>Description</th><th>EAN</th><th>Qty</th><th>Unit kg</th><th>Product L × W × H cm</th><th>Left</th><th /></tr></thead>
                  <tbody>{draft.lines.map(line => {
                    const left = result.remaining[line.id] ?? 0
                    return <tr key={line.id}>
                      <td><input aria-label="Code" value={line.code} onChange={e => editLine(line.id, { code: e.target.value })} /></td>
                      <td><input aria-label="Description" value={line.description} onChange={e => editLine(line.id, { description: e.target.value })} /></td>
                      <td><input aria-label="EAN" value={line.ean} onChange={e => editLine(line.id, { ean: e.target.value })} /></td>
                      <td><NumberInput label="Invoice quantity" step="1" value={line.quantity} onChange={v => editLine(line.id, { quantity: v ?? 0 })} /></td>
                      <td><NumberInput label="Unit weight (kg)" step="0.001" value={line.unit_weight_kg} onChange={v => editLine(line.id, { unit_weight_kg: v })} /></td>
                      <td><DimsInput label="Product" value={line.dims_cm} onChange={v => editLine(line.id, { dims_cm: v })} /></td>
                      <td><b className={left ? 'pl-left is-warning' : 'pl-left'}>{left}</b></td>
                      <td><button type="button" className="icon-button" aria-label={`Remove line ${lineName(line)}`} disabled={busy} onClick={() => edit(d => removeLine(d, line.id))}><Trash2 size={15} /></button></td>
                    </tr>
                  })}</tbody>
                </table></div>
              </section>

              <section className="pl-boxes" aria-label="Boxes">
                <div className="tsca-products__head"><h3>Boxes ({draft.boxes.length})</h3>
                  <Button type="button" className="button button--ghost" disabled={busy} onClick={() => edit(d => ({ ...d, boxes: [...d.boxes, newBox(d.boxes)] }))}><Plus size={15} /> Add box</Button>
                </div>
                {draft.boxes.map((box, index) => {
                  const stats = result.boxes[index]
                  const available = draft.lines.filter(line => !(line.id in box.allocations))
                  return <div className="pl-box" key={box.id}>
                    <div className="pl-box__head">
                      <label><span>Label</span><input value={box.label} onChange={e => editBox(box.id, b => ({ ...b, label: e.target.value }))} /></label>
                      <label><span>Box type</span><select value={box.box_type_id ?? ''} onChange={e => {
                        const type = boxTypes.find(t => t.id === Number(e.target.value))
                        editBox(box.id, b => type
                          ? { ...b, box_type_id: type.id, box_code: type.code, dims_cm: [type.length_cm, type.width_cm, type.height_cm], tare_kg: type.empty_weight_kg }
                          : { ...b, box_type_id: null, box_code: '' })
                      }}>
                        <option value="">Custom</option>
                        {boxTypes.map(type => <option key={type.id} value={type.id}>{type.code} · {type.name}</option>)}
                        {box.box_type_id !== null && !boxTypes.some(t => t.id === box.box_type_id) && <option value={box.box_type_id}>{box.box_code || 'Saved type'}</option>}
                      </select></label>
                      <label><span>Inside L × W × H cm</span><DimsInput label={box.label} value={box.dims_cm} onChange={v => editBox(box.id, b => ({ ...b, dims_cm: v }))} /></label>
                      <label><span>Empty box kg</span><NumberInput label="Empty box (kg)" step="0.001" value={box.tare_kg} onChange={v => editBox(box.id, b => ({ ...b, tare_kg: v }))} /></label>
                      <label><span>Packing material kg</span><NumberInput label="Packing material (kg)" step="0.001" value={box.packing_material_kg} onChange={v => editBox(box.id, b => ({ ...b, packing_material_kg: v ?? 0 }))} /></label>
                      <label><span>Measured gross kg</span><NumberInput label="Measured gross (kg)" step="0.01" value={box.measured_gross_kg} onChange={v => editBox(box.id, b => ({ ...b, measured_gross_kg: v || null }))} /></label>
                      <button type="button" className="icon-button" aria-label={`Remove ${box.label || 'box'}`} disabled={busy} onClick={() => edit(d => ({ ...d, boxes: d.boxes.filter(b => b.id !== box.id) }))}><Trash2 size={16} /></button>
                    </div>
                    <table className="pl-table pl-contents">
                      <thead><tr><th>Product</th><th>Units</th><th>Products kg</th><th /></tr></thead>
                      <tbody>{Object.entries(box.allocations).map(([lineId, quantity]) => {
                        const line = draft.lines.find(l => l.id === lineId)
                        if (!line) return null
                        const left = result.remaining[lineId] ?? 0
                        return <tr key={lineId}>
                          <td>{lineName(line)}</td>
                          <td><span className="pl-qty">
                            <NumberInput label={`Units of ${lineName(line)} in ${box.label}`} step="1" value={quantity} onChange={v => setAllocation(box.id, lineId, v ?? 0)} />
                            {left > 0 && <button type="button" className="text-link" onClick={() => setAllocation(box.id, lineId, quantity + left)}>+{left} left</button>}
                          </span></td>
                          <td>{line.unit_weight_kg ? (line.unit_weight_kg * quantity).toFixed(2) : '—'}</td>
                          <td><button type="button" className="icon-button" aria-label={`Take ${lineName(line)} out of ${box.label}`} onClick={() => setAllocation(box.id, lineId, null)}><Trash2 size={14} /></button></td>
                        </tr>
                      })}</tbody>
                    </table>
                    {available.length > 0 && <label className="pl-add"><span>Add a product</span>
                      <select value="" onChange={e => { const id = e.target.value; if (id) setAllocation(box.id, id, Math.max(0, result.remaining[id] ?? 0)) }}>
                        <option value="">Choose a product to put in this box…</option>
                        {available.map(line => <option key={line.id} value={line.id}>{lineName(line)} · {result.remaining[line.id] ?? 0} left</option>)}
                      </select></label>}
                    <div className="pl-box__totals">
                      <span>{stats.quantity} units</span>
                      <span>Products {kg(stats.net_kg)} kg</span>
                      <span>Gross {kg(stats.gross_kg)} kg <small>{stats.measured ? 'measured' : 'estimated'}</small></span>
                      <span>{kg(stats.volume_m3, 4)} m³</span>
                    </div>
                    {stats.warnings.length > 0 && <ul className="pl-warnings">{stats.warnings.map(w => <li key={w}>{w}</li>)}</ul>}
                  </div>
                })}
              </section>
            </>
          )}

          {result.errors.length > 0 && <ul className="tsca-issues" aria-label="Before the final packing list">{result.errors.map(issue => <li key={issue}>{issue}</li>)}</ul>}
          <label className="tsca-check tsca-confirm">
            <input type="checkbox" checked={confirmed} disabled={!ready} onChange={e => { setConfirmed(e.target.checked); setDirty(true) }} />
            I have checked the boxes, their contents and the weights against the physical shipment.
          </label>
          {error && <p role="alert" className="form-error">{error}</p>}
        </div>

        <aside className="tsca-preview" aria-label="Document preview">
          <div className="tsca-preview__bar">
            <span>Document preview{previewBusy && <LoaderCircle className="spin" size={14} />}</span>
            <span className="tsca-preview__actions">
              <button type="button" className="text-link" onClick={refreshPreview} disabled={previewBusy}><RefreshCw size={14} /> Refresh</button>
              {previewUrl && <a className="text-link" href={previewUrl} target="_blank" rel="noreferrer"><ExternalLink size={14} /> Open in new tab</a>}
            </span>
          </div>
          <small className="tsca-preview__hint">{ready && confirmed ? 'Final layout. Use Final PDF to issue it.' : 'Marked DRAFT until every check passes and the review is ticked.'}</small>
          {previewError && <p role="alert" className="field-error">{previewError}</p>}
          {previewUrl
            ? <iframe title="Packing list preview" src={`${previewUrl}#toolbar=0&navpanes=0&view=FitH`} />
            : <div className="tsca-preview__empty">{previewBusy ? 'Rendering the packing list…' : 'The preview appears here.'}</div>}
        </aside>
      </div> 
    </article>
  )
}
