/** Payment terms offered when an order is entered by hand (stored as the order's `terms` text). */
export const PAYMENT_TERMS = [
  '15 days',
  '15 days net',
  '30 days',
  '30% pre-payment and 70% on shipment',
  '45 days',
  '50% pre-payment, 50% on delivery',
  '7 days',
  '90 days',
  'Amazon 60 days',
  'Amazon UK 2%',
  'Pre-payment',
  'Immediate payment'
] as const

/** Dropdown options for an order's terms. Terms read from the PO that are not in the list are
 * kept as the first option, so the extracted value is shown and saved unchanged. */
export function termsOptions(current: string): string[] {
  const value = current.trim()
  const list: string[] = [...PAYMENT_TERMS]
  return value && !list.includes(value) ? [value, ...list] : list
}
