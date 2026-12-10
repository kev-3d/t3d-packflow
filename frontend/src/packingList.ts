/**
 * Editable packing list: invoice lines, physical boxes and the units of each line in each box.
 * Mirrors backend/app/packing_list.py (`compute`) so the editor shows weights, blocking errors
 * and fit warnings while typing. The backend repeats the checks when a list is finalized.
 */

export type Dims = [number | null, number | null, number | null]

export interface PackingListLine {
  id: string
  product_id: number | null
  code: string
  description: string
  ean: string
  quantity: number
  unit_weight_kg: number | null
  dims_cm: Dims
}

export interface PackingListBox {
  id: string
  label: string
  box_type_id: number | null
  box_code: string
  dims_cm: Dims
  tare_kg: number | null
  packing_material_kg: number
  measured_gross_kg: number | null
  /** Units per line id. */
  allocations: Record<string, number>
}

export interface PackingListDraft {
  invoice_number: string
  invoice_date: string
  reference: string
  exporter: { company: string; address: string; phone: string; contact: string }
  consignee: { name: string; address: string; contact: string; phone: string; email: string }
  origin_country: string
  destination_country: string
  dispatch: string
  packing_info: string
  signatory_name: string
  signatory_title: string
  /** Printed under the signatory; defaults to the signed-in user's e-mail. */
  signatory_email: string
  additional_info: string
  lines: PackingListLine[]
  boxes: PackingListBox[]
}

/** Shared choices for the signatory fields: authorized people and job titles. */
export interface SignatoryOptions {
  names: string[]
  titles: string[]
}

/** Box type capacities and product SKU / family, for the capacity warning (keys are ids as strings). */
export interface PackingListContext {
  box_capacities: Record<string, Record<string, number>>
  products: Record<string, { sku: string; family: string }>
}

export interface BoxStats {
  id: string
  quantity: number
  net_kg: number | null
  estimated_gross_kg: number | null
  gross_kg: number | null
  measured: boolean
  volume_m3: number | null
  warnings: string[]
}

export interface PackingListResult {
  boxes: BoxStats[]
  remaining: Record<string, number>
  totals: {
    boxes: number
    invoice_units: number
    assigned_units: number
    unassigned_units: number
    net_kg: number | null
    gross_kg: number | null
    volume_m3: number | null
  }
  errors: string[]
  warnings: string[]
}

export interface PackingListState extends PackingListResult {
  saved: boolean
  final: boolean
  revision: number | null
  updated_at: string | null
  updated_by: string | null
  plan_complete: boolean
  draft: PackingListDraft
  context: PackingListContext
}

const EPS = 1e-9
const positive = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0
const nonNegative = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && v >= 0
const allPositive = (dims: Dims) => dims.every(positive)
const fmt = (n: number) => (Number.isInteger(n) ? String(n) : String(Number(n.toFixed(6))))

/** Parse a number input: blank -> null. */
export const numberOrNull = (text: string): number | null => (text.trim() === '' ? null : Number(text))

export function nextId(prefix: 'L' | 'B', taken: { id: string }[]): string {
  let n = taken.length + 1
  while (taken.some(item => item.id === `${prefix}${n}`)) n++
  return `${prefix}${n}`
}

export function nextBoxLabel(boxes: PackingListBox[]): string {
  let n = boxes.length + 1
  while (boxes.some(box => box.label.trim().toLowerCase() === `box ${n}`)) n++
  return `Box ${n}`
}

export function newBox(boxes: PackingListBox[]): PackingListBox {
  return { id: nextId('B', boxes), label: nextBoxLabel(boxes), box_type_id: null, box_code: '', dims_cm: [null, null, null],
    tare_kg: null, packing_material_kg: 0, measured_gross_kg: null, allocations: {} }
}

export function newLine(lines: PackingListLine[]): PackingListLine {
  return { id: nextId('L', lines), product_id: null, code: '', description: '', ean: '', quantity: 1,
    unit_weight_kg: null, dims_cm: [null, null, null] }
}

/** Remove a line and its units from every box. */
export function removeLine(draft: PackingListDraft, lineId: string): PackingListDraft {
  return {
    ...draft,
    lines: draft.lines.filter(line => line.id !== lineId),
    boxes: draft.boxes.map(box => {
      if (!(lineId in box.allocations)) return box
      const allocations = { ...box.allocations }
      delete allocations[lineId]
      return { ...box, allocations }
    }),
  }
}

function capacityShare(box: PackingListBox, lines: Map<string, PackingListLine>, context?: PackingListContext): number {
  const caps = box.box_type_id === null ? undefined : context?.box_capacities[String(box.box_type_id)]
  if (!caps) return 0
  let share = 0
  for (const [lineId, quantity] of Object.entries(box.allocations)) {
    const productId = lines.get(lineId)?.product_id
    const product = productId === null || productId === undefined ? undefined : context?.products[String(productId)]
    const cap = (product && (caps[product.sku] || caps[product.family])) || 0
    if (cap) share += quantity / cap
  }
  return share
}

export function boxStats(box: PackingListBox, lines: Map<string, PackingListLine>, context?: PackingListContext): BoxStats {
  const contents = Object.entries(box.allocations)
    .filter(([lineId, qty]) => qty > 0 && lines.has(lineId))
    .map(([lineId, qty]) => [lines.get(lineId) as PackingListLine, qty] as const)
  const quantity = contents.reduce((sum, [, qty]) => sum + qty, 0)
  const weightsKnown = contents.every(([line]) => positive(line.unit_weight_kg))
  const net = weightsKnown ? contents.reduce((sum, [line, qty]) => sum + (line.unit_weight_kg as number) * qty, 0) : null
  const estimated = net !== null && nonNegative(box.tare_kg) ? net + box.tare_kg + box.packing_material_kg : null
  const measured = box.measured_gross_kg
  const volume = allPositive(box.dims_cm) ? (box.dims_cm as number[]).reduce((a, b) => a * b, 1) / 1_000_000 : null

  const warnings: string[] = []
  if (contents.some(([line]) => !allPositive(line.dims_cm))) warnings.push('Some product dimensions are missing. Check physical fit manually.')
  const known = contents.filter(([line]) => allPositive(line.dims_cm))
  if (volume !== null) {
    const productsVolume = known.reduce((sum, [line, qty]) => sum + (line.dims_cm as number[]).reduce((a, b) => a * b, 1) * qty / 1_000_000, 0)
    if (productsVolume > volume + EPS) warnings.push("The products' volume exceeds the box volume.")
    const inside = [...(box.dims_cm as number[])].sort((a, b) => a - b)
    if (known.some(([line]) => [...(line.dims_cm as number[])].sort((a, b) => a - b).some((v, i) => v > inside[i])))
      warnings.push('At least one product is larger than this box in every orientation.')
  }
  if (capacityShare(box, lines, context) > 1 + EPS) warnings.push("The contents exceed this box type's reference capacity.")
  if (measured !== null && net !== null && measured < net + (box.tare_kg ?? 0) - EPS)
    warnings.push('Measured gross is below products plus empty box. Recheck the weights.')

  return { id: box.id, quantity, net_kg: net, estimated_gross_kg: estimated, gross_kg: measured ?? estimated,
    measured: measured !== null, volume_m3: volume, warnings }
}

export function compute(draft: PackingListDraft, context?: PackingListContext): PackingListResult {
  const lines = new Map(draft.lines.map(line => [line.id, line]))
  const remaining: Record<string, number> = {}
  for (const line of draft.lines)
    remaining[line.id] = line.quantity - draft.boxes.reduce((sum, box) => sum + (box.allocations[line.id] || 0), 0)
  const stats = draft.boxes.map(box => boxStats(box, lines, context))

  const errors: string[] = []
  if (!draft.invoice_number.trim()) errors.push('Enter the invoice number.')
  if (!draft.invoice_date.trim()) errors.push('Enter the invoice date.')
  if (!draft.consignee.name.trim()) errors.push('Enter the consignee.')
  if (!draft.lines.length) errors.push('Add at least one invoice line.')
  for (const line of draft.lines) {
    const name = line.code || line.description || 'Line'
    if (!Number.isInteger(line.quantity) || line.quantity <= 0) errors.push(`${name}: the invoice quantity must be a positive whole number.`)
    if (!line.description.trim()) errors.push(`${name}: enter a description.`)
    if (!positive(line.unit_weight_kg)) errors.push(`${name}: enter the unit weight.`)
    if (remaining[line.id] > 0) errors.push(`${name}: ${fmt(remaining[line.id])} unassigned.`)
    else if (remaining[line.id] < 0) errors.push(`${name}: over-allocated by ${fmt(-remaining[line.id])}.`)
  }
  if (!draft.boxes.length) errors.push('Add at least one box.')
  const labels = new Set<string>()
  draft.boxes.forEach((box, index) => {
    const label = box.label.trim()
    if (!label || labels.has(label.toLowerCase())) errors.push('Each box needs a unique, non-empty label.')
    labels.add(label.toLowerCase())
    const name = label || 'Box'
    if (!allPositive(box.dims_cm) || !nonNegative(box.tare_kg)) errors.push(`${name}: choose a box type or enter its dimensions and empty weight.`)
    if (!stats[index].quantity) errors.push(`${name}: the box has no contents.`)
  })

  const total = (key: 'net_kg' | 'gross_kg' | 'volume_m3') =>
    stats.some(stat => stat[key] === null) ? null : stats.reduce((sum, stat) => sum + (stat[key] as number), 0)
  return {
    boxes: stats,
    remaining,
    totals: {
      boxes: draft.boxes.length,
      invoice_units: draft.lines.reduce((sum, line) => sum + line.quantity, 0),
      assigned_units: stats.reduce((sum, stat) => sum + stat.quantity, 0),
      unassigned_units: Object.values(remaining).reduce((sum, v) => sum + Math.max(0, v), 0),
      net_kg: total('net_kg'), gross_kg: total('gross_kg'), volume_m3: total('volume_m3'),
    },
    errors: [...new Set(errors)],
    warnings: draft.boxes.flatMap((box, index) => stats[index].warnings.map(w => `${box.label || 'Box'}: ${w}`)),
  }
}

export const kg = (value: number | null, digits = 2) => (value === null ? '—' : value.toFixed(digits))
