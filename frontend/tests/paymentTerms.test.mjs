import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import ts from 'typescript'

const source = await readFile(new URL('../src/paymentTerms.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } })
const { PAYMENT_TERMS, termsOptions } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

test('no terms on the PO: the dropdown offers the standard list only', () => {
  assert.deepEqual(termsOptions(''), [...PAYMENT_TERMS])
  assert.deepEqual(termsOptions('   '), [...PAYMENT_TERMS])
})

test('terms from the PO that are in the list are selected without duplicates', () => {
  assert.deepEqual(termsOptions('30 days'), [...PAYMENT_TERMS])
})

test('terms from the PO outside the list are kept as the first option', () => {
  const options = termsOptions(' Net 60 EOM ')
  assert.equal(options[0], 'Net 60 EOM')
  assert.equal(options.length, PAYMENT_TERMS.length + 1)
})
