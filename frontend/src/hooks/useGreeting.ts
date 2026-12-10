import { useEffect, useState } from 'react'
import { greetingFor } from '../greeting'

/** The greeting for the current time, refreshed every minute so it changes while the page stays open. */
export function useGreeting(): string {
  const [greeting, setGreeting] = useState(() => greetingFor(new Date()))
  useEffect(() => {
    const timer = window.setInterval(() => setGreeting(greetingFor(new Date())), 60_000)
    return () => window.clearInterval(timer)
  }, [])
  return greeting
}
