import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import ts from 'typescript'

async function loadModule(path) {
  const source = await readFile(new URL(path, import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } })
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)
}
const { statusLabel, ORDER_STATUSES, SETTLED_STATUSES } = await loadModule('../src/workflow.ts')

test('order statuses follow the package on the Checklist', () => {
  assert.equal(statusLabel('packed'), 'Packing ready')
  assert.equal(statusLabel('ready_to_pack'), 'Ready to pack')
  assert.equal(statusLabel('boxed'), 'Packed')
  assert.equal(statusLabel('waiting_for_courier'), 'Waiting for courier')
  assert.equal(statusLabel('shipped'), 'Shipped')
  for (const status of ['packed', 'ready_to_pack', 'boxed', 'waiting_for_courier', 'shipped']) assert.ok(SETTLED_STATUSES.has(status))
  assert.ok(!SETTLED_STATUSES.has('needs_review'))
  assert.equal(new Set(ORDER_STATUSES.map(s => s.value)).size, ORDER_STATUSES.length)
})

test('a status this version does not know is still readable', () => {
  // e.g. a newer server answering an older page still open in the browser
  assert.equal(statusLabel('out_for_delivery'), 'Out for delivery')
  assert.equal(statusLabel('ON-HOLD'), 'On hold')
  assert.equal(statusLabel(''), 'Unknown status')
  assert.equal(statusLabel(undefined), 'Unknown status')
})
