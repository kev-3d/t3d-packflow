import { useLayoutEffect, useRef, type TextareaHTMLAttributes } from 'react'

/** A textarea that grows to show all of its text (no inner scroll bar); it can still be resized by hand. */
export function AutoTextarea({ value, className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement> & { value: string }) {
  const ref = useRef<HTMLTextAreaElement>(null)
  useLayoutEffect(() => {
    const area = ref.current
    if (!area) return
    const fit = () => {
      area.style.height = 'auto'
      const border = area.offsetHeight - area.clientHeight
      area.style.height = `${area.scrollHeight + border}px`
    }
    fit()
    // The width (and so the number of wrapped lines) changes with the window and the layout.
    const observer = new ResizeObserver(() => fit())
    observer.observe(area.parentElement ?? area)
    return () => observer.disconnect()
  }, [value])
  return <textarea ref={ref} value={value} className={`auto-textarea${className ? ` ${className}` : ''}`} rows={2} {...props} />
}
