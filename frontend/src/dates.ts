/**
 * Dates are shown as dd/mm/yyyy everywhere in the app. The API keeps ISO values (YYYY-MM-DD for dates,
 * full ISO timestamps for moments); only the display and the date fields use this format.
 */

const pad = (value: number) => String(value).padStart(2, '0')

const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/
const DISPLAY_DATE = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/

function validParts(year: number, month: number, day: number): boolean {
  const date = new Date(year, month - 1, day)
  return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day
}

/** "2026-12-04" or an ISO timestamp → "04/12/2026"; empty for no value; other text unchanged. */
export function formatDate(value: string | Date | null | undefined): string {
  if (!value) return ''
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? '' : `${pad(value.getDate())}/${pad(value.getMonth() + 1)}/${value.getFullYear()}`
  const iso = ISO_DATE.exec(value.trim())
  if (iso) return `${iso[3]}/${iso[2]}/${iso[1]}`  // a calendar date: no time-zone shift
  const moment = new Date(value)
  return Number.isNaN(moment.getTime()) ? value : formatDate(moment)
}

/** An ISO timestamp → "04/12/2026 14:05" (local time). */
export function formatDateTime(value: string | Date | null | undefined): string {
  if (!value) return ''
  const moment = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(moment.getTime())) return typeof value === 'string' ? value : ''
  return `${formatDate(moment)} ${pad(moment.getHours())}:${pad(moment.getMinutes())}`
}

/** "04/12/2026" (or "4/12/2026") → "2026-12-04"; null when it is not a real date. */
export function parseDisplayDate(text: string): string | null {
  const match = DISPLAY_DATE.exec(text.trim())
  if (!match) return null
  const [day, month, year] = [Number(match[1]), Number(match[2]), Number(match[3])]
  return validParts(year, month, day) ? `${year}-${pad(month)}-${pad(day)}` : null
}

/** Typing help for a dd/mm/yyyy field: keeps digits and inserts the slashes ("04122026" → "04/12/2026"). */
export function maskDisplayDate(text: string): string {
  const digits = text.replace(/\D/g, '').slice(0, 8)
  if (digits.length <= 2) return digits
  if (digits.length <= 4) return `${digits.slice(0, 2)}/${digits.slice(2)}`
  return `${digits.slice(0, 2)}/${digits.slice(2, 4)}/${digits.slice(4)}`
}
