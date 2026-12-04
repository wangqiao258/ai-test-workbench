import { marked } from 'marked'
import DOMPurify from 'dompurify'

marked.setOptions({ gfm: true, breaks: false })

export function renderMarkdown(source: string): string {
  let index = 0
  const html = (marked.parse(source) as string).replace(
    /<h([1-6])>/g,
    (tag) => `${tag.slice(0, 3)} id="md-h-${index++}">`,
  )
  return DOMPurify.sanitize(html, {
    USE_PROFILES: { html: true },
    ADD_ATTR: ['target', 'rel', 'id'],
  })
}
