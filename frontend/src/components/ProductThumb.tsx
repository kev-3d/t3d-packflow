import { useEffect, useState } from 'react'
import { api } from '../api'

// Object URLs per product and image version, shared by every thumbnail on the page.
const cache = new Map<string, Promise<string | null>>()

function imageUrl(productId: number, version: string): Promise<string | null> {
  const key = `${productId}:${version}`
  let pending = cache.get(key)
  if (!pending) {
    pending = api.productImage(productId).catch(() => null)
    cache.set(key, pending)
  }
  return pending
}

/** Product photo stored in the database, or the generic product icon when there is none. */
export function ProductThumb({ productId, version, name, size = 'small' }: { productId: number; version?: string | null; name: string; size?: 'small' | 'large' | 'card' | 'hero' }) {
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    let active = true
    setSrc(null)
    if (version) imageUrl(productId, version).then(url => { if (active) setSrc(url) })
    return () => { active = false }
  }, [productId, version])
  const className = `product-thumb product-thumb--${size}`
  return src
    ? <img className={className} src={src} alt={name} loading="lazy" />
    : <i className={`${className} product-cube`} aria-hidden="true" />
}
