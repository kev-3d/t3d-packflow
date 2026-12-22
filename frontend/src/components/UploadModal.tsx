import { Input } from './ui/input'
import { Button } from './ui/button'
import {
  Check,
  FileText,
  Keyboard,
  LoaderCircle,
  Mail,
  Plus,
  ScanLine,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api'
import { useDialogFocus } from '../hooks/useDialogFocus'
import { applyCatalogProduct, displaySku, findCatalogProduct, normalizeName, repriceForCurrency, suggestedDeliveryAddress, type ManualItem } from '../manualOrder'
import { PAYMENT_TERMS } from '../paymentTerms'
import type { Client, OrderDetailData, OrderPriority, Product } from '../types'
import { useCurrentUser } from '../auth'
import { PrioritySelect } from './Priority'
import { ClientCombobox } from './ClientCombobox'
import { LowOrderValueDialog } from './LowOrderValueDialog'
import { ProductCombobox } from './ProductCombobox'
import { isBelowMinimumValue, orderTotal } from '../orderValue'
import { DateInput } from './ui/date-input'

interface UploadModalProps {
  onClose: () => void
  onComplete: (order: OrderDetailData) => void
  /** Catalog used by the manual product picker; empty means free text only. */
  products?: Product[]
}

/** A new order under the EUR minimum, waiting for the user to continue or abandon it. */
type LowValueCheck =
  | { kind: 'manual'; total: number; orderNumber: string }
  | { kind: 'saved'; total: number; orderNumber: string; order: OrderDetailData }

const emptyItem = (): ManualItem => ({ description: '', quantity: 1, unit_price: 0 })

export function UploadModal({ onClose, onComplete: finish, products = [] }: UploadModalProps) {
  const { is_admin: isAdmin } = useCurrentUser()
  // Admins can set the priority while creating the order; everyone else gets the default, Medium.
  const [priority, setPriority] = useState<OrderPriority>('medium')
  const onComplete = async (created: OrderDetailData) => {
    if (isAdmin && priority !== 'medium') {
      try { created = await api.setOrderPriority(created.id, priority) }
      catch { /* The order exists; its priority can still be set from the order page. */ }
    }
    finish(created)
  }
  const [mode, setMode] = useState<'pdf' | 'manual' | 'email'>('pdf')
  const [email, setEmail] = useState({ text: '', client: '', subject: '' })
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const errorRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (error) errorRef.current?.focus() }, [error])
  const [lowValue, setLowValue] = useState<LowValueCheck | null>(null)
  const [lowValueBusy, setLowValueBusy] = useState(false)
  const [lowValueError, setLowValueError] = useState('')
  // While the low-value warning is open it owns focus and Escape, so this dialog's trap is paused.
  const dialogRef = useDialogFocus(onClose, busy, !lowValue)
  const [clients, setClients] = useState<Client[]>([])
  const clientsRequested = useRef(false)
  // Saved clients feed the Customer dropdown; loaded once, the first time manual entry is opened. On failure it stays free text.
  useEffect(() => {
    if (mode !== 'manual' || clientsRequested.current) return
    clientsRequested.current = true
    api.clients().then(setClients).catch(() => setClients([]))
  }, [mode])
  const [manual, setManual] = useState({
    order_number: '', client: '', vendor: 'Thought3D Ltd',
    order_date: new Date().toISOString().slice(0, 10), requested_date: '',
    // Catalog prices are stored in EUR, so manual orders default to EUR.
    currency: 'EUR', delivery_address: '', terms: '', notes: '', items: [emptyItem()],
  })
  const inputRef = useRef<HTMLInputElement>(null)

  const selectFile = (selected?: File) => {
    if (!selected) return
    if (selected.type !== 'application/pdf' && !selected.name.toLowerCase().endsWith('.pdf')) { setError('Select a PDF document.'); return }
    if (selected.size > 15 * 1024 * 1024) { setError('The PDF exceeds 15 MB. Select a smaller file.'); return }
    setError(''); setFile(selected)
  }

  const submitPdf = async () => {
    if (!file) return
    setBusy(true); setError('')
    try { completeOrWarn(await api.uploadOrder(file), true) }
    catch (err) { setError(err instanceof Error ? err.message : 'The PDF could not be processed.'); setBusy(false) }
  }

  const submitEmail = async () => {
    if (!email.text.trim()) { setError('Paste the email you received.'); return }
    setBusy(true); setError('')
    // Emails often come without prices; their total is only checked once some price is known.
    try { const created = await api.createEmailOrder(email); completeOrWarn(created, orderTotal(created) > 0) }
    catch (err) { setError(err instanceof Error ? err.message : 'The email could not be processed.'); setBusy(false) }
  }

  /** Extracted orders already exist on the server: ask before continuing when they are under the minimum. */
  const completeOrWarn = (created: OrderDetailData, priced: boolean) => {
    const total = orderTotal(created)
    if (!isBelowMinimumValue(created.currency, total, priced)) { onComplete(created); return }
    setBusy(false); setLowValueError('')
    setLowValue({ kind: 'saved', total, orderNumber: created.order_number, order: created })
  }
  const continueLowValue = () => {
    if (!lowValue) return
    const check = lowValue
    setLowValue(null)
    if (check.kind === 'saved') onComplete(check.order)
    else createManual()
  }
  const abandonLowValue = async () => {
    if (!lowValue) return
    if (lowValue.kind === 'manual') { onClose(); return }
    setLowValueBusy(true); setLowValueError('')
    try { await api.deleteOrder(lowValue.order.id); onClose() }
    catch (err) { setLowValueError(err instanceof Error ? err.message : 'The order could not be discarded.'); setLowValueBusy(false) }
  }
  // Escape takes the non-destructive path: back to the form, or keep the extracted order.
  const dismissLowValue = () => { if (lowValue?.kind === 'saved') continueLowValue(); else setLowValue(null) }

  const manualItems = () => manual.items.filter((item) => item.description.trim())
  const createManual = async () => {
    const validItems = manualItems()
    setBusy(true); setError('')
    const subtotal = validItems.reduce((sum, item) => sum + item.quantity * item.unit_price, 0)
    try {
      onComplete(await api.createManualOrder({
        ...manual, requested_date: manual.requested_date || null, billing_address: '',
        subtotal, tax_amount: 0, total_amount: subtotal,
        items: validItems.map(({ catalog_price: _catalogPrice, ...item }, index) => ({
          ...item, line_number: index + 1, requested_date: manual.requested_date || null,
          tax_label: '', discount_percent: 0, amount: item.quantity * item.unit_price,
        })),
      }))
    } catch (err) { setError(err instanceof Error ? err.message : 'The order could not be created.'); setBusy(false) }
  }

  const submitManual = async () => {
    const validItems = manualItems()
    if (!manual.order_number.trim() || !manual.client.trim() || !validItems.length) {
      setError('Enter the order number, customer and at least one product.'); return
    }
    if (validItems.some(item => !Number.isInteger(item.quantity) || item.quantity < 1 || !Number.isFinite(item.unit_price) || item.unit_price < 0)) { setError('Use whole quantities greater than zero and prices of zero or more.'); return }
    setError('')
    const total = validItems.reduce((sum, item) => sum + item.quantity * item.unit_price, 0)
    if (isBelowMinimumValue(manual.currency, total)) { setLowValueError(''); setLowValue({ kind: 'manual', total, orderNumber: manual.order_number.trim() }); return }
    createManual()
  }

  const updateItem = (index: number, patch: Partial<ManualItem>) => setManual((current) => ({
    ...current,
    items: current.items.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item),
  }))
  const pickProduct = (index: number, product: Product) => {
    setManual(current => ({ ...current, items: current.items.map((item, itemIndex) => itemIndex === index ? applyCatalogProduct(item, product, current.currency) : item) }))
    // Move straight to the quantity (the only field left to type) so the next keystroke lands there.
    const quantity = document.getElementById(`manual-qty-${index}`) as HTMLInputElement | null
    quantity?.select()
  }
  const pickClient = (client: Client) => {
    // Exact saved name (orders are linked to clients by name) and, only if empty, the client's delivery address.
    setManual(current => ({ ...current, client: client.customer, delivery_address: suggestedDeliveryAddress(current.delivery_address, client) }))
    const supplier = document.getElementById('manual-supplier') as HTMLInputElement | null
    supplier?.focus()
  }
  const typeDescription = (index: number, text: string) => {
    // Typing a catalog name or a full SKU fills the line from the catalog (a SKU becomes the product name);
    // any other text is kept as free text.
    const product = findCatalogProduct(products, text)
    const typedName = product && normalizeName(product.name) === normalizeName(text)
    setManual(current => ({ ...current, items: current.items.map((item, itemIndex) => {
      if (itemIndex !== index) return item
      if (!product) return { ...item, description: text, sku_raw: undefined }
      const filled = applyCatalogProduct(item, product, current.currency)
      return typedName ? { ...filled, description: text } : filled
    }) }))
  }

  return createPortal((
    <div className="modal-layer" role="dialog" aria-modal="true" aria-label="New order" aria-busy={busy}>
      <button className="modal-backdrop" tabIndex={-1} aria-hidden="true" disabled={busy} onClick={onClose} aria-label="Close" />
      <section ref={dialogRef} className={`upload-modal ${mode !== 'pdf' ? 'upload-modal--manual' : ''}`}>
        <header>
          <div>
            <span className="eyebrow">NEW ORDER</span>
            <h2>{mode === 'pdf' ? 'Let’s start with your order.' : mode === 'email' ? 'Paste your customer’s email.' : 'Create your order, step by step.'}</h2>
          </div>
          <button className="icon-button" disabled={busy} onClick={onClose} aria-label="Close dialog"><X size={20} /></button>
        </header>

        <div className="ingest-modes" role="group" aria-label="Order source">
          <button disabled={busy} aria-pressed={mode === 'pdf'} className={mode === 'pdf' ? 'active' : ''} onClick={() => { setMode('pdf'); setError('') }}>
            <FileText size={17} /><span><b>From PDF</b><small>Extract a document</small></span>
          </button>
          <button disabled={busy} aria-pressed={mode === 'email'} className={mode === 'email' ? 'active' : ''} onClick={() => { setMode('email'); setError('') }}>
            <Mail size={17} /><span><b>From email</b><small>Paste and extract</small></span>
          </button>
          <button disabled={busy} aria-pressed={mode === 'manual'} className={mode === 'manual' ? 'active' : ''} onClick={() => { setMode('manual'); setError('') }}>
            <Keyboard size={17} /><span><b>Manual entry</b><small>Enter details yourself</small></span>
          </button>
        </div>

        {mode === 'pdf' ? (
          <>
            <div className="upload-steps">
              <span className="active"><b>01</b> Document</span><i />
              <span><b>02</b> Review</span><i />
              <span><b>03</b> Packing</span>
            </div>
            <button className={`drop-zone ${file ? 'drop-zone--ready' : ''}`}
              disabled={busy} onClick={() => inputRef.current?.click()} onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => { event.preventDefault(); if (busy) return; const dropped = event.dataTransfer.files[0]; selectFile(dropped) }}>
              <input ref={inputRef} type="file" accept="application/pdf" onChange={(event) => selectFile(event.target.files?.[0])} hidden />
              {file ? <><div className="file-ready-icon"><FileText size={27} /><Check size={15} /></div><strong>{file.name}</strong><span>{(file.size / 1024).toFixed(1)} KB · READY TO PROCESS</span></>
                : <><div className="drop-icon"><UploadCloud size={30} /></div><strong>Drag and drop a purchase order</strong><span>or click to select a PDF · MAX. 15 MB</span></>}
            </button>
            {file && <div className="selected-file-actions"><button disabled={busy} onClick={()=>inputRef.current?.click()}>Replace PDF</button><button disabled={busy} onClick={()=>{setFile(null);if(inputRef.current)inputRef.current.value=''}}>Remove PDF</button></div>}
            <div className="extraction-note"><ScanLine size={21} /><div><strong>Assisted extraction</strong><span>We will extract the customer, supplier, dates, terms, line items and totals. You can edit everything before calculating.</span></div></div>
          </>
        ) : mode === 'email' ? (
          <div className="email-order-form">
            <div className="extraction-note"><ScanLine size={21} /><div><strong>From email to packing plan</strong><span>Paste the full email below. We’ll extract products and quantities, then you can review the details and calculate the boxes. Prices can be completed later.</span></div></div>
            <div className="email-metadata">
              <label><span>Customer (optional)</span><Input value={email.client} onChange={event => setEmail({ ...email, client: event.target.value })} placeholder="Detected from the signature when available" /></label>
              <label><span>Subject (optional)</span><Input value={email.subject} onChange={event => setEmail({ ...email, subject: event.target.value })} placeholder="Pricing and lead time" /></label>
            </div>
            <label className="email-body"><span>Received email *</span><textarea aria-describedby={error ? "new-order-error email-helper" : "email-helper"} aria-required="true" autoFocus maxLength={100000} value={email.text} onChange={event => setEmail({ ...email, text: event.target.value })} placeholder="Paste your email here, including the products and quantities requested." /></label>
            <p id="email-helper" className="email-helper">Use explicit quantities, such as “Product – 15 pcs” or “15 x Product”. You can correct any details in the next step.</p>
          </div>
        ) : (
          <div className="manual-order-form">
            <div className="manual-context"><Mail size={18} /><span><b>Flexible entry</b><small>Copy the essential details from the email. You can review the full order next.</small></span></div>
            <div className="manual-fields">
              <label><span>Order number *</span><Input aria-required="true" aria-invalid={!!error && !manual.order_number.trim() || undefined} aria-describedby={error ? "new-order-error" : undefined} value={manual.order_number} onChange={(event) => setManual({ ...manual, order_number: event.target.value.toUpperCase() })} placeholder="PO-0000" /></label>
              <label className="wide"><span>Customer *</span><ClientCombobox aria-required="true" aria-invalid={!!error && !manual.client.trim() || undefined} aria-describedby={error ? "new-order-error" : undefined} value={manual.client} clients={clients} onChange={text => setManual(current => ({ ...current, client: text }))} onSelect={pickClient} placeholder={clients.length ? 'Search saved clients or type a customer' : 'Customer company'} /></label>
              <label><span>Supplier</span><Input id="manual-supplier" value={manual.vendor} onChange={(event) => setManual({ ...manual, vendor: event.target.value })} /></label>
              <label><span>Order date</span><DateInput value={manual.order_date} onChange={value => setManual(current => ({ ...current, order_date: value }))} /></label>
              <label><span>Requested date</span><DateInput value={manual.requested_date} onChange={value => setManual(current => ({ ...current, requested_date: value }))} /></label>
              <label><span>Currency</span><select value={manual.currency} onChange={(event) => { const currency = event.target.value; setManual(current => ({ ...current, currency, items: repriceForCurrency(current.items, products, currency) })) }}><option>USD</option><option>EUR</option><option>GBP</option></select></label>
              <label className="wide"><span>Delivery address</span><textarea value={manual.delivery_address} onChange={(event) => setManual({ ...manual, delivery_address: event.target.value })} placeholder="Name, street, city, country" /></label>
              <label><span>Terms</span><select value={manual.terms} onChange={(event) => setManual({ ...manual, terms: event.target.value })}><option value="">Select payment terms</option>{PAYMENT_TERMS.map(term => <option key={term} value={term}>{term}</option>)}</select></label>
            </div>
            <div className="manual-items-title"><div><strong>Requested products</strong><span>We will use the description to match each product to the catalog.</span></div><button onClick={() => setManual({ ...manual, items: [...manual.items, emptyItem()] })}><Plus size={15} /> Add product</button></div>
            <div className="manual-item-list">
              <div className="manual-item-head"><span>DESCRIPTION *</span><span>QTY.</span><span>PRICE{manual.currency !== 'EUR' && manual.currency !== 'USD' && products.length > 0 && <em className="manual-price-note" title="Catalog prices exist in EUR and USD only">No catalog prices in {manual.currency}</em>}</span><span>AMOUNT</span><span /></div>
              {manual.items.map((item, index) => (
                <div className="manual-item" key={index}>
                  <ProductCombobox aria-label={`Product description ${index + 1}`} aria-required={index === 0 || undefined} aria-invalid={!!error && index === 0 && !manual.items.some(line => line.description.trim()) || undefined} aria-describedby={error ? "new-order-error" : undefined} value={item.description} products={products} currency={manual.currency} onChange={text => typeDescription(index, text)} onSelect={product => pickProduct(index, product)} placeholder={products.length ? 'Search by name or SKU, or type a product' : 'Requested product'} />
                  <Input id={`manual-qty-${index}`} aria-label={`Product quantity ${index + 1}`} aria-invalid={!!error && (!Number.isInteger(item.quantity) || item.quantity < 1) || undefined} aria-describedby={error ? "new-order-error" : undefined} type="number" min="1" value={item.quantity} onChange={(event) => updateItem(index, { quantity: Number(event.target.value) })} />
                  <Input aria-label={`Product price ${index + 1}`} aria-invalid={!!error && (!Number.isFinite(item.unit_price) || item.unit_price < 0) || undefined} aria-describedby={error ? "new-order-error" : undefined} type="number" min="0" step="0.01" value={item.unit_price} onChange={(event) => updateItem(index, { unit_price: Number(event.target.value), catalog_price: false })} />
                  <strong>{manual.currency} {(item.quantity * item.unit_price).toFixed(2)}</strong>
                  <button aria-label={`Remove product ${index + 1}`} disabled={manual.items.length === 1} onClick={() => setManual({ ...manual, items: manual.items.filter((_, itemIndex) => itemIndex !== index) })}><Trash2 size={15} /></button>
                </div>
              ))}
            </div>
          </div>
        )}

        {busy && <p className="operation-status" role="status">{mode==='pdf'?'Uploading PDF and extracting order details…':mode==='email'?'Extracting products and quantities from your email…':'Saving the order details…'} You will review catalog matches before calculation.</p>}
        {error && <p ref={errorRef} tabIndex={-1} role="alert" id="new-order-error" className="form-error">{error}</p>}
        <footer>
          {isAdmin && <PrioritySelect value={priority} disabled={busy} label="Priority of the new order" onChange={setPriority} />}
          <Button className="button button--ghost" disabled={busy} onClick={onClose}>Cancel</Button>
          <Button className="button button--accent" disabled={busy || (mode === 'pdf' && !file) || (mode === 'email' && !email.text.trim())} onClick={mode === 'pdf' ? submitPdf : mode === 'email' ? submitEmail : submitManual}>
            {busy ? <LoaderCircle className="spin" size={18} /> : mode === 'pdf' ? <ScanLine size={18} /> : <Check size={18} />}
            {busy ? 'Processing…' : mode === 'pdf' ? 'Process document' : mode === 'email' ? 'Extract and review order' : 'Create and review order'}
          </Button>
        </footer>
      </section>
      {lowValue && <LowOrderValueDialog total={lowValue.total} orderNumber={lowValue.orderNumber || undefined} alreadySaved={lowValue.kind === 'saved'}
        busy={lowValueBusy} error={lowValueError} onContinue={continueLowValue} onDiscard={abandonLowValue} onDismiss={dismissLowValue} />}
    </div>
  ), document.body)
}
