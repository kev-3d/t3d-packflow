import { ArrowDown, Minus, Zap } from 'lucide-react'
import type { OrderPriority } from '../types'

export const PRIORITIES: OrderPriority[] = ['high', 'medium', 'low']
export const PRIORITY_LABELS: Record<OrderPriority, string> = { high: 'High', medium: 'Medium', low: 'Low' }
const ICONS = { high: Zap, medium: Minus, low: ArrowDown }

/** Sort rank: High first. Orders without a priority count as Medium. */
export const priorityRank = (priority?: OrderPriority | null) => (priority === 'high' ? 0 : priority === 'low' ? 2 : 1)

/** The priority shown everywhere: color, icon and text (never color alone). */
export function PriorityBadge({ priority = 'medium', compact = false }: { priority?: OrderPriority; compact?: boolean }) {
  const Icon = ICONS[priority] ?? Minus
  return (
    <span className={`priority-badge priority-badge--${priority}${compact ? ' priority-badge--compact' : ''}`} title={`${PRIORITY_LABELS[priority]} priority`}>
      <Icon size={13} aria-hidden="true" />
      {compact ? PRIORITY_LABELS[priority] : `${PRIORITY_LABELS[priority]} priority`}
    </span>
  )
}

interface SelectProps {
  value?: OrderPriority
  onChange: (priority: OrderPriority) => void
  disabled?: boolean
  /** Accessible name, e.g. "Priority of order PO-123". */
  label: string
  compact?: boolean
}

/** Admins change the priority with a native select styled like the badge. */
export function PrioritySelect({ value = 'medium', onChange, disabled, label, compact = false }: SelectProps) {
  const Icon = ICONS[value] ?? Minus
  return (
    <span className={`priority-badge priority-badge--${value} priority-select${compact ? ' priority-badge--compact' : ''}`}
      onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
      <Icon size={13} aria-hidden="true" />
      <select aria-label={label} value={value} disabled={disabled} onChange={(event) => onChange(event.target.value as OrderPriority)}>
        {PRIORITIES.map(item => <option key={item} value={item}>{compact ? PRIORITY_LABELS[item] : `${PRIORITY_LABELS[item]} priority`}</option>)}
      </select>
    </span>
  )
}
