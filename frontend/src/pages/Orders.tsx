import { Badge } from '../components/ui/badge'
import { Input } from '../components/ui/input'
import { Button } from '../components/ui/button'
import { ClipboardList, Eye, FileSearch, Search, Trash2 } from 'lucide-react'
import { sortOrders, statusLabel } from '../workflow'
import { Fragment, useMemo, useState } from 'react'
import { useCurrentUser } from '../auth'
import type { OrderSummary } from '../types'
import { OrderNotesNote } from '../components/OrderNotesNote'
import { formatDate } from '../dates'

// Local date and time of creation ("Dec 4, 2026" / "10:32 AM").
const createdTime = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit' })

export function Orders({ orders, onOpen, onDelete, onDeleteAll }: { orders: OrderSummary[]; onOpen: (id: number) => void; onDelete: (order: OrderSummary) => void; onDeleteAll: () => void }) {
  const { is_admin: isAdmin } = useCurrentUser()
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState('date')
  const [status, setStatus] = useState('all')
  // Orders whose notes are open under their row.
  const [openNotes, setOpenNotes] = useState<Set<number>>(new Set())
  const toggleNotes = (id: number) => setOpenNotes(current => {
    const next = new Set(current)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })
  const filtered = useMemo(() => sortOrders(orders.filter((order) =>
    `${order.order_number} ${order.client} ${order.created_by ?? ''}`.toLowerCase().includes(query.toLowerCase()) && (status === 'all' || order.status === status),
  ), sort), [orders, query, status, sort])
  return (
    <div className="page list-page">
      <header className="page-header">
        <div><span className="eyebrow">OPERATIONS / ORDERS</span><h1>Purchase orders</h1><p>Review extracted details, packing and shipment status.</p></div>
        <div className="orders-header-actions"><div className="summary-stamp"><b>{orders.length.toString().padStart(2, '0')}</b><span>DOCUMENTS<br />ON RECORD</span></div></div>
      </header>
      <p className="results-count" role="status">{filtered.length} of {orders.length} orders · Select an order to view its details</p>
      <section className="panel data-panel">
        <div className="table-tools">
          <label><Search size={17} /><Input aria-label="Search orders by customer or number" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search customer or order number…" /></label>
          <div className="status-filter"><label htmlFor="order-status">Status</label><select id="order-status" value={status} onChange={event => setStatus(event.target.value)}><option value="all">All orders</option><option value="needs_review">Needs review</option><option value="ready">Validated</option><option value="packed">Packing ready</option><option value="attention">Needs attention</option></select></div><label className="sort-control">Sort by<select value={sort} onChange={e=>setSort(e.target.value)}><option value="date">Newest date</option><option value="number">Order number</option><option value="customer">Customer</option><option value="utilization">Utilization</option></select></label>
        </div>
        <div className="full-order-table" role="region" aria-label="Orders list" tabIndex={0}>
          <div className="full-table-head"><span>ORDER</span><span>CUSTOMER</span><span>DATE</span><span>UNITS</span><span>BOXES</span><span>UTILIZATION</span><span>STATUS</span><span>CREATED AT</span><span>CREATED BY</span><span className="actions-head">ACTIONS</span></div>
          {filtered.map((order) => {
            const notes = order.notes?.trim() ?? ''
            const notesOpen = openNotes.has(order.id) && Boolean(notes)
            const notesId = `order-notes-${order.id}`
            return (
            <Fragment key={order.id}>
            {/* The whole row stays clickable with the mouse; keyboard and screen reader users get the labelled buttons. */}
            <div className="order-list-row" onClick={() => onOpen(order.id)}>
              <span><FileSearch size={18} /><b>{order.order_number}</b></span>
              <span>{order.client}</span><span>{formatDate(order.order_date)}</span><span>{order.unit_count}</span><span>{order.box_count || '—'}</span>
              <span><i className="table-meter"><b style={{ width: `${order.average_utilization || 0}%` }} /></i>{order.box_count ? `${order.average_utilization || 0}%` : '—'}</span>
              <Badge className={`status-pill status-pill--${order.status}`}><i />{statusLabel(order.status)}</Badge>
              <span className="order-created">{order.created_at ? <><b>{formatDate(order.created_at)}</b><small>{createdTime.format(new Date(order.created_at))}</small></> : '—'}</span>
              <span className="order-creator" title={order.created_by || undefined}>{order.created_by || '—'}</span>
              <div className="order-actions">
                <Button variant="ghost" size="icon" className={`order-action order-action--notes${notesOpen ? ' is-open' : ''}`} disabled={!notes}
                  title={notes ? (notesOpen ? 'Hide notes' : 'Show notes') : 'No notes for this order'}
                  aria-label={notes ? `${notesOpen ? 'Hide' : 'Show'} notes for order ${order.order_number}` : `Order ${order.order_number} has no notes`}
                  aria-expanded={notes ? notesOpen : undefined} aria-controls={notesOpen ? notesId : undefined}
                  onClick={(event) => { event.stopPropagation(); toggleNotes(order.id) }}><ClipboardList size={18} /></Button>
                <Button variant="ghost" size="icon" className="order-action" title="View order" aria-label={`View order ${order.order_number}`} onClick={(event) => { event.stopPropagation(); onOpen(order.id) }}><Eye size={18} /></Button>
                {isAdmin && <Button variant="ghost" size="icon" className="order-action order-action--delete" title="Delete order" aria-label={`Delete order ${order.order_number}`} onClick={(event) => { event.stopPropagation(); onDelete(order) }}><Trash2 size={18} /></Button>}
              </div>
            </div>
            {notesOpen && <div className="order-notes-row"><OrderNotesNote id={notesId} orderNumber={order.order_number} client={order.client} notes={notes} /></div>}
            </Fragment>
            )
          })}
          {!filtered.length && <div className="empty-row">{orders.length ? 'No matches. Try a different search or change the status filter.' : 'No orders yet. Select “New order” to get started.'}</div>}
        </div>
      </section>
      {isAdmin && <details className="order-maintenance"><summary>Order history management</summary><p>Deleting history removes all orders, plans and PDF reports. Product and box catalogs are kept.</p><Button className="button button--danger-ghost" disabled={!orders.length} onClick={onDeleteAll}><Trash2 size={16}/> Delete all orders</Button></details>}
    </div>
  )
}

