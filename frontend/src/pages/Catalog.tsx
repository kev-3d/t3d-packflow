import { Badge } from '../components/ui/badge'
import { Input } from '../components/ui/input'
import { Button } from '../components/ui/button'
import { AlertTriangle, Box, FileSpreadsheet, LoaderCircle, PackagePlus, Pencil, Plus, Ruler, Search, Trash2, X } from 'lucide-react'
import { createPortal } from 'react-dom'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { useCurrentUser } from '../auth'
import { useDialogFocus } from '../hooks/useDialogFocus'
import { displaySku } from '../manualOrder'
import type { BoxType, Product } from '../types'
import { ProductThumb } from '../components/ProductThumb'
import { ProductCard } from '../components/ProductCard'

interface CatalogProps {
  products: Product[]
  boxes: BoxType[]
  onRefresh: () => void
  notify: (message: string, error?:boolean) => void
}

export function Catalog({ products, boxes, onRefresh, notify }: CatalogProps) {
  const { is_admin: isAdmin } = useCurrentUser()
  const [tab, setTab] = useState<'products' | 'boxes'>('products')
  const [query, setQuery] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [editing, setEditing] = useState<Product | BoxType | null>(null)
  const [busy, setBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const [toDelete, setToDelete] = useState<PendingDelete | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')

  const askDelete = (record: PendingDelete) => { setDeleteError(''); setToDelete(record) }
  const confirmDelete = async () => {
    if (!toDelete) return
    setDeleting(true); setDeleteError('')
    try {
      if (toDelete.type === 'products') await api.deleteProduct(toDelete.id)
      else await api.deleteBox(toDelete.id)
      notify(`${toDelete.label} deleted from the catalog.`)
      setToDelete(null)
      onRefresh()
    } catch (error) {
      setDeleteError(error instanceof Error ? error.message : 'The record could not be deleted.')
    } finally { setDeleting(false) }
  }

  const filteredProducts = useMemo(() => products.filter((product) =>
    `${product.name} ${displaySku(product.sku)}`.toLowerCase().includes(query.toLowerCase()),
  ), [products, query])
  const filteredBoxes = useMemo(() => boxes.filter((box) =>
    `${box.code} ${box.name}`.toLowerCase().includes(query.toLowerCase()),
  ), [boxes, query])

  const importFile = async (file?: File) => {
    if (!file) return
    setBusy(true)
    try {
      const result = await api.importCatalog(tab, file)
      const importedLabel = result.reference_workbook
        ? `${result.imported_products || 0} products and ${result.imported_boxes || 0} boxes imported`
        : `${result.imported} records imported`
      notify(`${importedLabel}${result.errors.length ? ` · ${result.errors.length} with errors` : ''}.`)
      onRefresh()
    } catch (error) {
      notify(error instanceof Error ? error.message : 'The file could not be imported.',true)
    } finally {
      setBusy(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  return (
    <div className="page catalog-page">
      <header className="page-header">
        <div><span className="eyebrow">MASTER DATA / CATALOG</span><h1>Products and boxes</h1><p>Accurate weights and dimensions make better packing plans.</p></div>
        <div className="catalog-health"><span>PACKING CATALOG</span><strong>{products.length + boxes.length} records</strong></div>
      </header>
      <div className="catalog-tabs" role="group" aria-label="Catalog type">
        <button aria-pressed={tab === 'products'} className={tab === 'products' ? 'active' : ''} onClick={() => setTab('products')}><PackagePlus size={18} /> Products <b>{products.length}</b></button>
        <button aria-pressed={tab === 'boxes'} className={tab === 'boxes' ? 'active' : ''} onClick={() => setTab('boxes')}><Box size={18} /> Box types <b>{boxes.length}</b></button>
      </div>
      <section className="panel data-panel catalog-panel">
        <div className="table-tools">
          <label><Search size={17} /><Input aria-label="Search the catalog" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={`Search ${tab === 'products' ? 'product or SKU' : 'box'}…`} /></label>
          {isAdmin && <div>
            <input ref={fileRef} type="file" accept=".xlsx,.xlsm" hidden onChange={(e) => importFile(e.target.files?.[0])} />
            <button disabled={busy} onClick={() => fileRef.current?.click()}><FileSpreadsheet size={16} /> {busy ? 'Importing…' : 'Import Excel'}</button>
            <Button className="button button--accent button--small" onClick={() => setShowForm(true)}><Plus size={16} /> {tab === 'products' ? 'Add product' : 'Add box'}</Button>
          </div>}
        </div>
        {!(tab === 'products' ? filteredProducts : filteredBoxes).length && <div className="empty-row">{query ? 'No matches. Try another name.' : 'Your catalog is empty.' + (isAdmin ? ' Add a record or import an Excel file.' : ' Ask an administrator to add records.')}</div>}
        {tab === 'products' ? (
          <div className="product-grid" role="list" aria-label="Product catalog">
            {filteredProducts.map((product) => (
              <div role="listitem" key={product.id}>
                <ProductCard product={product} isAdmin={isAdmin} onEdit={setEditing} onDelete={item => askDelete({ type: 'products', id: item.id, label: item.name })} />
              </div>
            ))}
          </div>
        ) : (
          <div className="catalog-table box-table" role="region" aria-label="Box catalog" tabIndex={0}>
            <div className="catalog-table-head"><span>BOX</span><span>INTERNAL DIMENSIONS</span><span>EMPTY WEIGHT</span><span>MAX. WEIGHT</span><span>VOLUME</span><span title="Theoretical number of 50 ml products that fit (reference)">50ML REF.</span><span title="Theoretical number of 250 ml products that fit (reference)">250ML REF.</span><span>STATUS</span></div>
            {filteredBoxes.map((box) => (
              <div key={box.id} className="catalog-row">
                <span><i className="box-icon-mini"><Box size={16} /></i><b>{box.code}</b><small>{box.name}</small></span>
                <span><Ruler size={15} /> {box.length_cm} × {box.width_cm} × {box.height_cm} cm</span>
                <span>{box.empty_weight_kg.toFixed(2)} kg</span><span>{box.max_weight_kg.toFixed(1)} kg</span>
                <span>{((box.length_cm * box.width_cm * box.height_cm) / 1000).toFixed(1)} L</span>
                <span>{box.reference_50ml ?? '—'}</span>
                <span>{box.reference_250ml ?? '—'}</span>
                <div className="catalog-row-end"><Badge className="status-pill status-pill--packed"><i />Active</Badge>{isAdmin && <><button type="button" className="row-delete-button row-edit-button" aria-label={`Edit box ${box.code}`} title="Edit box" onClick={() => setEditing(box)}><Pencil size={16} /></button><button type="button" className="row-delete-button" aria-label={`Delete box ${box.code}`} title="Delete box" onClick={() => askDelete({ type: 'boxes', id: box.id, label: box.code })}><Trash2 size={16} /></button></>}</div>
              </div>
            ))}
          </div>
        )}
      </section>
      {toDelete && <DeleteRecordDialog record={toDelete} busy={deleting} error={deleteError} onClose={() => setToDelete(null)} onConfirm={confirmDelete} />}
      {showForm && <CatalogForm type={tab} onClose={() => setShowForm(false)} onSaved={() => { setShowForm(false); notify('Record added to the catalog.'); onRefresh() }} />}
      {editing && <CatalogForm type={tab} record={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); notify('Changes saved.'); onRefresh() }} />}
    </div>
  )
}

interface PendingDelete { type: 'products' | 'boxes'; id: number; label: string }

function DeleteRecordDialog({ record, busy, error, onClose, onConfirm }: { record: PendingDelete; busy: boolean; error: string; onClose: () => void; onConfirm: () => void }) {
  const dialogRef = useDialogFocus<HTMLElement>(onClose, busy)
  const noun = record.type === 'products' ? 'product' : 'box type'
  const impact = record.type === 'products'
    ? 'Order lines that use it will need to be matched again before their next calculation. Saved packing plans are kept.'
    : 'It will no longer be used for new packing plans. Saved packing plans are kept.'
  return createPortal(
    <div className="modal-layer" role="dialog" aria-modal="true" aria-labelledby="delete-record-title" aria-describedby="delete-record-description">
      <button className="modal-backdrop" tabIndex={-1} aria-hidden="true" disabled={busy} onClick={onClose} aria-label="Cancel deletion" />
      <section className="upload-modal delete-orders-dialog" ref={dialogRef}>
        <header><div><span className="eyebrow">CATALOG / {record.type === 'products' ? 'PRODUCT' : 'BOX TYPE'}</span><h2 id="delete-record-title">Delete {record.label}?</h2></div><button className="icon-button" disabled={busy} onClick={onClose} aria-label="Close dialog"><X size={20} /></button></header>
        <div className="delete-orders-body"><AlertTriangle size={28} /><p id="delete-record-description">This will permanently remove the {noun} {record.label} from the catalog. {impact} This cannot be undone.</p></div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <footer><Button className="button button--ghost" disabled={busy} onClick={onClose}>Keep {noun}</Button><Button className="button button--danger" disabled={busy} onClick={onConfirm}>{busy ? <LoaderCircle className="spin" size={16} /> : <Trash2 size={16} />}{busy ? 'Deleting…' : `Delete ${noun}`}</Button></footer>
      </section>
    </div>, document.body,
  )
}

function CatalogForm({ type, record, onClose, onSaved }: { type: 'products' | 'boxes'; record?: Product | BoxType; onClose: () => void; onSaved: () => void }) {
  const product = type === 'products' ? record as Product | undefined : undefined
  const box = type === 'boxes' ? record as BoxType | undefined : undefined
  const noun = type === 'products' ? 'product' : 'box type'
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [imageFile, setImageFile] = useState<File | null>(null)
  const [removeImage, setRemoveImage] = useState(false)
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  useEffect(() => {
    if (!imageFile) { setImagePreview(null); return }
    const url = URL.createObjectURL(imageFile)
    setImagePreview(url)
    return () => URL.revokeObjectURL(url)
  }, [imageFile])
  const dialogRef = useDialogFocus<HTMLFormElement>(onClose, busy)
  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    const data = new FormData(event.currentTarget)
    const number = (name: string) => Number(data.get(name))
    const optionalInt = (name: string) => (data.get(name) === '' ? null : Number(data.get(name)))
    const optionalNumber = (name: string) => (String(data.get(name) ?? '').trim() === '' ? null : Number(data.get(name)))
    try {
      if (type === 'products') {
        // SKU: blank on a new product lets the price list assign it; blank on an edit clears it.
        const sku = String(data.get('sku') ?? '').trim()
        const payload = { name: data.get('name'), ...(sku || product ? { sku } : {}), length_cm: number('length'), width_cm: number('width'), height_cm: number('height'), weight_kg: number('weight'), rotation_allowed: product ? Boolean(product.rotation_allowed) : true, fragile: product ? Boolean(product.fragile) : false, ean: String(data.get('ean') ?? ''), tsca_name: String(data.get('tscaName') ?? ''), tsca_description: String(data.get('tscaDescription') ?? ''), price_usd: optionalNumber('priceUsd'), price_eur: optionalNumber('priceEur'), reseller_price_usd: optionalNumber('resellerUsd'), reseller_price_eur: optionalNumber('resellerEur') }
        const saved = product ? await api.updateProduct(product.id, payload) : await api.createProduct(payload)
        if (imageFile) await api.uploadProductImage(saved.id, imageFile)
        else if (removeImage && product?.image_updated_at) await api.deleteProductImage(product.id)
      } else {
        const payload = { code: data.get('code'), name: data.get('name'), length_cm: number('length'), width_cm: number('width'), height_cm: number('height'), empty_weight_kg: number('weight'), max_weight_kg: number('maxWeight'), reference_50ml: optionalInt('ref50'), reference_250ml: optionalInt('ref250') }
        if (box) await api.updateBox(box.id, payload)
        else await api.createBox(payload)
      }
      onSaved()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the record.')
      setBusy(false)
    }
  }
  return (
    <div className="modal-layer" role="dialog" aria-modal="true" aria-label={record ? `Edit ${noun}` : `New ${noun}`}>
      <button className="modal-backdrop" tabIndex={-1} aria-hidden="true" disabled={busy} onClick={onClose} aria-label="Close form" />
      <form ref={dialogRef} className="catalog-form" onSubmit={submit}>
        <header><div><span className="eyebrow">CATALOG / {record ? 'EDIT RECORD' : 'NEW RECORD'}</span><h2>{record ? `Edit ${noun}` : `New ${noun}`}</h2></div><button type="button" disabled={busy} className="icon-button" aria-label="Close form" onClick={onClose}><X /></button></header>
        <div className="form-grid">
          {type === 'boxes' && <label><span>Code</span><Input name="code" required placeholder="BX-01" defaultValue={box?.code} /></label>}
          <label><span>Name</span><Input name="name" required placeholder="Clear description" defaultValue={record?.name} /></label>
          {type === 'products' && <label><span>SKU</span><Input name="sku" maxLength={64} placeholder="e.g. MS2026" defaultValue={displaySku(product?.sku)} title="Supplier product code. Leave blank for no SKU." /></label>}
          <label><span>Length (cm)</span><Input name="length" type="number" step="0.01" min="0.01" required defaultValue={record?.length_cm} /></label>
          <label><span>Width (cm)</span><Input name="width" type="number" step="0.01" min="0.01" required defaultValue={record?.width_cm} /></label>
          <label><span>Height (cm)</span><Input name="height" type="number" step="0.01" min="0.01" required defaultValue={record?.height_cm} /></label>
          <label><span>{type === 'products' ? 'Weight (kg)' : 'Empty weight (kg)'}</span><Input name="weight" type="number" step="0.001" min={type === 'products' ? '0.001' : '0'} required defaultValue={product?.weight_kg ?? box?.empty_weight_kg} /></label>
          {type === 'products' && (
            <div className="form-grid__wide catalog-image-field">
              <span>Product image</span>
              <div>
                {imagePreview
                  ? <img className="product-thumb product-thumb--large" src={imagePreview} alt="New product image" />
                  : product && !removeImage ? <ProductThumb productId={product.id} version={product.image_updated_at} name={product.name} size="large" />
                  : <i className="product-thumb product-thumb--large product-cube" aria-hidden="true" />}
                <div>
                  <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" aria-label="Product image" disabled={busy} onChange={event => { setImageFile(event.target.files?.[0] ?? null); setRemoveImage(false) }} />
                  <small>PNG, JPEG, WebP or GIF up to 10 MB. Stored in the database, resized to 600 px.</small>
                  {product?.image_updated_at && !imageFile && <button type="button" className="link-button" disabled={busy} onClick={() => setRemoveImage(!removeImage)}>{removeImage ? 'Keep current image' : 'Remove image'}</button>}
                </div>
              </div>
            </div>
          )}
          {type === 'products' && (
            <fieldset className="form-grid__wide catalog-price-fields">
              <legend>Catalog prices <small>reference only: order lines keep the PO price</small></legend>
            <label><span>Price (USD $)</span><Input name="priceUsd" type="number" step="0.01" min="0" placeholder="Not set" defaultValue={product?.price_usd ?? ''} /></label>
            <label><span>Price (EUR €)</span><Input name="priceEur" type="number" step="0.01" min="0" placeholder="Not set" defaultValue={product?.price_eur ?? ''} /></label>
            <label><span>Reseller price (USD $)</span><Input name="resellerUsd" type="number" step="0.01" min="0" placeholder="Not set" defaultValue={product?.reseller_price_usd ?? ''} /></label>
            <label><span>Reseller price (EUR €)</span><Input name="resellerEur" type="number" step="0.01" min="0" placeholder="Not set" defaultValue={product?.reseller_price_eur ?? ''} /></label>
            </fieldset>
          )}
          {type === 'products' && <label><span>EAN (TSCA product number)</span><Input name="ean" maxLength={32} inputMode="numeric" placeholder="5350583000191" defaultValue={product?.ean ?? ''} /></label>}
          {type === 'products' && <label><span>TSCA declaration name</span><Input name="tscaName" maxLength={500} placeholder="Defaults to the product name" defaultValue={product?.tsca_name ?? ''} /></label>}
          {type === 'products' && <label className="form-grid__wide"><span>TSCA declaration description</span><textarea name="tscaDescription" rows={3} maxLength={4000} placeholder="Product description printed on the TSCA certification" defaultValue={product?.tsca_description ?? ''} /></label>}
          {type === 'boxes' && <label><span>Max. weight (kg)</span><Input name="maxWeight" type="number" step="0.01" min="0.01" required defaultValue={box?.max_weight_kg} /></label>}
          {type === 'boxes' && <label><span>50 ml reference (units)</span><Input name="ref50" type="number" step="1" min="0" defaultValue={box?.reference_50ml ?? ''} /></label>}
          {type === 'boxes' && <label><span>250 ml reference (units)</span><Input name="ref250" type="number" step="1" min="0" defaultValue={box?.reference_250ml ?? ''} /></label>}
        </div>
        {error && <p role="alert" className="form-error">{error}</p>}
        <footer><Button type="button" className="button button--ghost" disabled={busy} onClick={onClose}>Cancel</Button><Button className="button button--accent" disabled={busy}>{busy ? 'Saving…' : record ? 'Save changes' : 'Save record'}</Button></footer>
      </form>
    </div>
  )
}

