import * as React from 'react'
import { CalendarDays } from 'lucide-react'
import { cn } from '@/lib/utils'
import { formatDate, maskDisplayDate, parseDisplayDate } from '../../dates'
import { Input } from './input'

type NativeProps = Omit<React.ComponentProps<'input'>, 'type' | 'value' | 'defaultValue' | 'onChange' | 'min' | 'max'>

interface DateInputProps extends NativeProps {
  /** ISO date (YYYY-MM-DD) or '' for none. */
  value: string
  /** Called with an ISO date, or '' when the field is cleared. */
  onChange: (value: string) => void
  min?: string
  max?: string
}

/**
 * A date field that always reads and writes dd/mm/yyyy, whatever the browser's language (a native
 * <input type="date"> follows the browser locale, e.g. mm/dd/yyyy in en-US). The calendar button opens
 * the browser's own date picker; the value given to and received from the app stays ISO.
 */
export function DateInput({ value, onChange, min, max, className, disabled, required, onBlur, ...props }: DateInputProps) {
  const [text, setText] = React.useState(formatDate(value))
  const pickerRef = React.useRef<HTMLInputElement>(null)
  // Follow changes made outside the field (a reset, a value loaded from the server).
  React.useEffect(() => { setText(current => (parseDisplayDate(current) === value ? current : formatDate(value))) }, [value])

  const outOfRange = (iso: string) => Boolean((min && iso < min) || (max && iso > max))
  const commit = (next: string) => {
    setText(next)
    if (!next.trim()) { onChange(''); return }
    const iso = parseDisplayDate(next)
    if (iso && !outOfRange(iso)) onChange(iso)
  }
  const invalid = Boolean(text.trim()) && (!parseDisplayDate(text) || outOfRange(parseDisplayDate(text) ?? ''))

  const openPicker = () => {
    const picker = pickerRef.current
    if (!picker) return
    try { picker.showPicker() } catch { picker.focus() }
  }

  return (
    <span className={cn('date-input', className)} data-slot="date-input">
      <Input
        {...props}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        placeholder="dd/mm/yyyy"
        maxLength={10}
        value={text}
        disabled={disabled}
        required={required}
        aria-invalid={props['aria-invalid'] ?? (invalid || undefined)}
        onChange={event => commit(maskDisplayDate(event.target.value))}
        onBlur={event => { if (invalid) setText(formatDate(value)); onBlur?.(event) }}
        className="date-input__text"
      />
      <button type="button" className="date-input__picker" disabled={disabled} tabIndex={-1} aria-label="Open calendar" onClick={openPicker}>
        <CalendarDays size={16} aria-hidden="true" />
      </button>
      {/* The browser's calendar; hidden, it only serves the button above. */}
      <input ref={pickerRef} type="date" className="date-input__native" tabIndex={-1} aria-hidden="true" value={value} min={min} max={max}
        onChange={event => { setText(formatDate(event.target.value)); onChange(event.target.value) }} />
    </span>
  )
}
