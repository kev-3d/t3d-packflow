import { Button } from './components/ui/button'
import { AlertCircle, CheckCircle2, LoaderCircle, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { Shell } from './components/Shell'
import { DeleteOrdersDialog } from './components/DeleteOrdersDialog'
import { UnsavedOrderDialog } from './components/UnsavedOrderDialog'
import { UploadModal } from './components/UploadModal'
import { Catalog } from './pages/Catalog'
import { Clients } from './pages/Clients'
import { Dashboard } from './pages/Dashboard'
import { Export } from './pages/Export'
import { OrderDetail } from './pages/OrderDetail'
import { Orders } from './pages/Orders'
import { ShipmentChecklist } from './pages/ShipmentChecklist'
import { Users } from './pages/Users'
import { useCurrentUser } from './auth'
import type { AnalysisReport, BoxType, DashboardData, OrderDetailData, OrderPriority, OrderSummary, Page, Product } from './types'
import { savedNotice } from './saveNotice'

const DEEP_LINK_PAGES: Page[] = ['dashboard', 'orders', 'checklist', 'export', 'catalog', 'clients', 'users']

type LeaveTarget = { kind: 'page'; page: Page; priority?: OrderPriority } | { kind: 'order'; id: number }

function App() {
  const { is_admin: isAdmin } = useCurrentUser()
  const [page, setPage] = useState<Page>('dashboard')
  const [dashboard, setDashboard] = useState<DashboardData | null>(null)
  const [orders, setOrders] = useState<OrderSummary[]>([])
  const [products, setProducts] = useState<Product[]>([])
  const [boxes, setBoxes] = useState<BoxType[]>([])
  const [order, setOrder] = useState<OrderDetailData | null>(null)
  const [loading, setLoading] = useState(true)
  const [connectionError, setConnectionError] = useState(false)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [orderToDelete, setOrderToDelete] = useState<OrderSummary | null>(null)
  const [notice, setNotice] = useState<{ message: string; error?: boolean } | null>(null)

  const focusedRoute = useRef('')
  useEffect(() => {
    if (loading) return
    const route = `${page}:${page === 'order' ? order?.id : ''}`
    if (focusedRoute.current === route) return
    focusedRoute.current = route
    const frame = requestAnimationFrame(() => {
      const heading = document.querySelector<HTMLElement>('#main-content h1')
      if (heading) { heading.tabIndex = -1; heading.focus({preventScroll: true}) }
    })
    return () => cancelAnimationFrame(frame)
  }, [page, order?.id, loading])

  const noticeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(noticeTimer.current), [])
  const notify = useCallback((message: string, error = false) => {
    setNotice({ message, error })
    clearTimeout(noticeTimer.current)
    noticeTimer.current = setTimeout(() => setNotice(null), error ? 9000 : 5000)
  }, [])

  const loadOverview = useCallback(async () => {
    const [dashboardData, orderData] = await Promise.all([api.dashboard(), api.orders()])
    setDashboard(dashboardData)
    setOrders(orderData)
  }, [])

  const loadCatalog = useCallback(async () => {
    const [productData, boxData] = await Promise.all([api.products(), api.boxes()])
    setProducts(productData)
    setBoxes(boxData)
  }, [])

  useEffect(() => {
    Promise.all([loadOverview(), loadCatalog()])
      .catch((error) => { setConnectionError(true); notify(error instanceof Error ? error.message : 'Could not connect to the API.', true) })
      .finally(() => setLoading(false))
  }, [loadCatalog, loadOverview, notify])

  // Links from Slack ("Open in OptimusPack"): ?order=12 opens that order, ?page=checklist opens a page.
  const deepLinkHandled = useRef(false)
  useEffect(() => {
    if (loading || deepLinkHandled.current) return
    deepLinkHandled.current = true
    const params = new URLSearchParams(window.location.search)
    const orderId = Number(params.get('order'))
    const linkedPage = params.get('page') as Page | null
    if (!params.has('order') && !linkedPage) return
    window.history.replaceState(window.history.state, '', window.location.pathname)
    if (Number.isInteger(orderId) && orderId > 0) void openOrder(orderId)
    else if (linkedPage && DEEP_LINK_PAGES.includes(linkedPage) && (linkedPage !== 'users' || isAdmin)) setPage(linkedPage)
  // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once, when the first load finishes
  }, [loading])

  const openOrder = async (id: number) => {
    setLoading(true)
    try {
      setOrder(await api.order(id))
      setPage('order')
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (error) {
      notify(error instanceof Error ? error.message : 'The order could not be opened.', true)
    } finally { setLoading(false) }
  }

  // The Orders list opens filtered on High priority from the dashboard banner, otherwise on all.
  const [ordersPriority, setOrdersPriority] = useState<OrderPriority | 'all'>('all')
  const setPriority = async (target: OrderSummary, priority: OrderPriority) => {
    try {
      const updated = await api.setOrderPriority(target.id, priority)
      if (order?.id === updated.id) setOrder(updated)
      await loadOverview()
      notify(`Order ${target.order_number} set to ${priority} priority.`)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'The priority could not be changed.', true)
    }
  }

  const refreshCurrentOrder = async () => {
    if (!order) return
    setOrder(await api.order(order.id))
    await loadOverview()
  }

  const finishPackingPlan = async (report: AnalysisReport) => {
    await loadOverview()
    setOrder(null)
    setPage('dashboard')
    window.scrollTo({ top: 0, behavior: 'smooth' })
    const { message, error } = savedNotice(report)
    notify(message, error)
  }

  const deleteOrders = async () => {
    setDeleting(true)
    setDeleteError('')
    try {
      const result = await api.deleteAllOrders()
      setOrder(null)
      await loadOverview()
      setDeleteOpen(false)
      setPage('dashboard')
      notify(`${result.deleted_orders} orders deleted.`)
    } catch (error) {
      setDeleteError(error instanceof Error ? error.message : 'Orders could not be deleted. Please try again.')
    } finally { setDeleting(false) }
  }

  const showDeleteOrders = () => { setDeleteError(''); setDeleteOpen(true) }

  const deleteSingleOrder = async () => {
    if (!orderToDelete) return
    setDeleting(true)
    setDeleteError('')
    try {
      await api.deleteOrder(orderToDelete.id)
      if (order?.id === orderToDelete.id) setOrder(null)
      await loadOverview()
      notify(`Order ${orderToDelete.order_number} deleted.`)
      setOrderToDelete(null)
    } catch (error) {
      setDeleteError(error instanceof Error ? error.message : 'The order could not be deleted. Please try again.')
    } finally { setDeleting(false) }
  }

  const showDeleteOrder = (target: OrderSummary) => { setDeleteError(''); setOrderToDelete(target) }

  // Leaving an order whose packing plan was not saved with Save & Finish / Save & Update asks first.
  const unsavedOrder = page === 'order' && order && !order.plan?.saved_at ? order : null
  const [leaveTarget, setLeaveTarget] = useState<LeaveTarget | null>(null)
  const [leaveBusy, setLeaveBusy] = useState(false)
  const [leaveError, setLeaveError] = useState('')

  const go = (target: LeaveTarget) => {
    if (target.kind === 'order') openOrder(target.id)
    else {
      if (target.page === 'orders') setOrdersPriority(target.priority ?? 'all')
      setPage(target.page)
      // Order statuses change on the Checklist (ready to pack → packed → waiting for courier → shipped):
      // refresh the lists that show them. A failed refresh keeps the last known data.
      if (target.page === 'dashboard' || target.page === 'orders') loadOverview().catch(() => {})
    }
  }
  const leave = (target: LeaveTarget) => {
    if (unsavedOrder) { setLeaveError(''); setLeaveTarget(target) }
    else go(target)
  }

  const navigate = (next: Page) => {
    if (next !== 'order') leave({ kind: 'page', page: next })
  }
  const requestOrder = (id: number) => {
    if (page === 'order' && order?.id === id) return
    leave({ kind: 'order', id })
  }

  const leaveWithoutSaving = () => {
    const target = leaveTarget
    setLeaveTarget(null)
    if (target) go(target)
  }

  const saveAndLeave = async () => {
    if (!unsavedOrder || !leaveTarget) return
    setLeaveBusy(true); setLeaveError('')
    try {
      const report = await api.savePackingPlan(unsavedOrder.id)
      const target = leaveTarget
      setLeaveTarget(null)
      if (target.kind === 'page') setOrder(null)
      go(target)
      loadOverview().catch(() => notify('The order was saved, but the overview could not be refreshed.', true))
      const { message, error } = savedNotice(report)
      notify(message, error)
    } catch (error) {
      setLeaveError(error instanceof Error ? error.message : 'The packing plan could not be saved.')
    } finally { setLeaveBusy(false) }
  }

  // The browser's back button and closing the tab are guarded too.
  const guardActive = Boolean(unsavedOrder)
  useEffect(() => {
    if (!guardActive) return
    if (!window.history.state?.orderGuard) window.history.pushState({ orderGuard: true }, '')
    const onPopState = () => {
      window.history.pushState({ orderGuard: true }, '')
      setLeaveError('')
      setLeaveTarget({ kind: 'page', page: 'orders' })
    }
    const onBeforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('popstate', onPopState)
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => { window.removeEventListener('popstate', onPopState); window.removeEventListener('beforeunload', onBeforeUnload) }
  }, [guardActive])

  return (
    <Shell orders={orders} onOpenOrder={requestOrder} activePage={page} onNavigate={navigate} onUpload={() => setUploadOpen(true)}>
      {loading && !dashboard ? (
        <div className="app-loader" role="status"><div className="loader-cube"><i /><i /><i /></div><LoaderCircle className="spin" /><span>Preparing your workspace…</span></div>
      ) : (
        <>
          {page === 'dashboard' && !dashboard && connectionError && <div className="connection-error"><AlertCircle size={36} /><h1>We could not load your workspace</h1><p>Check that the server is available and try again.</p><Button className="button button--accent" onClick={() => window.location.reload()}>Try again</Button></div>}
          {page === 'dashboard' && dashboard && <Dashboard onViewOrders={() => navigate('orders')} onViewHighPriority={() => leave({ kind: 'page', page: 'orders', priority: 'high' })} onOpenChecklist={() => navigate('checklist')} data={dashboard} onOpenOrder={openOrder} onUpload={() => setUploadOpen(true)} />}
          {page === 'orders' && <Orders orders={orders} initialPriority={ordersPriority} onSetPriority={setPriority} onDeleteAll={showDeleteOrders} onDelete={showDeleteOrder} onOpen={openOrder} />}
          {page === 'checklist' && <ShipmentChecklist notify={notify} />}
          {page === 'export' && <Export notify={notify} onOpenOrder={requestOrder} />}
          {page === 'catalog' && <Catalog products={products} boxes={boxes} onRefresh={loadCatalog} notify={notify} />}
          {page === 'clients' && <Clients notify={notify} />}
          {page === 'users' && isAdmin && <Users notify={notify} />}
          {page === 'order' && order && <OrderDetail order={order} onBack={() => navigate('orders')} onRefresh={refreshCurrentOrder} onSaved={finishPackingPlan} notify={notify} />}
        </>
      )}
      {loading && dashboard && <div className="route-loader" role="status" aria-label="Loading order"><LoaderCircle className="spin" /></div>}
      {uploadOpen && <UploadModal products={products} onClose={() => setUploadOpen(false)} onComplete={(created) => { setUploadOpen(false); setOrder(created); setPage('order'); window.scrollTo({ top: 0, behavior: 'smooth' }); loadOverview().catch(() => notify('The order was created, but the overview could not be refreshed.', true)); notify(created.source_type === 'email' ? 'Email processed. Review the products and quantities before calculating.' : created.source_type === 'manual' ? 'Order created. Complete the review before calculating.' : 'PDF processed. Review the extracted details.')}} />}
      {leaveTarget && unsavedOrder && <UnsavedOrderDialog orderNumber={unsavedOrder.order_number} client={unsavedOrder.client} canSave={unsavedOrder.plan?.result.status === 'complete'} updating={Boolean(unsavedOrder.was_saved)} busy={leaveBusy} error={leaveError} onStay={() => setLeaveTarget(null)} onLeave={leaveWithoutSaving} onSaveAndFinish={saveAndLeave} />}
      {deleteOpen && <DeleteOrdersDialog count={orders.length} busy={deleting} error={deleteError} onClose={() => setDeleteOpen(false)} onConfirm={deleteOrders} />}
      {orderToDelete && <DeleteOrdersDialog count={1} order={orderToDelete} busy={deleting} error={deleteError} onClose={() => setOrderToDelete(null)} onConfirm={deleteSingleOrder} />}
      {notice && <div role={notice.error ? 'alert' : 'status'} className={`toast ${notice.error ? 'toast--error' : ''}`}>{notice.error ? <AlertCircle size={18} /> : <CheckCircle2 size={18} />}<span>{notice.message}</span><button aria-label="Dismiss notification" onClick={() => setNotice(null)}><X size={15} /></button></div>}
    </Shell>
  )
}

export default App
