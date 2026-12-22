import { AlertTriangle, Box, CalendarDays, ChevronDown, Clock, LoaderCircle, PackageCheck, PackageOpen, Truck, Zap } from 'lucide-react'
import { useEffect, useId, useState, type MouseEvent } from 'react'
import { api, type PackageItems } from '../../api'
import {
  boxLabel, carrierLabel, compactDayLabel, countryName, packageTitle, parsePickupValue, pickedUpLabel, pickupValue, splitMatches, urgencyOf, isHighPriority,
  type Carrier, type Package, type Urgency,
} from '../../checklist/model'
import { keepFocusInScope, setDragPackage, useChecklist } from './context'
import { PoPlanDialog } from './PoPlanDialog'

/** Where the card is rendered decides its single action. */
export type CardPlacement = 'por_empacar' | 'empacados' | 'retirados' | 'schedule'

export function Highlight({ text }: { text: string }) {
  const { query } = useChecklist()
  return <>{splitMatches(text, query).map((part, i) => (part.match ? <mark key={i}>{part.text}</mark> : part.text))}</>
}

export function CarrierBadge({ carrier }: { carrier: Carrier }) {
  return <span className="ck-carrier" data-carrier={carrier || 'none'}>{carrierLabel(carrier)}</span>
}

export function UrgencyTag({ urgency }: { urgency: Exclude<Urgency, null> }) {
  return urgency === 'late'
    ? <span className="ck-tag ck-tag--late"><AlertTriangle aria-hidden="true" size={14} />Overdue</span>
    : <span className="ck-tag ck-tag--urgent"><Clock aria-hidden="true" size={14} />Urgent</span>
}

function PickupSelect({ pkg }: { pkg: Package }) {
  const { today, pickupOptions, actions } = useChecklist()
  const id = useId()
  const value = pickupValue(pkg)
  const listed = pickupOptions.some(option => option.value === value)
  const currentLabel = pkg.pickupDate
    ? `${pkg.pickupDate < today ? 'Overdue' : compactDayLabel(pkg.pickupDate, today)} · ${pkg.pickupSlot ?? 'No time slot'}`
    : ''
  return (
    <span className="ck-select" data-assigned={pkg.pickupDate ? true : undefined}>
      <CalendarDays aria-hidden="true" size={15} />
      <label htmlFor={id} className="sr-only">Pickup day for {packageTitle(pkg)}</label>
      <select
        id={id}
        data-card-action
        value={value}
        onChange={event => {
          const next = parsePickupValue(event.target.value)
          if (next) actions.assignPickup(pkg, next.date, next.slot)
        }}
      >
        {!pkg.pickupDate && <option value="" disabled>Assign pickup…</option>}
        {pkg.pickupDate && !listed && <option value={value} disabled>{currentLabel}</option>}
        {pickupOptions.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
    </span>
  )
}

/** When the carrier collected the package (no action: a pickup is undone from its toast, right after confirming). */
function PickedUpStamp({ pkg }: { pkg: Package }) {
  const { today } = useChecklist()
  return (
    <span className="ck-picked" title={pkg.pickedUpAt ? new Date(pkg.pickedUpAt).toLocaleString() : undefined}>
      <Truck aria-hidden="true" size={15} />Picked up · {pickedUpLabel(pkg.pickedUpAt, today)}
    </span>
  )
}

function CardAction({ pkg, placement }: { pkg: Package; placement: CardPlacement }) {
  const { actions } = useChecklist()
  const run = (action: () => void) => (event: MouseEvent<HTMLButtonElement>) => {
    keepFocusInScope(event.currentTarget)
    action()
  }

  if (placement === 'por_empacar') {
    return (
      <button type="button" className="ck-btn ck-btn--pack" data-card-action onClick={run(() => actions.markPacked(pkg))} aria-label={`Mark ${packageTitle(pkg)} as packed`}>
        <PackageCheck aria-hidden="true" size={16} />Mark packed
      </button>
    )
  }
  if (placement === 'empacados') return <PickupSelect pkg={pkg} />
  if (placement === 'retirados') return <PickedUpStamp pkg={pkg} />

  if (pkg.status !== 'empacado') {
    return (
      <button type="button" className="ck-btn ck-btn--blocked" disabled aria-label={`Confirm pickup of ${packageTitle(pkg)}: not packed yet`}>
        <PackageOpen aria-hidden="true" size={16} />Not packed yet
      </button>
    )
  }
  return (
    <button type="button" className="ck-btn ck-btn--pickup" data-card-action onClick={run(() => actions.confirmPickup(pkg))} aria-label={`Confirm pickup of ${packageTitle(pkg)}`}>
      <Truck aria-hidden="true" size={16} />Confirm pickup
    </button>
  )
}

/* ---------- order lines (loaded when a card is opened, kept for the session) ---------- */

const itemsCache = new Map<number, Promise<PackageItems>>()

function loadItems(id: number): Promise<PackageItems> {
  let pending = itemsCache.get(id)
  if (!pending) {
    pending = api.checklistItems(id)
    pending.catch(() => itemsCache.delete(id))  // a failed load is retried next time
    itemsCache.set(id, pending)
  }
  return pending
}

function OrderItems({ pkg, id }: { pkg: Package; id: string }) {
  const [items, setItems] = useState<PackageItems | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let active = true
    setFailed(false)
    loadItems(pkg.id).then(result => { if (active) setItems(result) }).catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [pkg.id])

  return (
    <section id={id} className="ck-items" aria-label={`Order summary of ${packageTitle(pkg)}`}>
      <header className="ck-items__head">
        <h5>Order summary</h5>
        {items && items.lines.length > 0 && (
          <p>{items.units} {items.units === 1 ? 'unit' : 'units'} across {items.lines.length} line {items.lines.length === 1 ? 'item' : 'items'}</p>
        )}
      </header>
      {!items && !failed && <p className="ck-items__state" role="status"><LoaderCircle className="spin" size={14} aria-hidden="true" /> Loading items…</p>}
      {failed && <p className="ck-items__state" role="alert">The items could not be loaded. Close and open the card to try again.</p>}
      {items && items.lines.length === 0 && (
        <p className="ck-items__state">{pkg.orderId ? 'This order has no lines.' : 'Shipment added by hand on the Export page: no order lines.'}</p>
      )}
      {items && items.lines.length > 0 && (
        <table className="ck-items__table">
          <thead><tr><th scope="col">Product</th><th scope="col">Qty.</th><th scope="col">Unit weight</th></tr></thead>
          <tbody>
            {items.lines.map(line => (
              <tr key={line.id}>
                <td>{line.product}</td>
                <td>{line.quantity}</td>
                <td>{line.unit_weight_kg != null ? `${line.unit_weight_kg.toFixed(2)} kg` : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

export function PackageCard({ pkg, placement }: { pkg: Package; placement: CardPlacement }) {
  const { today } = useChecklist()
  const titleId = useId()
  const itemsId = useId()
  const [open, setOpen] = useState(false)
  const [planOpen, setPlanOpen] = useState(false)
  const urgency = urgencyOf(pkg, today)
  const draggable = placement === 'por_empacar' || placement === 'empacados'

  // A click anywhere on the card opens it, except on its own controls (action button, pickup selector).
  const onCardClick = (event: MouseEvent<HTMLElement>) => {
    if ((event.target as HTMLElement).closest('button, select, a, input, label, .ck-items')) return
    setOpen(value => !value)
  }

  return (
    <article
      className="ck-card"
      data-urgency={urgency ?? undefined}
      data-priority={isHighPriority(pkg) ? 'high' : undefined}
      data-open={open || undefined}
      aria-labelledby={titleId}
      draggable={draggable}
      onDragStart={draggable ? event => setDragPackage(event, pkg) : undefined}
      onClick={onCardClick}
    >
      <header className="ck-card__head">
        <h4 id={titleId} className="ck-card__client"><Highlight text={pkg.customer || 'No client'} /></h4>
        <CarrierBadge carrier={pkg.carrier} />
      </header>
      <p className="ck-card__po">
        {pkg.po
          ? <>{/^po(?![a-z])/i.test(pkg.po) ? null : 'PO '}<b><Highlight text={pkg.po} /></b></>
          : <b>No PO</b>} · {countryName(pkg.destination)}
      </p>
      <p className="ck-card__detail">
        {pkg.tracking ? <><Highlight text={pkg.tracking} /> · </> : null}{boxLabel(pkg)}
      </p>
      {/* Keyboard and screen-reader way to open the card (the click on the card is a mouse/touch shortcut). */}
      <div className="ck-card__links">
        <button
          type="button"
          className="ck-card__toggle"
          aria-expanded={open}
          aria-controls={itemsId}
          onClick={() => setOpen(value => !value)}
        >
          <ChevronDown aria-hidden="true" size={14} />{open ? 'Hide items' : 'Show items'}
        </button>
        {pkg.orderId && (
          <button type="button" className="ck-card__toggle ck-card__plan" aria-haspopup="dialog" onClick={() => setPlanOpen(true)}
            aria-label={`View the packing plan of ${packageTitle(pkg)}`}>
            <Box aria-hidden="true" size={14} />View plan
          </button>
        )}
      </div>
      {open && <OrderItems pkg={pkg} id={itemsId} />}
      {planOpen && <PoPlanDialog pkg={pkg} onClose={() => setPlanOpen(false)} />}
      <footer className="ck-card__foot">
        {isHighPriority(pkg) && <span className="ck-tag ck-tag--high"><Zap aria-hidden="true" size={14} />High priority</span>}
        {urgency && <UrgencyTag urgency={urgency} />}
        <CardAction pkg={pkg} placement={placement} />
      </footer>
    </article>
  )
}
