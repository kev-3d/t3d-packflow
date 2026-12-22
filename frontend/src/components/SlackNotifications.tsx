import { LoaderCircle, RefreshCw, Send } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { formatDateTime } from '../dates'
import type { DigestKind, DigestPreview, SlackEvent, SlackOutboxEntry, SlackSettings } from '../types'
import { Badge } from './ui/badge'
import { Button } from './ui/button'

const STATUS: Record<SlackOutboxEntry['status'], { label: string; pill: string }> = {
  sent: { label: 'Sent', pill: 'status-pill--packed' },
  pending: { label: 'Retrying', pill: 'status-pill--attention' },
  sending: { label: 'Sending', pill: 'status-pill--ready' },
  failed: { label: 'Failed', pill: 'status-pill--needs_review' },
}
const EVENT_LABEL: Record<SlackOutboxEntry['event'], string> = {
  order_new: 'New order', order_updated: 'Order updated', package_packed: 'Packed', package_picked_up: 'Picked up', test: 'Test',
  digest_daily: 'Daily summary', digest_weekly: 'Weekly summary', digest_monthly: 'Monthly summary',
}
const DIGESTS: { kind: DigestKind; label: string }[] = [
  { kind: 'daily', label: 'Daily' }, { kind: 'weekly', label: 'Weekly' }, { kind: 'monthly', label: 'Monthly' },
]
const HOURS = Array.from({ length: 24 }, (_, hour) => hour)

/** Admin: which events reach Slack, a test message, and the delivery log with resend. */
export function SlackNotifications({ notify }: { notify: (message: string, error?: boolean) => void }) {
  const [settings, setSettings] = useState<SlackSettings | null>(null)
  const [log, setLog] = useState<SlackOutboxEntry[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [mentionIds, setMentionIds] = useState('')
  const [timezone, setTimezone] = useState('')
  const [preview, setPreview] = useState<DigestPreview | null>(null)

  const load = useCallback(async () => {
    try {
      const [nextSettings, nextLog] = await Promise.all([api.slackSettings(), api.slackOutbox()])
      setSettings(nextSettings); setLog(nextLog); setMentionIds(nextSettings.mentions.user_ids.join(', '))
      setTimezone(nextSettings.digests.timezone)
    } catch (error) { notify(error instanceof Error ? error.message : 'Slack settings could not be loaded.', true) }
  }, [notify])
  useEffect(() => { void load() }, [load])

  const toggle = async (event: SlackEvent, enabled: boolean) => {
    setBusy(event)
    try {
      setSettings(await api.updateSlackSettings({ events: { [event]: enabled } }))
      notify(`${settings?.labels[event] ?? 'Event'}: ${enabled ? 'sent to Slack' : 'not sent to Slack'}.`)
    } catch (error) { notify(error instanceof Error ? error.message : 'The setting could not be saved.', true) }
    finally { setBusy(null) }
  }

  const saveMentions = async (changes: { user_ids?: string[]; events?: Partial<Record<SlackEvent, boolean>> }) => {
    setBusy('mentions')
    try {
      const next = await api.updateSlackSettings({ mentions: changes })
      setSettings(next); setMentionIds(next.mentions.user_ids.join(', '))
      notify(next.mentions.user_ids.length ? `Slack mentions saved (${next.mentions.user_ids.join(', ')}).` : 'Nobody is mentioned in Slack.')
    } catch (error) { notify(error instanceof Error ? error.message : 'The mentions could not be saved.', true) }
    finally { setBusy(null) }
  }

  const sendTest = async () => {
    setBusy('test')
    try {
      const { status } = await api.sendSlackTest()
      notify(status === 'sent' ? 'Test message sent. Check the Slack channel.' : 'The test message could not be sent; it will be retried automatically.', status !== 'sent')
      await load()
    } catch (error) { notify(error instanceof Error ? error.message : 'The test message could not be sent.', true) }
    finally { setBusy(null) }
  }

  const saveSchedule = async (changes: { timezone?: string; hour?: number }) => {
    setBusy('schedule')
    try {
      const next = await api.updateSlackSettings({ digests: changes })
      setSettings(next); setTimezone(next.digests.timezone)
      notify(`Summaries go out at ${String(next.digests.hour).padStart(2, '0')}:00 (${next.digests.timezone}).`)
    } catch (error) { notify(error instanceof Error ? error.message : 'The schedule could not be saved.', true) }
    finally { setBusy(null) }
  }

  const showPreview = async (kind: DigestKind) => {
    setBusy(`preview-${kind}`)
    try { setPreview(await api.previewSlackDigest(kind)) }
    catch (error) { notify(error instanceof Error ? error.message : 'The summary could not be built.', true) }
    finally { setBusy(null) }
  }

  const sendDigest = async (kind: DigestKind) => {
    setBusy(`send-${kind}`)
    try {
      const { status } = await api.sendSlackDigest(kind)
      notify(status === 'sent' ? 'Summary sent. Check the Slack channel.' : 'The summary could not be sent; it will be retried automatically.', status !== 'sent')
      await load()
    } catch (error) { notify(error instanceof Error ? error.message : 'The summary could not be sent.', true) }
    finally { setBusy(null) }
  }

  const resend = async (entry: SlackOutboxEntry) => {
    setBusy(`resend-${entry.id}`)
    try {
      const result = await api.resendSlackMessage(entry.id)
      notify(result.status === 'sent' ? 'Message sent to Slack.' : 'Slack is still not reachable; it will be retried automatically.', result.status !== 'sent')
      await load()
    } catch (error) { notify(error instanceof Error ? error.message : 'The message could not be resent.', true) }
    finally { setBusy(null) }
  }

  if (!settings) return null
  const failed = settings.counts.failed ?? 0
  return (
    <section className="panel data-panel slack-panel" aria-labelledby="slack-title">
      <header className="slack-panel__header">
        <div>
          <h2 id="slack-title">Slack notifications</h2>
          <p>
            {settings.mode === 'bot'
              ? `Connected with the bot: one thread per order${settings.webhook_backup ? ', with the Incoming Webhook as backup' : ''}.`
              : settings.mode === 'webhook' ? 'Connected with the Incoming Webhook (no threads: add SLACK_BOT_TOKEN and SLACK_CHANNEL_ID for one thread per order).'
              : 'Not configured: set SLACK_BOT_TOKEN and SLACK_CHANNEL_ID (or SLACK_WEBHOOK_URL) on the server.'}
            {' '}{settings.app_url ? `Messages link to ${settings.app_url}` : 'Set SLACK_APP_URL to add "Open in OptimusPack" buttons.'}
            {failed > 0 && <b> · {failed} failed message{failed === 1 ? '' : 's'}</b>}
          </p>
        </div>
        <div className="slack-panel__tools">
          <Button variant="outline" size="sm" disabled={busy !== null} onClick={() => void load()} aria-label="Refresh the Slack log"><RefreshCw size={14} /> Refresh</Button>
          <Button className="button button--accent" size="sm" disabled={busy !== null || !settings.mode} onClick={sendTest}>
            {busy === 'test' ? <LoaderCircle className="spin" size={14} /> : <Send size={14} />} Send test message
          </Button>
        </div>
      </header>
      <fieldset className="slack-panel__events">
        <legend>Send to Slack when…</legend>
        {(Object.keys(settings.labels) as SlackEvent[]).map((event) => (
          <label key={event}>
            <input type="checkbox" checked={settings.events[event]} disabled={busy !== null}
              onChange={(change) => void toggle(event, change.target.checked)} />
            {settings.labels[event]}
          </label>
        ))}
      </fieldset>
      <fieldset className="slack-panel__events slack-panel__mentions">
        <legend>Mention in Slack</legend>
        <form className="slack-panel__mention-ids" onSubmit={(event) => {
          event.preventDefault()
          void saveMentions({ user_ids: mentionIds.split(',').map((id) => id.trim()).filter(Boolean) })
        }}>
          <label>Slack member IDs
            <input value={mentionIds} onChange={(event) => setMentionIds(event.target.value)} placeholder="U0123ABCD, U0456EFGH"
              aria-describedby="slack-mention-help" disabled={busy !== null} />
          </label>
          <Button variant="outline" size="sm" disabled={busy !== null}>{busy === 'mentions' ? <LoaderCircle className="spin" size={14} /> : null}Save</Button>
          <small id="slack-mention-help">In Slack: open the person's profile → ⋮ → Copy member ID.</small>
        </form>
        {(Object.keys(settings.labels) as SlackEvent[]).map((event) => (
          <label key={event}>
            <input type="checkbox" checked={settings.mentions.events[event]} disabled={busy !== null || settings.mentions.user_ids.length === 0}
              onChange={(change) => void saveMentions({ events: { [event]: change.target.checked } })} />
            {EVENT_LABEL[event]}
          </label>
        ))}
      </fieldset>
      <fieldset className="slack-panel__events slack-panel__digests">
        <legend>Summaries</legend>
        <form className="slack-panel__mention-ids" onSubmit={(event) => { event.preventDefault(); void saveSchedule({ timezone }) }}>
          <label>Time zone
            <input value={timezone} onChange={(event) => setTimezone(event.target.value)} placeholder="America/New_York"
              aria-describedby="slack-digest-help" disabled={busy !== null} />
          </label>
          <label>Hour
            <select value={settings.digests.hour} disabled={busy !== null}
              onChange={(event) => void saveSchedule({ hour: Number(event.target.value) })}>
              {HOURS.map((hour) => <option key={hour} value={hour}>{String(hour).padStart(2, '0')}:00</option>)}
            </select>
          </label>
          <Button variant="outline" size="sm" disabled={busy !== null}>{busy === 'schedule' ? <LoaderCircle className="spin" size={14} /> : null}Save</Button>
          <small id="slack-digest-help">Daily on weekdays, weekly on Mondays, monthly on the 1st. Switch each one on or off above.</small>
        </form>
        <div className="slack-panel__digest-actions">
          {DIGESTS.map(({ kind, label }) => (
            <span key={kind}>
              <b>{label}</b>
              <Button variant="outline" size="sm" disabled={busy !== null} onClick={() => void showPreview(kind)}>
                {busy === `preview-${kind}` ? <LoaderCircle className="spin" size={14} /> : null}Preview
              </Button>
              <Button variant="outline" size="sm" disabled={busy !== null || !settings.mode} onClick={() => void sendDigest(kind)}>
                {busy === `send-${kind}` ? <LoaderCircle className="spin" size={14} /> : <Send size={14} />}Send now
              </Button>
            </span>
          ))}
        </div>
        {preview && (
          <div className="slack-panel__digest-preview" aria-live="polite">
            <b>{EVENT_LABEL[`digest_${preview.data.kind}`]} — {preview.data.period.label}</b>
            <ul>
              <li>Processed (packed): {preview.data.packed.length}{preview.data.previous ? ` · previous ${preview.data.previous.packed}` : ''}</li>
              <li>Picked up by courier: {preview.data.picked_up.length}{preview.data.previous ? ` · previous ${preview.data.previous.picked_up}` : ''}</li>
              <li>Waiting for pickup now: {preview.data.pending.length}{preview.data.overdue ? ` (${preview.data.overdue} overdue)` : ''}{preview.data.unscheduled ? ` · ${preview.data.unscheduled} without a pickup day` : ''}</li>
              <li>Still to pack: {preview.data.to_pack}</li>
              {preview.data.average_hours_to_pickup !== null && <li>Average time from packed to pickup: {preview.data.average_hours_to_pickup} h</li>}
            </ul>
          </div>
        )}
      </fieldset>
      <div className="slack-panel__log">
        <table className="users-table" aria-label="Latest Slack messages">
          <thead><tr><th>Message</th><th>Event</th><th>Status</th><th>Created</th><th aria-label="Actions" /></tr></thead>
          <tbody>
            {log.length === 0 && <tr><td colSpan={5}>No Slack messages yet.</td></tr>}
            {log.map((entry) => (
              <tr key={entry.id}>
                <td><b>{entry.title || '—'}</b>{entry.last_error && entry.status !== 'sent' && <small>{entry.last_error}</small>}</td>
                <td>{EVENT_LABEL[entry.event] ?? entry.event}</td>
                <td>
                  <Badge className={`status-pill ${STATUS[entry.status].pill}`}><i />{STATUS[entry.status].label}</Badge>
                  {entry.status === 'pending' && entry.next_attempt_at && <small>Next try {formatDateTime(entry.next_attempt_at)}</small>}
                  {entry.attempts > 1 && <small>{entry.attempts} attempts</small>}
                  {entry.status === 'sent' && entry.via === 'webhook' && <small>Sent with the webhook backup</small>}
                </td>
                <td>{formatDateTime(entry.created_at)}</td>
                <td>
                  {(entry.status === 'failed' || entry.status === 'sent') && (
                    <Button variant="outline" size="sm" disabled={busy !== null || !settings.mode} onClick={() => void resend(entry)}>
                      {busy === `resend-${entry.id}` ? <LoaderCircle className="spin" size={14} /> : null}{entry.status === 'failed' ? 'Retry' : 'Send again'}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
