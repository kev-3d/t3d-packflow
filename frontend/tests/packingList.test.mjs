import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import ts from 'typescript'

async function loadModule(path) {
  const source = await readFile(new URL(path, import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } })
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)
}

const { compute, newBox, newLine, removeLine, nextBoxLabel } = await loadModule('../src/packingList.ts')

const line = (over = {}) => ({ id: 'L1', product_id: null, code: 'SKU-1', description: 'Bed adhesive', ean: '', quantity: 10,
  unit_weight_kg: 0.5, dims_cm: [5, 5, 10], ...over })
const box = (over = {}) => ({ id: 'B1', label: 'Box 1', box_type_id: null, box_code: 'S', dims_cm: [30, 20, 20], tare_kg: 0.4,
  packing_material_kg: 0.1, measured_gross_kg: null, allocations: { L1: 10 }, ...over })
const draft = (over = {}) => ({
  invoice_number: 'INV-1', invoice_date: '2026-12-01', reference: '', origin_country: 'Malta', destination_country: '',
  dispatch: '', packing_info: '', signatory_name: '', signatory_title: '', signatory_email: '', additional_info: '',
  exporter: { company: 'T3D', address: '', phone: '', contact: '' },
  consignee: { name: 'Client GmbH', address: '', contact: '', phone: '', email: '' },
  lines: [line()], boxes: [box()], ...over,
})

// Same cases as backend/tests/test_packing_list.py ComputeTests: both sides must agree.
test('complete list: no errors, estimated gross = products + tare + packing', () => {
  const r = compute(draft())
  assert.deepEqual(r.errors, [])
  assert.equal(r.boxes[0].net_kg, 5)
  assert.ok(Math.abs(r.boxes[0].gross_kg - 5.5) < 1e-9)
  assert.equal(r.boxes[0].measured, false)
  assert.ok(Math.abs(r.boxes[0].volume_m3 - 0.012) < 1e-12)
})

test('measured gross takes precedence', () => {
  const r = compute(draft({ boxes: [box({ measured_gross_kg: 6.2 })] }))
  assert.equal(r.boxes[0].gross_kg, 6.2)
  assert.equal(r.boxes[0].measured, true)
})

test('unassigned and over-allocated units block', () => {
  assert.ok(compute(draft({ boxes: [box({ allocations: { L1: 7 } })] })).errors.includes('SKU-1: 3 unassigned.'))
  const over = compute(draft({ boxes: [box({ allocations: { L1: 7 } }), box({ id: 'B2', label: 'Box 2', allocations: { L1: 5 } })] }))
  assert.ok(over.errors.includes('SKU-1: over-allocated by 2.'))
})

test('missing header, weight and tare block; totals become unknown', () => {
  const r = compute(draft({ invoice_number: '', lines: [line({ unit_weight_kg: null })], boxes: [box({ tare_kg: null })] }))
  assert.ok(r.errors.includes('Enter the invoice number.'))
  assert.ok(r.errors.includes('SKU-1: enter the unit weight.'))
  assert.equal(r.totals.gross_kg, null)
})

test('fit warnings do not block', () => {
  const r = compute(draft({ lines: [line({ dims_cm: [50, 5, 5] })] }))
  assert.deepEqual(r.errors, [])
  assert.ok(r.warnings.some(w => w.includes('larger than this box')))
})

test('capacity warning uses the box type reference', () => {
  const d = draft({ lines: [line({ product_id: 7 })], boxes: [box({ box_type_id: 3 })] })
  const context = { box_capacities: { 3: { b50: 8 } }, products: { 7: { sku: 'X', family: 'b50' } } }
  assert.ok(compute(d, context).warnings.some(w => w.includes('reference capacity')))
})

test('helpers: new ids and labels do not collide; removing a line clears its allocations', () => {
  const d = draft()
  assert.equal(newBox(d.boxes).id, 'B2')
  assert.equal(nextBoxLabel([box({ label: 'Box 2' })]), 'Box 3')
  assert.equal(newLine(d.lines).id, 'L2')
  const removed = removeLine(d, 'L1')
  assert.deepEqual(removed.lines, [])
  assert.deepEqual(removed.boxes[0].allocations, {})
})
