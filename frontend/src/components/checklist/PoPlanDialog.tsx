import { AlertCircle, Box, FileDown, LoaderCircle, Package, Scale, Tag, X } from 'lucide-react'
import { useEffect, useId, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../../api'
import { carrierLabel, countryName, type Package as BoardPackage } from '../../checklist/model'
import { useDialogFocus } from '../../hooks/useDialogFocus'
import type { OrderDetailData } from '../../types'
import { PackingWorkbench } from '../PackingWorkbench'
import { Button } from '../ui/button'

type Props = {
  pkg: BoardPackage
  onClose: () => void
}

/** Full view of a package's PO from the Checklist: summary, every box in 3D, its contents and labels. */
export function PoPlanDialog({ pkg, onClose }: Props) {
  const titleId = useId()
  const [order, setOrder] = useState<OrderDetailData | null>(null)
  const [error, setError] = useState('')
  const [boxIndex, setBoxIndex] = useState(0)
  const [highlighted, setHighlighted] = useState('')
  const [downloading, setDownloading] = useState<string | null>(null)
  const dialogRef = useDialogFocus<HTMLDivElement>(onClose, downloading !== null)

  useEffect(() => {
    let active = true
    if (!pkg.orderId) return
    api.order(pkg.orderId)
      .then(result => { if (active) setOrder(result) })
      .catch(err => { if (active) setError(err instanceof Error ? err.message : 'The order could not be loaded.') })
    return () => { active = false }
  }, [pkg.orderId])

  const download = async (what: string, run: () => Promise<void>) => {
    setDownloading(what)
    setError('')
    try { await run() } catch (err) { setError(err instanceof Error ? err.message : `The ${what} could not be generated.`) }
    finally { setDownloading(null) }
  }

  const result = order?.plan?.result
  const units = order?.items.reduce((total, item) => total + item.quantity, 0) ?? 0
  const facts: { icon: ReactNode; label: string; value: string }[] = result ? [
    { icon: <Box size={16} aria-hidden="true" />, label: 'Boxes', value: String(result.box_count) },
    { icon: <Package size={16} aria-hidden="true" />, label: 'Units', value: String(result.unit_count) },
    { icon: <Scale size={16} aria-hidden="true" />, label: 'Total weight', value: `${result.total_weight_kg} kg` },
    { icon: <span className="po-plan__pct" aria-hidden="true">%</span>, label: 'Average utilization', value: `${result.average_utilization}%` },
  ] : []

  return createPortal(
    // Events from a portal bubble through the React tree: stop them so clicks here do not toggle the card.
    <div className="modal-layer" role="dialog" aria-modal="true" aria-labelledby={titleId}
      onClick={event => event.stopPropagation()} onDragStart={event => event.stopPropagation()}>
      <button className="modal-backdrop" tabIndex={-1} aria-hidden="true" disabled={downloading !== null} onClick={onClose} aria-label="Close" />
      <div ref={dialogRef} className="catalog-form po-plan">
        <header>
          <div>
            <span className="eyebrow">CHECKLIST / PACKING PLAN</span>
            <h2 id={titleId}>{pkg.po ? `PO ${pkg.po.replace(/^po[\s#:-]*/i, '')}` : 'Shipment'} · {pkg.customer}</h2>
            <p className="po-plan__meta">{carrierLabel(pkg.carrier)} · {countryName(pkg.destination)}{pkg.tracking ? ` · ${pkg.tracking}` : ''}</p>
          </div>
          <button type="button" className="icon-button" aria-label="Close" disabled={downloading !== null} onClick={onClose}><X /></button>
        </header>

        <div className="po-plan__body">
          {!pkg.orderId && (
            <p className="po-plan__state"><AlertCircle size={18} aria-hidden="true" />This shipment was added by hand on the Export page, so it has no order or packing plan.</p>
          )}
          {pkg.orderId && !order && !error && <p className="po-plan__state" role="status"><LoaderCircle className="spin" size={18} aria-hidden="true" />Loading the packing plan…</p>}
          {error && <p className="po-plan__state po-plan__state--error" role="alert"><AlertCircle size={18} aria-hidden="true" />{error}</p>}
          {order && !result && (
            <p className="po-plan__state"><AlertCircle size={18} aria-hidden="true" />This order has no packing plan yet. {units} units across {order.items.length} line items.</p>
          )}

          {order && result && (
            <>
              <div className="po-plan__facts">
                {facts.map(fact => (
                  <div key={fact.label}><span className="po-plan__icon">{fact.icon}</span><span><small>{fact.label}</small><b>{fact.value}</b></span></div>
                ))}
              </div>
              {result.unplaced.length > 0 && (
                <p className="po-plan__state po-plan__state--error"><AlertCircle size={18} aria-hidden="true" />{result.unplaced.length} units could not be placed in this plan.</p>
              )}
              <PackingWorkbench
                result={result}
                planKey={order.plan?.id ?? 0}
                selectedIndex={Math.min(boxIndex, result.boxes.length - 1)}
                onSelect={setBoxIndex}
                highlighted={highlighted}
                onHighlight={setHighlighted}
                boxAction={sequence => result.status === 'complete' && (
                  <Button className="button button--ghost box-label-button" disabled={downloading !== null}
                    onClick={() => download(`label for box ${sequence}`, () => api.boxLabelsPdf(order.id, order.order_number, sequence))}>
                    {downloading === `label for box ${sequence}` ? <LoaderCircle className="spin" size={16} /> : <Tag size={16} />} Print label for box {sequence}
                  </Button>
                )}
              />
            </>
          )}
        </div>

        <footer>
          {order && result && (
            <>
              <Button type="button" className="button button--ghost" disabled={downloading !== null}
                onClick={() => download('packing list', () => api.packingListPdf(order.id, order.order_number))}>
                {downloading === 'packing list' ? <LoaderCircle className="spin" size={16} /> : <FileDown size={16} />} Packing list PDF
              </Button>
              {result.status === 'complete' && (
                <Button type="button" className="button button--ghost" disabled={downloading !== null}
                  onClick={() => download('box labels', () => api.boxLabelsPdf(order.id, order.order_number))}>
                  {downloading === 'box labels' ? <LoaderCircle className="spin" size={16} /> : <Tag size={16} />} All box labels
                </Button>
              )}
            </>
          )}
          <Button type="button" className="button button--accent" disabled={downloading !== null} onClick={onClose}>Close</Button>
        </footer>
      </div>
    </div>, document.body,
  )
}
