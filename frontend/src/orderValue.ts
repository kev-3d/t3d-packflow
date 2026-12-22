/** Purchase orders below this value (EUR) need an explicit confirmation before they are created. */
export const MIN_ORDER_VALUE_EUR = 1000

interface PricedOrder {
  currency: string
  total_amount?: number | null
  items?: { quantity: number; unit_price: number; amount?: number | null }[]
}

/** The order total: the stated total, or the sum of its lines when no total was given. */
export function orderTotal(order: PricedOrder): number {
  if (order.total_amount && order.total_amount > 0) return order.total_amount
  return (order.items || []).reduce((sum, item) => sum + (item.amount || item.quantity * item.unit_price), 0)
}

/**
 * Whether a new order must be confirmed because its value is under the EUR minimum.
 * Only EUR orders are checked (no exchange rates are available). `priced: false` skips orders whose
 * prices are not known yet (e.g. extracted from an email without prices), where the total is meaningless.
 */
export function isBelowMinimumValue(currency: string, total: number, priced = true): boolean {
  return currency.trim().toUpperCase() === 'EUR' && priced && total < MIN_ORDER_VALUE_EUR
}

export const formatEur = (value: number) =>
  `EUR ${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
