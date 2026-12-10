import { catalogPrice, displaySku, findCatalogProduct, matchProducts } from '../manualOrder'
import type { Product } from '../types'
import { SearchCombobox, type ComboboxInputProps } from './SearchCombobox'

interface Props extends ComboboxInputProps {
  value: string
  products: Product[]
  /** Order currency: the option shows the catalog price (MSRP) in it. */
  currency: string
  /** SKU already known for this line (e.g. read from the PDF): it also counts as a catalog match. */
  sku?: string
  onChange: (text: string) => void
  onSelect: (product: Product) => void
}

/** "MO2016 · EUR 15.00": the SKU and the MSRP that picking the option will fill in. */
const optionDetails = (product: Product, currency: string) => {
  const price = catalogPrice(product, currency)
  return [displaySku(product.sku), price === null ? 'No price' : `${currency} ${price.toFixed(2)}`].filter(Boolean).join(' · ')
}

/** Product field with a catalog dropdown; picking an option fills the exact catalog name so it matches on save. */
export function ProductCombobox({ value, products, currency, sku, ...props }: Props) {
  return <SearchCombobox {...props} value={value} options={matchProducts(products, value)}
    matched={products.length ? Boolean(findCatalogProduct(products, value) || (sku && findCatalogProduct(products, sku))) : null}
    optionKey={product => product.id} optionLabel={product => product.name} optionMeta={product => optionDetails(product, currency)} listLabel="Catalog products"
    matchText={{ label: 'In catalog', title: 'Matches a catalog product' }}
    missingText={{ label: 'Not in catalog', title: 'Not found in the catalog — check the spelling or pick from the list' }} />
}
