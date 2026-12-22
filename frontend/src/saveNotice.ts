import type { AnalysisReport } from './types'

/** The toast shown after Save & Finish / Save & Update, from what the server did. */
export function savedNotice(report: Pick<AnalysisReport, 'save_kind' | 'slack_notification'>): { message: string; error: boolean } {
  const update = report.save_kind === 'update'
  if (report.save_kind === 'unchanged') return { message: 'No changes since the last save. Nothing was sent to Slack.', error: false }
  if (report.slack_notification === 'failed') {
    return { message: `${update ? 'Order updated' : 'Packing plan saved'}, but Slack could not be reached. The message will be retried automatically.`, error: true }
  }
  if (report.slack_notification === 'sent') {
    return { message: `${update ? 'Order updated' : 'Packing plan saved'}. Packing team notified on Slack.`, error: false }
  }
  return { message: update ? 'Order updated.' : 'Packing plan saved.', error: false }
}
