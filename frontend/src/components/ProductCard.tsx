import { Trash2 } from 'lucide-react'
import { displaySku } from '../manualOrder'
import type { Product } from '../types'
import { ProductThumb } from './ProductThumb'

const FAMILY_LABELS: Record<string, string> = {
  '50ml': '50 ml',
  '120ml': '120 ml',
  '10ml': '10 ml',
  glide_250ml: 'Glide 250 ml',
  glide_kit: 'Glide kit',
  prokits: 'Pro Kit',
}

const trimNumber = (value: number) => Number(value.toFixed(2)).toString()
const money = (value: number | null | undefined, currency: 'USD' | 'EUR') =>
  typeof value === 'number' ? new Intl.NumberFormat('en-US', { style: 'currency', currency }).format(value) : null

/** One price line: USD and EUR side by side; a missing currency shows as a dash. */
function PriceLine({ label, usd, eur, primary }: { label: string; usd?: number | null; eur?: number | null; primary?: boolean }) {
  const dollars = money(usd, 'USD')
  const euros = money(eur, 'EUR')
  return (
    <div className={`product-card__price${primary ? ' product-card__price--primary' : ''}`}>
      <dt>{label}</dt>
      <dd>
        {dollars || euros
          ? <><span>{dollars ?? '—'}</span><span className="product-card__price-sep" aria-hidden="true">·</span><span>{euros ?? '—'}</span></>
          : <span className="product-card__price-missing">Not set</span>}
      </dd>
    </div>
  )
}

interface Props {
  product: Product
  isAdmin: boolean
  onEdit: (product: Product) => void
  onDelete: (product: Product) => void
}

/** Catalog card: photo with its family badge, name and specs, list and reseller prices (USD · EUR). */
export function ProductCard({ product, isAdmin, onEdit, onDelete }: Props) {
  const volumeL = (product.length_cm * product.width_cm * product.height_cm) / 1000
  const family = product.capacity_family ? FAMILY_LABELS[product.capacity_family] ?? product.capacity_family : ''
  const description = product.tsca_description?.trim()
    || `${trimNumber(product.length_cm)} × ${trimNumber(product.width_cm)} × ${trimNumber(product.height_cm)} cm packed size.`
  const sku = displaySku(product.sku)
  return (
    <article className="product-card" aria-labelledby={`product-card-${product.id}`}>
      <div className="product-card__media">
        <ProductThumb productId={product.id} version={product.image_updated_at} name={product.name} size="hero" />
        {family && <span className="product-card__badge">{family}</span>}
        {isAdmin && (
          <button type="button" className="product-card__delete" onClick={() => onDelete(product)} aria-label={`Delete product ${product.name}`} title="Delete product">
            <Trash2 size={16} />
          </button>
        )}
      </div>
      <div className="product-card__body">
        <h3 id={`product-card-${product.id}`}>{product.name}</h3>
        <p className="product-card__sku"><span>SKU</span> {sku ? <b>{sku}</b> : <span aria-label="No SKU">—</span>}</p>
        <p className="product-card__description">{description}</p>
        <ul className="product-card__specs" aria-label="Packing data">
          <li>{trimNumber(product.length_cm)} × {trimNumber(product.width_cm)} × {trimNumber(product.height_cm)} cm</li>
          <li>{product.weight_kg.toFixed(3)} kg</li>
          <li>{volumeL < 1 ? volumeL.toFixed(2) : volumeL.toFixed(1)} L</li>
          {product.ean && <li>EAN {product.ean}</li>}
        </ul>
        <div className="product-card__footer">
          <dl className="product-card__prices">
            <PriceLine label="Price" usd={product.price_usd} eur={product.price_eur} primary />
            <PriceLine label="Reseller price" usd={product.reseller_price_usd} eur={product.reseller_price_eur} />
          </dl>
          {isAdmin && <button type="button" className="product-card__edit" onClick={() => onEdit(product)} aria-label={`Edit product ${product.name}`}>Edit</button>}
        </div>
      </div>
    </article>
  )
}
