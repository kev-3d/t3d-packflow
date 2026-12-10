import type { Client, Product } from './types'

export interface ManualItem {
  description: string
  quantity: number
  unit_price: number
  /** Supplier SKU of the catalog product picked for this line. */
  sku_raw?: string
  /** True while the price is the catalog price (not typed), so a currency change can re-price it. */
  catalog_price?: boolean
}

/** Codes the app generates for products without a real SKU; they are never shown as a SKU. */
export const INTERNAL_SKU = /^PRODUCT-[0-9A-F]{10}$/

/** The product's real SKU, or '' when it only has a generated internal code. */
export function displaySku(sku?: string | null): string {
  const value = (sku || '').trim()
  return value && !INTERNAL_SKU.test(value) ? value : ''
}

/** Catalog list price (MSRP) in the order currency: EUR or USD; null when not set or for other currencies. */
export function catalogPrice(product: Product, currency: string): number | null {
  const code = currency.trim().toUpperCase()
  const price = code === 'EUR' ? product.price_eur : code === 'USD' ? product.price_usd : null
  return typeof price === 'number' && Number.isFinite(price) && price >= 0 ? price : null
}

/** Case-, accent- and spacing-insensitive form used to compare names. */
export const normalizeName = (value: string) =>
  value.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()

/** Records whose name contains the query; names starting with it come first. An empty query lists them by name. */
export function matchByName<T>(records: T[], nameOf: (record: T) => string, query: string, limit = 8): T[] {
  const needle = normalizeName(query)
  const byName = (a: T, b: T) => nameOf(a).localeCompare(nameOf(b))
  if (!needle) return [...records].sort(byName).slice(0, limit)
  const scored = records
    .map(record => ({ record, at: normalizeName(nameOf(record)).indexOf(needle) }))
    .filter(entry => entry.at >= 0)
  scored.sort((a, b) => Number(a.at !== 0) - Number(b.at !== 0) || byName(a.record, b.record))
  return scored.slice(0, limit).map(entry => entry.record)
}

/** The record whose name equals the text once normalized, if any. */
export function findByName<T>(records: T[], nameOf: (record: T) => string, text: string): T | undefined {
  const needle = normalizeName(text)
  if (!needle) return undefined
  return records.find(record => normalizeName(nameOf(record)) === needle)
}

const productName = (product: Product) => product.name
const activeProducts = (products: Product[]) => products.filter(product => product.active !== 0)

/** Active catalog products whose name or SKU contains the query; matches at the start come first. */
export function matchProducts(products: Product[], query: string, limit = 8): Product[] {
  const needle = normalizeName(query)
  const active = activeProducts(products)
  if (!needle) return matchByName(active, productName, query, limit)
  const scored = active
    .map(product => {
      const inName = normalizeName(product.name).indexOf(needle)
      const inSku = normalizeName(displaySku(product.sku)).indexOf(needle)
      const hits = [inName, inSku].filter(at => at >= 0)
      return { product, rank: hits.length ? Math.min(...hits.map(at => Number(at !== 0))) : -1 }
    })
    .filter(entry => entry.rank >= 0)
  scored.sort((a, b) => a.rank - b.rank || a.product.name.localeCompare(b.product.name))
  return scored.slice(0, limit).map(entry => entry.product)
}

/** The active catalog product named exactly like the text (normalized), or whose SKU it is. */
export function findCatalogProduct(products: Product[], text: string): Product | undefined {
  const active = activeProducts(products)
  const byName = findByName(active, productName, text)
  if (byName) return byName
  const sku = text.trim().toUpperCase()
  return sku ? active.find(product => displaySku(product.sku).toUpperCase() === sku) : undefined
}

/**
 * Fill a manual line from a catalog product: exact catalog name, its SKU and its MSRP in the order
 * currency. Without a catalog price for that currency the current price is kept. Quantity is kept.
 */
export function applyCatalogProduct(item: ManualItem, product: Product, currency: string): ManualItem {
  const price = catalogPrice(product, currency)
  return {
    ...item, description: product.name, sku_raw: displaySku(product.sku) || undefined,
    ...(price === null ? { catalog_price: false } : { unit_price: price, catalog_price: true }),
  }
}

/** After a currency change, re-price the lines still on their catalog price; typed prices are kept.
 * A line with no catalog price in the new currency is cleared to 0 rather than keep a price in another currency. */
export function repriceForCurrency(items: ManualItem[], products: Product[], currency: string): ManualItem[] {
  return items.map(item => {
    if (!item.catalog_price) return item
    const product = findCatalogProduct(products, item.description)
    const price = product ? catalogPrice(product, currency) : null
    return price === null ? { ...item, unit_price: 0, catalog_price: false } : { ...item, unit_price: price }
  })
}

const clientName = (client: Client) => client.customer

/** Saved clients whose name contains the query; names starting with it come first. */
export const matchClients = (clients: Client[], query: string, limit = 8) => matchByName(clients, clientName, query, limit)

/**
 * The saved client this name links to. Uses the backend's own rule, lower(trim(customer)), so "Known client"
 * is only shown when the order will really be linked (accents and inner spacing must match).
 */
export function findClient(clients: Client[], name: string): Client | undefined {
  const needle = name.trim().toLowerCase()
  if (!needle) return undefined
  return clients.find(client => client.customer.trim().toLowerCase() === needle)
}

/** Delivery address to suggest for a client: its shipping address, else its main address. Never replaces typed text. */
export function suggestedDeliveryAddress(current: string, client: Client): string {
  if (current.trim()) return current
  return client.shipping_address?.trim() || client.address?.trim() || ''
}
