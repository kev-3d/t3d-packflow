import { ClipboardList } from 'lucide-react'

/** The order's notes (orders.notes: extracted from the PO and edited in the review form), shown under its row. */
export function OrderNotesNote({ id, orderNumber, client, notes }: { id: string; orderNumber: string; client: string; notes: string }) {
  return (
    <section id={id} className="requirements-note order-notes-note" role="note" aria-labelledby={`${id}-title`}>
      <header>
        <ClipboardList size={20} aria-hidden="true" />
        <h2 id={`${id}-title`}>Order notes · {orderNumber}</h2>
        <span>{client}</span>
      </header>
      <p className="order-notes-note__text">{notes}</p>
    </section>
  )
}
