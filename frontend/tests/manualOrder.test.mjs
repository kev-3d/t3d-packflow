import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import ts from 'typescript'

async function loadModule(path) {
  const source = await readFile(new URL(path, import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } })
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)
}
const { matchProducts, findCatalogProduct, applyCatalogProduct, repriceForCurrency, displaySku, matchClients, findClient, suggestedDeliveryAddress } = await loadModule('../src/manualOrder.ts')

const product = (id, name, price_eur = 0, active = 1) => ({ id, name, price_eur, active, length_cm: 1, width_cm: 1, height_cm: 1, weight_kg: 1, rotation_allowed: 1, fragile: 0 })
const catalog = [
  product(1, 'Magigoo Pro PA', 10),
  product(2, 'Glide kit Magigoo', 25),
  product(3, 'Válvula sanitaria', 4.5),
  product(4, 'Magigoo HT', 20),
  product(5, 'Magigoo retired', 9, 0),
]

test('matching is case/accent-insensitive, skips inactive products and ranks prefix matches first', () => {
  assert.deepEqual(matchProducts(catalog, 'magi').map(p => p.id), [4, 1, 2])
  assert.deepEqual(matchProducts(catalog, 'VALVULA').map(p => p.id), [3])
  assert.deepEqual(matchProducts(catalog, 'nothing'), [])
})

test('an empty query lists active products by name, up to the limit', () => {
  assert.deepEqual(matchProducts(catalog, '  ', 2).map(p => p.name), ['Glide kit Magigoo', 'Magigoo HT'])
})

test('exact catalog name is found regardless of case, accents and spacing', () => {
  assert.equal(findCatalogProduct(catalog, '  magigoo   pro pa ')?.id, 1)
  assert.equal(findCatalogProduct(catalog, 'valvula sanitaria')?.id, 3)
  assert.equal(findCatalogProduct(catalog, 'Magigoo Pro'), undefined)
  assert.equal(findCatalogProduct(catalog, 'Magigoo retired'), undefined)
  assert.equal(findCatalogProduct(catalog, ''), undefined)
})

test('picking a product fills the exact name, its SKU and its MSRP in the order currency; quantity is kept', () => {
  const ht = { ...catalog[3], sku: 'MHT2019', price_usd: 51 }
  assert.deepEqual(applyCatalogProduct({ description: 'magi', quantity: 7, unit_price: 0 }, ht, 'EUR'),
    { description: 'Magigoo HT', quantity: 7, unit_price: 20, sku_raw: 'MHT2019', catalog_price: true })
  assert.equal(applyCatalogProduct({ description: 'x', quantity: 1, unit_price: 0 }, ht, 'usd').unit_price, 51)
  // No catalog price for that currency (GBP) or not set: the current price is kept.
  assert.equal(applyCatalogProduct({ description: 'x', quantity: 1, unit_price: 3 }, ht, 'GBP').unit_price, 3)
  assert.equal(applyCatalogProduct({ description: 'x', quantity: 1, unit_price: 3 }, { ...product(9, 'No price'), price_eur: null }, 'EUR').unit_price, 3)
})

const withSkus = [
  { ...product(11, 'Magigoo Original', 15), sku: 'MO2016', price_usd: 21 },
  { ...product(12, 'Magigoo Glide Kit Original', 89), sku: 'MGK2025' },
  { ...product(13, 'Magigoo Glide kit - Supergrip', 93), sku: 'MGK2025-SG' },
  { ...product(14, 'Bottle 50ml', 0), sku: 'PRODUCT-6E711E8E26' },
]

test('products can be found by SKU; generated internal codes are not SKUs', () => {
  assert.deepEqual(matchProducts(withSkus, 'mgk').map(p => p.id).sort(), [12, 13])
  assert.deepEqual(matchProducts(withSkus, 'MO2016').map(p => p.id), [11])
  assert.deepEqual(matchProducts(withSkus, 'PRODUCT-6E'), [])
  assert.equal(findCatalogProduct(withSkus, ' mo2016 ')?.id, 11)
  assert.equal(findCatalogProduct(withSkus, 'PRODUCT-6E711E8E26'), undefined)
  assert.equal(displaySku('MO2016'), 'MO2016')
  assert.equal(displaySku('PRODUCT-6E711E8E26'), '')
  assert.equal(displaySku(null), '')
})

test('a currency change re-prices catalog lines only; typed prices are kept', () => {
  const items = [
    { description: 'Magigoo Original', quantity: 2, unit_price: 15, catalog_price: true },
    { description: 'Magigoo Glide Kit Original', quantity: 1, unit_price: 89, catalog_price: true },
    { description: 'Custom', quantity: 1, unit_price: 7 },
  ]
  const usd = repriceForCurrency(items, withSkus, 'USD')
  assert.equal(usd[0].unit_price, 21)
  assert.deepEqual([usd[1].unit_price, usd[1].catalog_price], [0, false])  // no USD price: cleared, not kept in EUR
  assert.equal(usd[2].unit_price, 7)
  assert.equal(repriceForCurrency(usd, withSkus, 'EUR')[0].unit_price, 15)
})

const client = (id, customer, extra = {}) => ({ id, customer, phone_number: '', email: '', contact_name: '', address: '', country: '', shipping_address: '', created_at: '', updated_at: '', ...extra })
const clients = [
  client(1, 'Hava 3D', { country: 'France', shipping_address: '12 Rue Hippolyte, Le Mans', address: 'HQ address' }),
  client(2, 'Northstar Labs', { address: '1 Main St' }),
  client(3, 'Électronique Hava', { address: '' }),
]

test('client search is accent-insensitive and ranks names starting with the query first', () => {
  assert.deepEqual(matchClients(clients, 'hava').map(c => c.id), [1, 3])
  assert.deepEqual(matchClients(clients, 'electronique').map(c => c.id), [3])
  assert.deepEqual(matchClients(clients, '', 2).map(c => c.customer), ['Électronique Hava', 'Hava 3D'])
})

test('exact client match follows the backend rule: case and outer spaces ignored, accents and inner spaces not', () => {
  assert.equal(findClient(clients, '  hava 3d ')?.id, 1)
  assert.equal(findClient(clients, 'hava  3d'), undefined)
  assert.equal(findClient(clients, 'electronique hava'), undefined)
  assert.equal(findClient(clients, 'électronique hava')?.id, 3)
  assert.equal(findClient(clients, 'Hava'), undefined)
  assert.equal(findClient(clients, ''), undefined)
})

test('a picked client suggests its shipping address, else its address, and never replaces typed text', () => {
  assert.equal(suggestedDeliveryAddress('', clients[0]), '12 Rue Hippolyte, Le Mans')
  assert.equal(suggestedDeliveryAddress('  ', clients[1]), '1 Main St')
  assert.equal(suggestedDeliveryAddress('', clients[2]), '')
  assert.equal(suggestedDeliveryAddress('Typed address', clients[0]), 'Typed address')
})

const { isBelowMinimumValue, orderTotal, formatEur } = await loadModule('../src/orderValue.ts')

test('orders under EUR 1,000 need confirmation; other currencies and unpriced orders are not checked', () => {
  assert.equal(isBelowMinimumValue('EUR', 999.99), true)
  assert.equal(isBelowMinimumValue('eur', 0), true)
  assert.equal(isBelowMinimumValue('EUR', 1000), false)
  assert.equal(isBelowMinimumValue('USD', 10), false)
  assert.equal(isBelowMinimumValue('EUR', 0, false), false)
})

test('order total uses the stated total, else the sum of its lines', () => {
  assert.equal(orderTotal({ currency: 'EUR', total_amount: 1150, items: [] }), 1150)
  assert.equal(orderTotal({ currency: 'EUR', total_amount: 0, items: [{ quantity: 3, unit_price: 200 }, { quantity: 2, unit_price: 20, amount: 40 }] }), 640)
  assert.equal(formatEur(1000), 'EUR 1,000.00')
})

const { greetingFor, greetingName } = await loadModule('../src/greeting.ts')

test('the overview greeting follows the local hour', () => {
  const at = hour => new Date(2026, 10, 30, hour, 30)
  assert.equal(greetingFor(at(5)), 'Good morning')
  assert.equal(greetingFor(at(11)), 'Good morning')
  assert.equal(greetingFor(at(12)), 'Good afternoon')
  assert.equal(greetingFor(at(17)), 'Good afternoon')
  assert.equal(greetingFor(at(18)), 'Good evening')
  assert.equal(greetingFor(at(2)), 'Good evening')
})

test('the greeting uses the first name, else the email name', () => {
  assert.equal(greetingName('  Kevin  Ramirez ', 'k@x.com'), 'Kevin')
  assert.equal(greetingName('', 'ana.lopez@x.com'), 'ana.lopez')
  assert.equal(greetingName(null, null), '')
})
