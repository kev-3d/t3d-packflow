import type { RecommendationPreview } from './workflow'
import type { ApiChecklistPackage, ApiPickupSlot } from './checklist/model'
import type { PackingListDraft, PackingListState, SignatoryOptions } from './packingList'
import type { AnalysisReport, AppUser, AuthConfig, BoxSettings, BoxType, Client, ClientImportResult, ClientInput, ClientRequirement, ClientRequirementInput, ClientRequirementsImportResult, CurrentUser, DashboardData, DhlConfig, LayoutBox, ManualBoxContents, MoveAnswer, NewUserInput, NewUserResult, OrderDetailData, OrderPriority, OrderSummary, PackingResult, Product, ShippingQuoteInputs, ShippingQuoteResponse, Shipment, ShipmentFilters, ShipmentInput, ShipmentOrderCandidate, ShipmentOrderDefaults, ShipmentUpdate, SlackEvent, SlackOutboxEntry, SlackSettings, DigestKind, DigestPreview, DigestSchedule, TscaDraft, TscaState, UserUpdate } from './types'

export class ApiError extends Error {
  constructor(message: string, public readonly status: number, public readonly details: unknown) { super(message); this.name = 'ApiError' }
}

// The signed-in session (Clerk) provides a short-lived token for every API call.
type TokenProvider = () => Promise<string | null>
let tokenProvider: TokenProvider | null = null
let unauthorizedHandler: (() => void) | null = null

export function configureAuth(provider: TokenProvider | null, onUnauthorized: (() => void) | null) {
  tokenProvider = provider
  unauthorizedHandler = onUnauthorized
}

/** fetch() with the session token; a 401 means the session ended, so sign out. */
async function authFetch(url: string, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers)
  const token = tokenProvider ? await tokenProvider() : null
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(url, { ...init, headers })
  if (response.status === 401) unauthorizedHandler?.()
  return response
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(`/api${path}`, options)
  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: 'The request could not be completed.' }))
    throw new ApiError(typeof payload.detail === 'string' ? payload.detail : 'Some fields need attention. Review the highlighted values.', response.status, payload.detail)
  }
  return response.json() as Promise<T>
}

const safeName = (orderNumber: string, id: number) => orderNumber.replace(/[^a-zA-Z0-9_-]/g, '') || String(id)

/** Fetch a generated PDF and hand it to the browser as a download. */
async function downloadPdf(url: string, filename: string, fallbackError: string) {
  const response = await authFetch(url)
  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: fallbackError }))
    throw new Error(payload.detail || fallbackError)
  }
  const objectUrl = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = objectUrl
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  // Allow the browser to start consuming the file before releasing the URL.
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000)
}

const jsonBody = (method: string, payload: object): RequestInit =>
  ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })

export const api = {
  /** Public: needed before anyone signs in, so it never sends a token. */
  authConfig: async (): Promise<AuthConfig> => {
    const response = await fetch('/api/auth/config')
    if (!response.ok) throw new ApiError('The server is not available.', response.status, null)
    return response.json() as Promise<AuthConfig>
  },
  me: () => request<CurrentUser>('/auth/me'),
  users: () => request<AppUser[]>('/admin/users'),
  slackSettings: () => request<SlackSettings>('/settings/slack'),
  updateSlackSettings: (changes: { events?: Partial<Record<SlackEvent, boolean>>; mentions?: { user_ids?: string[]; events?: Partial<Record<SlackEvent, boolean>> }; digests?: Partial<DigestSchedule> }) =>
    request<SlackSettings>('/settings/slack', jsonBody('PUT', changes)),
  sendSlackTest: () => request<{ status: 'sent' | 'failed' | 'skipped' }>('/settings/slack/test', { method: 'POST' }),
  previewSlackDigest: (kind: DigestKind) => request<DigestPreview>(`/settings/slack/digests/${kind}/preview`),
  sendSlackDigest: (kind: DigestKind) => request<{ status: 'sent' | 'failed' | 'skipped' }>(`/settings/slack/digests/${kind}/send`, { method: 'POST' }),
  slackOutbox: (limit = 30) => request<SlackOutboxEntry[]>(`/slack/outbox?limit=${limit}`),
  resendSlackMessage: (id: number) => request<SlackOutboxEntry>(`/slack/outbox/${id}/resend`, { method: 'POST' }),
  createUser: (payload: NewUserInput) => request<NewUserResult>('/admin/users', jsonBody('POST', payload)),
  updateUser: (id: number, payload: UserUpdate) => request<AppUser>(`/admin/users/${id}`, jsonBody('PATCH', payload)),
  resendInvitation: (id: number) => request<Pick<NewUserResult, 'invitation' | 'invitation_error'>>(`/admin/users/${id}/invitation`, { method: 'POST' }),
  dashboard: () => request<DashboardData>('/dashboard'),
  orders: () => request<OrderSummary[]>('/orders'),
  order: (id: number) => request<OrderDetailData>(`/orders/${id}`),
  uploadOrder: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<OrderDetailData>('/orders/upload', { method: 'POST', body })
  },
  createManualOrder: (payload: object) =>
    request<OrderDetailData>('/orders/manual', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  createEmailOrder: (payload: { text: string; client?: string; subject?: string }) =>
    request<OrderDetailData>('/orders/email', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  savePackingPlan: (id: number) => request<AnalysisReport>(`/orders/${id}/reports`, { method: 'POST' }),
  deleteAllOrders: () => request<{ deleted_orders: number }>('/orders', { method: 'DELETE' }),
  deleteOrder: (id: number) => request<{ deleted_order_id: number; order_number: string }>(`/orders/${id}`, { method: 'DELETE' }),
  setOrderPriority: (id: number, priority: OrderPriority) =>
    request<OrderDetailData>(`/orders/${id}/priority`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ priority }) }),
  reviewOrder: (id: number, payload: object) =>
    request<OrderDetailData>(`/orders/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  analyzeOrder: (id: number, objective?: string, allowanceCm?: number, boxTypeId?: number, boxTypes?: number[]) => {
    const query = new URLSearchParams()
    if (objective) query.set('objective', objective)
    if (allowanceCm !== undefined) query.set('allowance_cm', String(allowanceCm))
    if (boxTypeId !== undefined) query.set('box_type_id', String(boxTypeId))
    // One box type per carton, in the plan's order: the order is repacked in these boxes.
    if (boxTypes?.length) query.set('box_types', boxTypes.join(','))
    const suffix = query.toString() ? `?${query}` : ''
    return request(`/orders/${id}/analyze${suffix}`, { method: 'POST' })
  },
  /** Pack the order with the contents of every carton chosen by hand (422 with the reasons when a box cannot hold them). */
  setBoxContents: (orderId: number, boxes: ManualBoxContents[]) =>
    request<PackingResult>(`/orders/${orderId}/plan/boxes`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ boxes }),
    }),
  /** Save where every unit goes, placed by hand (422 with the reasons when a box is not valid). */
  setBoxLayout: (orderId: number, boxes: LayoutBox[]) =>
    request<PackingResult>(`/orders/${orderId}/plan/layout`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ boxes }),
    }),
  /** Where one unit would go in another box of a layout being edited; nothing is saved. */
  moveLayoutUnit: (orderId: number, boxes: LayoutBox[], fromBox: number, index: number, toBox: number | null) =>
    request<MoveAnswer>(`/orders/${orderId}/plan/layout/move`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ boxes, from_box: fromBox, index, to_box: toBox }),
    }),
  addSuggestedItem: (orderId: number, sourceItemId: number, quantity: number, expectedPlanId?: number) =>
    request<OrderDetailData>(`/orders/${orderId}/suggested-items`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_item_id: sourceItemId, quantity, expected_plan_id: expectedPlanId }),
    }),
  removeSuggestedItem: (orderId: number, itemId: number, quantity?: number) =>
    request<OrderDetailData>(`/orders/${orderId}/suggested-items/${itemId}${quantity ? `?quantity=${quantity}` : ''}`, { method: 'DELETE' }),
  exportOrder: async (id: number, orderNumber: string) => {
    const response = await authFetch(`/api/orders/${id}/export`)
    if (!response.ok) throw new Error('The plan could not be exported.')
    const url = URL.createObjectURL(await response.blob())
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `plan-${orderNumber}.xlsx`
    anchor.click()
    URL.revokeObjectURL(url)
  },
  exportOrderPdf: async (id: number, orderNumber: string) => {
    const response = await authFetch(`/api/orders/${id}/export.pdf`)
    if (!response.ok) {
      const payload = await response.json().catch(() => ({ detail: 'The PDF could not be exported.' }))
      throw new Error(payload.detail || 'The PDF could not be exported.')
    }
    const url = URL.createObjectURL(await response.blob())
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `plan-${orderNumber.replace(/[^a-zA-Z0-9_-]/g, '') || id}.pdf`
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    // Allow the browser to start consuming the file before releasing the URL.
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
  },
  previewRecommendation: (id: number, sourceItemId: number, quantity: number, planId: number) =>
    request<RecommendationPreview>(`/orders/${id}/recommendations/preview`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({source_item_id:sourceItemId,quantity,expected_plan_id:planId}) }),
  packingListPdf: (id: number, orderNumber: string) =>
    downloadPdf(`/api/orders/${id}/packing-list.pdf`, `packing-list-${safeName(orderNumber, id)}.pdf`, 'The packing list could not be generated.'),
  boxLabelsPdf: (id: number, orderNumber: string, box?: number) =>
    downloadPdf(`/api/orders/${id}/labels.pdf${box ? `?box=${box}` : ''}`,
      `labels-${safeName(orderNumber, id)}${box ? `-box${box}` : ''}.pdf`, 'The box labels could not be generated.'),
  signatoryOptions: () => request<SignatoryOptions>('/settings/signatories'),
  addSignatoryOption: (kind: keyof SignatoryOptions, value: string) =>
    request<SignatoryOptions>('/settings/signatories', jsonBody('POST', { kind, value })),
  packingList: (id: number) => request<PackingListState>(`/orders/${id}/packing-list`),
  savePackingList: (id: number, draft: PackingListDraft, final: boolean, revision: number | null) =>
    request<PackingListState>(`/orders/${id}/packing-list`, jsonBody('PUT', { draft, final, revision })),
  resetPackingList: (id: number) => request<PackingListState>(`/orders/${id}/packing-list`, { method: 'DELETE' }),
  packingListPreview: async (id: number, draft: PackingListDraft, final: boolean, signal?: AbortSignal) => {
    const response = await authFetch(`/api/orders/${id}/packing-list/preview.pdf`, { ...jsonBody('POST', { draft, final }), signal })
    if (!response.ok) {
      const payload = await response.json().catch(() => ({ detail: 'The preview could not be generated.' }))
      throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Some fields need attention before the preview can be shown.')
    }
    return response.blob()
  },
  tsca: (id: number) => request<TscaState>(`/orders/${id}/tsca`),
  saveTsca: (id: number, draft: TscaDraft, confirmed: boolean, rememberProductIds: number[] = []) =>
    request<TscaState>(`/orders/${id}/tsca`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ draft, confirmed, remember_product_ids: rememberProductIds }),
    }),
  tscaPreview: async (id: number, draft: TscaDraft, confirmed: boolean, signal?: AbortSignal) => {
    const response = await authFetch(`/api/orders/${id}/tsca/preview.pdf`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ draft, confirmed }), signal,
    })
    if (!response.ok) {
      const payload = await response.json().catch(() => ({ detail: 'The preview could not be generated.' }))
      throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Some fields need attention before the preview can be shown.')
    }
    return response.blob()
  },
  tscaPdf: (id: number, orderNumber: string, final: boolean) =>
    downloadPdf(`/api/orders/${id}/tsca.pdf?final=${final ? 1 : 0}`,
      `TSCA_Certification_${safeName(orderNumber, id)}${final ? '' : '_DRAFT'}.pdf`, 'The TSCA certification could not be generated.'),
  sourcePdf: async (id: number) => {
    const response = await authFetch(`/api/orders/${id}/source.pdf`)
    if (!response.ok) throw new Error(response.status === 404 ? 'The original PDF is unavailable. Only PDFs uploaded after source retention was enabled can be viewed.' : 'The source PDF could not be opened. Try again.')
    return response.blob()
  },
  products: () => request<Product[]>('/catalog/products'),
  boxes: () => request<BoxType[]>('/catalog/boxes'),
  createProduct: (payload: object) =>
    request<Product>('/catalog/products', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateProduct: (id: number, payload: object) =>
    request<Product>(`/catalog/products/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateBox: (id: number, payload: object) =>
    request<BoxType>(`/catalog/boxes/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  productImage: async (id: number): Promise<string> => {
    const response = await authFetch(`/api/catalog/products/${id}/image`)
    if (!response.ok) throw new Error('The product image could not be loaded.')
    return URL.createObjectURL(await response.blob())
  },
  uploadProductImage: (id: number, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<{ product_id: number; image_updated_at: string }>(`/catalog/products/${id}/image`, { method: 'PUT', body: form })
  },
  deleteProductImage: (id: number) =>
    request<{ product_id: number; image_updated_at: null }>(`/catalog/products/${id}/image`, { method: 'DELETE' }),
  deleteProduct: (id: number) => request<{ deleted_product_id: number; name: string }>(`/catalog/products/${id}`, { method: 'DELETE' }),
  boxSettings: () => request<BoxSettings>('/catalog/box-settings'),
  updateBoxSettings: (settings: BoxSettings) =>
    request<BoxSettings>('/catalog/box-settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings),
    }),
  deleteBox: (id: number) => request<{ deleted_box_id: number; code: string }>(`/catalog/boxes/${id}`, { method: 'DELETE' }),
  createBox: (payload: object) =>
    request<BoxType>('/catalog/boxes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  importCatalog: (type: 'products' | 'boxes', file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<{ imported: number; imported_products?: number; imported_boxes?: number; reference_workbook?: boolean; errors: string[] }>(`/catalog/${type}/import`, {
      method: 'POST',
      body,
    })
  },
  clients: () => request<Client[]>('/clients'),
  importClients: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<ClientImportResult>('/clients/import', { method: 'POST', body })
  },
  updateClient: (id: number, payload: ClientInput) =>
    request<Client>(`/clients/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  deleteClient: (id: number) => request<{ deleted_client_id: number; customer: string }>(`/clients/${id}`, { method: 'DELETE' }),
  deleteAllClients: () => request<{ deleted_clients: number }>('/clients', { method: 'DELETE' }),
  clientRequirements: () => request<ClientRequirement[]>('/client-requirements'),
  importClientRequirements: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<ClientRequirementsImportResult>('/client-requirements/import', { method: 'POST', body })
  },
  updateClientRequirement: (id: number, payload: ClientRequirementInput) =>
    request<ClientRequirement>(`/client-requirements/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  deleteClientRequirement: (id: number) => request<{ deleted_requirement_id: number; company: string }>(`/client-requirements/${id}`, { method: 'DELETE' }),
  deleteAllClientRequirements: () => request<{ deleted_requirements: number }>('/client-requirements', { method: 'DELETE' }),
  dhlConfig: () => request<DhlConfig>('/shipping/dhl'),
  shippingQuote: (orderId: number) => request<ShippingQuoteResponse>(`/orders/${orderId}/shipping-quote`),
  saveShippingQuote: (orderId: number, payload: ShippingQuoteInputs) =>
    request<ShippingQuoteResponse>(`/orders/${orderId}/shipping-quote`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  shipments: (filters: ShipmentFilters = {}) => {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(filters)) if (value) params.set(key, String(value))
    const query = params.toString()
    return request<Shipment[]>(`/shipments${query ? `?${query}` : ''}`)
  },
  shipmentOrderCandidates: () => request<ShipmentOrderCandidate[]>('/shipments/order-candidates'),
  shipmentOrderDefaults: (orderId: number) => request<ShipmentOrderDefaults>(`/shipments/order-defaults/${orderId}`),
  createShipment: (payload: ShipmentInput) => request<Shipment>('/shipments', jsonBody('POST', payload)),
  updateShipment: (id: number, payload: ShipmentUpdate) => request<Shipment>(`/shipments/${id}`, jsonBody('PATCH', payload)),
  deleteShipment: (id: number) => request<{ deleted_shipment_id: number }>(`/shipments/${id}`, { method: 'DELETE' }),
  checklist: () => request<ApiChecklistPackage[]>('/checklist'),
  checklistAction: (id: number, payload: ChecklistActionInput) => request<ApiChecklistPackage>(`/checklist/${id}`, jsonBody('PATCH', payload)),
  checklistItems: (id: number) => request<PackageItems>(`/checklist/${id}/items`),
  pickupEmailDraft: (id: number) => request<PickupEmailDraft>(`/checklist/${id}/pickup-email`),
  /** Confirm the pickup and, unless send_email is false, e-mail the client. */
  confirmPickup: (id: number, input: PickupEmailInput & { send_email: boolean }) =>
    request<PickupResult>(`/checklist/${id}/pickup`, { method: 'POST', body: pickupForm(input) }),
  /** Send the pickup e-mail again for a package already picked up. */
  resendPickupEmail: (id: number, input: PickupEmailInput) =>
    request<PickupResult>(`/checklist/${id}/pickup-email`, { method: 'POST', body: pickupForm(input) }),
}

export type ChecklistActionInput =
  | { action: 'pack' | 'unpack' | 'pick_up' | 'undo_pick_up' }
  | { action: 'assign_pickup'; pickup_date: string; pickup_slot: ApiPickupSlot | null }

/** Order lines of a package, shown when its card on the Checklist is expanded. */
export type PackageItems = {
  lines: { id: number; product: string; quantity: number; unit_weight_kg: number | null }[]
  units: number
}

export type PickupEmailDraft = {
  configured: boolean
  sender: string
  client: string
  /** The client exists in Clients (it may still have no e-mail). */
  client_found: boolean
  to: string[]
  subject: string
  headline: string
  preview: string
  /** The e-mail exactly as the client sees it (logo inline). */
  preview_html: string
  packing_list: { filename: string } | null
  email_sent_at: string | null
  limits: { max_files: number; max_bytes: number; extensions: string[] }
}

export type PickupEmailInput = { to: string; subject: string; note: string; attach_packing_list: boolean; files: File[] }

export type PickupResult = {
  package: ApiChecklistPackage
  email: { status: 'sent' | 'skipped' | 'failed'; error: string | null; recipients: string[] }
}

function pickupForm(input: PickupEmailInput & { send_email?: boolean }): FormData {
  const body = new FormData()
  if (input.send_email !== undefined) body.set('send_email', String(input.send_email))
  body.set('to', input.to)
  body.set('subject', input.subject)
  body.set('note', input.note)
  body.set('attach_packing_list', String(input.attach_packing_list))
  for (const file of input.files) body.append('files', file, file.name)
  return body
}
