import { useEffect, useState } from 'react'

/**
 * Delays a value until it stops changing.
 *
 * Used for search boxes: without it every keystroke is a request,
 * and typing a nine-letter name fires nine of them for one answer.
 */
export function useDebounced<T>(value: T, delay = 350): T {
  const [settled, setSettled] = useState(value)

  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])

  return settled
}
