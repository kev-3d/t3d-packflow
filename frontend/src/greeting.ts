/** "Good morning" 05:00–11:59, "Good afternoon" 12:00–17:59, "Good evening" otherwise (local time). */
export function greetingFor(now: Date): string {
  const hour = now.getHours()
  if (hour >= 5 && hour < 12) return 'Good morning'
  if (hour >= 12 && hour < 18) return 'Good afternoon'
  return 'Good evening'
}

/** First name to greet: the first word of the full name, else the part of the email before "@". */
export function greetingName(fullName?: string | null, email?: string | null): string {
  const first = (fullName || '').trim().split(/\s+/)[0]
  if (first) return first
  return (email || '').split('@')[0].trim()
}
