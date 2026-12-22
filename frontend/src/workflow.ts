import type { OrderSummary, PackingResult } from './types'
/** Order statuses, in workflow order. After Save & Finish the order follows its package on the Checklist. */
export const ORDER_STATUSES: { value: string; label: string }[] = [
  { value: 'needs_review', label: 'Needs review' },
  { value: 'ready', label: 'Validated' },
  { value: 'attention', label: 'Needs attention' },
  { value: 'packed', label: 'Packing ready' },
  { value: 'ready_to_pack', label: 'Ready to pack' },
  { value: 'boxed', label: 'Packed' },
  { value: 'waiting_for_courier', label: 'Waiting for courier' },
  { value: 'shipped', label: 'Shipped' },
]
/** Statuses that no longer need office work: the plan is done and the order is in (or past) the warehouse. */
export const SETTLED_STATUSES = new Set(['packed', 'ready_to_pack', 'boxed', 'waiting_for_courier', 'shipped'])

export function statusLabel(status: string) {
  const known = ORDER_STATUSES.find(item => item.value === status)?.label
  if (known) return known
  // A status this version does not list yet (e.g. a newer server): show it readably, not "Unknown status".
  const words = (status || '').replace(/[_-]+/g, ' ').trim()
  return words ? words.charAt(0).toUpperCase() + words.slice(1).toLowerCase() : 'Unknown status'
}
/** Statuses whose packing is done: their priority no longer moves them up the list. */
export const PACKED_STATUSES = new Set(['boxed', 'waiting_for_courier', 'shipped'])
/** High-priority orders still to pack. */
export const isPendingHighPriority = (order: Pick<OrderSummary, 'priority' | 'status'>) => order.priority === 'high' && !PACKED_STATUSES.has(order.status)

/** High-priority orders still to pack always come first; then the chosen key.
 *  'created' (default): the most recently created order first, by created_at, then by id. */
export function sortOrders(orders: OrderSummary[], key: string) {
  const created = (order: OrderSummary) => order.created_at ? Date.parse(order.created_at) || 0 : 0
  const urgent = (order: OrderSummary) => isPendingHighPriority(order) ? 0 : 1
  return [...orders].sort((a,b) => urgent(a) - urgent(b) || (key === 'customer' ? a.client.localeCompare(b.client) : key === 'utilization' ? (b.average_utilization ?? -1) - (a.average_utilization ?? -1) : key === 'number' ? a.order_number.localeCompare(b.order_number, undefined, {numeric:true}) : key === 'date' ? (b.order_date || '').localeCompare(a.order_date || '') || b.id - a.id : created(b) - created(a) || b.id - a.id))
}
export function prioritySuggestions(suggestions: PackingResult['suggestions']) {
  const priority: Record<string,number> = {warning:0,weight:1,space:2,info:3,success:4}
  return [...suggestions].sort((a,b)=>(priority[a.type] ?? 3)-(priority[b.type] ?? 3))
}
export interface RecommendationPreview {
  plan_id: number; source_item_id: number; quantity: number; description: string; amount: number; requires_pricing: boolean
  current_order_total: number; projected_order_total: number
  current_utilization: number; projected_utilization: number
  boxes: {sequence:number;box_code:string;quantity:number;current_utilization:number;projected_utilization:number}[]
  result: PackingResult
}
