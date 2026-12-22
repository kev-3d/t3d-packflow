import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import ts from 'typescript'

async function loadModule(path) {
  const source = await readFile(new URL(path, import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } })
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)
}
const { formatDate, formatDateTime, parseDisplayDate, maskDisplayDate } = await loadModule('../src/dates.ts')

test('calendar dates are shown as dd/mm/yyyy without a time-zone shift', () => {
  assert.equal(formatDate('2026-12-04'), '04/12/2026')
  assert.equal(formatDate('2026-01-31'), '31/01/2026')
  assert.equal(formatDate(new Date(2026, 11, 4)), '04/12/2026')
  assert.equal(formatDate(''), '')
  assert.equal(formatDate(null), '')
  assert.equal(formatDate('not a date'), 'not a date')
})

test('timestamps are shown as dd/mm/yyyy HH:mm in local time', () => {
  const local = new Date(2026, 11, 4, 9, 5)
  assert.equal(formatDateTime(local), '04/12/2026 09:05')
  assert.equal(formatDateTime(local.toISOString()), '04/12/2026 09:05')
  assert.equal(formatDateTime(undefined), '')
})

test('typed dd/mm/yyyy dates become ISO, and impossible dates are rejected', () => {
  assert.equal(parseDisplayDate('04/12/2026'), '2026-12-04')
  assert.equal(parseDisplayDate('4/2/2026'), '2026-02-04')
  assert.equal(parseDisplayDate('31/02/2026'), null)
  assert.equal(parseDisplayDate('12/31/2026'), null)  // mm/dd is not accepted
  assert.equal(parseDisplayDate('2026-12-04'), null)
  assert.equal(parseDisplayDate(''), null)
})

test('the mask inserts the slashes while typing', () => {
  assert.equal(maskDisplayDate('04'), '04')
  assert.equal(maskDisplayDate('0412'), '04/12')
  assert.equal(maskDisplayDate('04122026'), '04/12/2026')
  assert.equal(maskDisplayDate('04/12/2026999'), '04/12/2026')
  assert.equal(maskDisplayDate('ab'), '')
})
