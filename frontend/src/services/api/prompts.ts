import { fetchJson } from './client'

export interface PromptVersion {
  id: string
  savedAt?: string
  savedBy?: string
  note?: string
  version?: string
}

export interface PromptState {
  source: 'runtime' | 'default'
  version?: string
  content: Record<string, unknown>
  versions: PromptVersion[]
}

export const fetchPrompts = () => fetchJson<PromptState>('/prompts')

export const savePrompts = (
  body:
    | { action: 'publish'; content: Record<string, unknown>; note?: string }
    | { action: 'activate'; version: string },
) => fetchJson<PromptState>('/prompts', { method: 'PUT', body: JSON.stringify(body) })
