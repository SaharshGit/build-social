import { useEffect, useState } from 'react'

/** The phone layout's breakpoint; styles.css uses the same width. */
export const PHONE = '(max-width: 760px)'

/** True while the CSS media query matches, updating when the window is resized or the phone is rotated. */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const list = window.matchMedia(query)
    const onChange = () => setMatches(list.matches)
    onChange()
    list.addEventListener('change', onChange)
    return () => list.removeEventListener('change', onChange)
  }, [query])
  return matches
}
