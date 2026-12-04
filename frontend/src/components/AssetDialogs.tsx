import { useEffect, useState, type ChangeEvent } from 'react'
import type { HttpMethod, OpenApiDoc, Operation, Requirement } from '../types'
import type { OpenApiImportInput, OperationInput } from '../services/api'
import { DialogShell } from './ui'

export interface RequirementDraft {
  externalId: string
  title: string
  contentMd: string
}

const stripMarkdownExt = (name: string) => name.replace(/\.(md|markdown)$/i, '').trim()
/** 标题取首个一级标题，并去掉 Markdown 转义（如 \_ \&），避免列表里出现反斜杠。 */
const firstHeading = (markdown: string) =>
  (markdown.match(/^\s*#\s+(.+)$/m)?.[1] ?? '').replace(/\\([!-/:-@[-`{-~])/g, '$1').trim()

interface RequirementImportDialogProps {
  open: boolean
  existingIds: string[]
  onCancel: () => void
  onSubmit: (drafts: RequirementDraft[]) => Promise<void>
}

/** 导入需求文档：每篇 Markdown 一条记录，编号取文件名，标题取首个一级标题。 */
export function RequirementImportDialog({ open, existingIds, onCancel, onSubmit }: RequirementImportDialogProps) {
  const [drafts, setDrafts] = useState<RequirementDraft[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setDrafts([])
    setError('')
    setBusy(false)
  }, [open])

  const pickFiles = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!files.length) return
    try {
      const loaded = await Promise.all(
        files.map(async (file) => {
          const contentMd = await file.text()
          const externalId = stripMarkdownExt(file.name)
          return { externalId, title: firstHeading(contentMd) || externalId, contentMd }
        }),
      )
      setDrafts((prev) => [...prev, ...loaded])
      setError('')
    } catch {
      setError('读取文件失败')
    }
  }

  const patch = (index: number, next: Partial<RequirementDraft>) =>
    setDrafts((prev) => prev.map((item, i) => (i === index ? { ...item, ...next } : item)))

  const submit = async () => {
    if (busy) return
    if (!drafts.length) {
      setError('请先选择 Markdown 文件')
      return
    }
    const cleaned = drafts.map((item) => ({
      ...item,
      externalId: item.externalId.trim(),
      title: item.title.trim(),
    }))
    if (cleaned.some((item) => !item.externalId || item.externalId.length > 128)) {
      setError('需求编号不能为空，且不超过 128 个字符')
      return
    }
    setBusy(true)
    setError('')
    try {
      await onSubmit(cleaned)
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入需求失败')
      setBusy(false)
    }
  }

  return (
    <DialogShell
      open={open}
      className="dialog-project"
      title="导入需求文档"
      description="每篇 Markdown 导入为一条需求文档：编号取文件名，标题取首个一级标题；同编号会覆盖已有文档，图片引用按原样保留。"
      icon="file"
      wide
      busy={busy}
      busyText="导入中…"
      error={error}
      submitText="导入需求"
      canSubmit={drafts.length > 0}
      onCancel={onCancel}
      onSubmit={submit}
    >
      <div className="form-grid">
        <label className="btn btn-ghost btn-xs form-field-wide" style={{ justifySelf: 'start' }}>
          选择 .md 文件（可多选）
          <input
            type="file"
            accept=".md,.markdown,text/markdown"
            multiple
            hidden
            onChange={(event) => void pickFiles(event)}
          />
        </label>
        <div className="form-field form-field-wide">
          <span>待导入文档</span>
          <div className="entry-list">
            {drafts.map((item, index) => (
              <div className="entry-row" key={index}>
                <input
                  aria-label="需求编号"
                  value={item.externalId}
                  spellCheck={false}
                  onChange={(event) => patch(index, { externalId: event.target.value })}
                />
                <input
                  aria-label="标题"
                  value={item.title}
                  onChange={(event) => patch(index, { title: event.target.value })}
                />
                <em>
                  {item.contentMd.length} 字符
                  {existingIds.includes(item.externalId.trim()) ? ' · 将覆盖已有文档' : ''}
                </em>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setDrafts((prev) => prev.filter((_, i) => i !== index))}
                >
                  移除
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>
    </DialogShell>
  )
}

interface RequirementEditDialogProps {
  open: boolean
  initial?: Requirement | null
  onCancel: () => void
  onSubmit: (input: { title: string; contentMd: string }) => Promise<void>
}

export function RequirementEditDialog({ open, initial, onCancel, onSubmit }: RequirementEditDialogProps) {
  const [title, setTitle] = useState('')
  const [contentMd, setContentMd] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setTitle(initial?.title ?? '')
    setContentMd(initial?.contentMd ?? '')
    setError('')
    setBusy(false)
  }, [open, initial])

  const submit = async () => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await onSubmit({ title: title.trim(), contentMd })
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存需求失败')
      setBusy(false)
    }
  }

  return (
    <DialogShell
      open={open}
      className="dialog-project"
      title="编辑需求文档"
      description={`编号 ${initial?.id ?? ''} 是追溯主键，创建后不可修改；正文中的图片引用按原样保留。`}
      icon="file"
      wide
      busy={busy}
      error={error}
      submitText="保存修改"
      canSubmit
      onCancel={onCancel}
      onSubmit={submit}
    >
      <div className="form-grid">
        <label className="form-field form-field-wide">
          <span>标题</span>
          <input value={title} onChange={(event) => setTitle(event.target.value)} />
        </label>
        <label className="form-field form-field-wide">
          <span>需求正文（Markdown）</span>
          <textarea
            className="textarea"
            rows={13}
            value={contentMd}
            spellCheck={false}
            onChange={(event) => setContentMd(event.target.value)}
          />
        </label>
      </div>
    </DialogShell>
  )
}

interface OpenApiImportDialogProps {
  open: boolean
  onCancel: () => void
  onSubmit: (input: OpenApiImportInput) => Promise<void>
}

export function OpenApiImportDialog({ open, onCancel, onSubmit }: OpenApiImportDialogProps) {
  const [externalId, setExternalId] = useState('')
  const [title, setTitle] = useState('')
  const [version, setVersion] = useState('')
  const [content, setContent] = useState('')
  const [filename, setFilename] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setExternalId('')
    setTitle('')
    setVersion('')
    setContent('')
    setFilename('')
    setError('')
    setBusy(false)
  }, [open])

  const pickFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    if (!file) return
    try {
      const text = await file.text()
      setContent(text)
      setFilename(file.name)
      if (!externalId) {
        setExternalId(file.name.replace(/\.(json|ya?ml)$/i, ''))
      }
      setError('')
    } catch {
      setError('读取文件失败')
    } finally {
      event.target.value = ''
    }
  }

  const submit = async () => {
    if (busy) return
    if (!externalId.trim()) {
      setError('请填写文档编号')
      return
    }
    if (!content.trim()) {
      setError('请粘贴 OpenAPI 文档或选择文件')
      return
    }
    setBusy(true)
    setError('')
    try {
      await onSubmit({
        externalId: externalId.trim(),
        content,
        title: title.trim(),
        version: version.trim(),
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入 OpenAPI 失败')
      setBusy(false)
    }
  }

  return (
    <DialogShell
      open={open}
      className="dialog-project"
      title="导入 OpenAPI 文档"
      description="粘贴或选择 OpenAPI 3.x 文档，支持 JSON / YAML，以及 HEAD / OPTIONS / TRACE 等方法。同一编号再次导入会覆盖原契约。"
      icon="file"
      wide
      busy={busy}
      error={error}
      submitText="解析并导入"
      canSubmit={Boolean(externalId.trim() && content.trim())}
      onCancel={onCancel}
      onSubmit={submit}
    >
      <div className="form-grid">
        <label className="form-field">
          <span>文档编号 *</span>
          <input
            value={externalId}
            placeholder="DOC-ORDER"
            spellCheck={false}
            onChange={(event) => setExternalId(event.target.value)}
          />
        </label>
        <label className="form-field">
          <span>文档标题</span>
          <input value={title} placeholder="订单服务接口" onChange={(event) => setTitle(event.target.value)} />
        </label>
        <label className="form-field">
          <span>版本</span>
          <input value={version} placeholder="v1.4" onChange={(event) => setVersion(event.target.value)} />
        </label>
        <label className="form-field">
          <span>从文件读取</span>
          <span className="file-pick">
            <input type="file" accept=".json,.yaml,.yml,application/json,text/yaml" onChange={pickFile} />
            <em>{filename || '选择 .json / .yaml / .yml'}</em>
          </span>
        </label>
        <label className="form-field form-field-wide">
          <span>文档内容 *</span>
          <textarea
            className="textarea textarea-code"
            rows={14}
            value={content}
            placeholder={
              'openapi: 3.0.3\ninfo:\n  title: 订单服务\n  version: 1.4.0\npaths:\n  /orders:\n    head: ...'
            }
            spellCheck={false}
            onChange={(event) => setContent(event.target.value)}
          />
        </label>
      </div>
    </DialogShell>
  )
}

interface DocSettingsDialogProps {
  open: boolean
  initial: OpenApiDoc | null
  onCancel: () => void
  onSubmit: (input: { title?: string; version?: string; baseUrl?: string; description?: string }) => Promise<void>
}

export function DocSettingsDialog({ open, initial, onCancel, onSubmit }: DocSettingsDialogProps) {
  const [title, setTitle] = useState('')
  const [version, setVersion] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setTitle(initial?.title ?? '')
    setVersion(initial?.version ?? '')
    setBaseUrl(initial?.baseUrl ?? '')
    setDescription(initial?.description ?? '')
    setError('')
    setBusy(false)
  }, [open, initial])

  const submit = async () => {
    if (busy) return
    if (!title.trim()) {
      setError('文档标题不能为空')
      return
    }
    setBusy(true)
    setError('')
    try {
      await onSubmit({
        title: title.trim(),
        version: version.trim(),
        baseUrl: baseUrl.trim(),
        description,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存文档失败')
      setBusy(false)
    }
  }

  return (
    <DialogShell
      open={open}
      className="dialog-project"
      title="编辑契约文档"
      description="只修改文档元信息，接口明细请在右侧接口详情里编辑。"
      icon="file"
      busy={busy}
      error={error}
      submitText="保存修改"
      canSubmit={Boolean(title.trim())}
      onCancel={onCancel}
      onSubmit={submit}
    >
      <div className="form-grid">
        <label className="form-field form-field-wide">
          <span>文档标题 *</span>
          <input value={title} onChange={(event) => setTitle(event.target.value)} />
        </label>
        <label className="form-field">
          <span>版本</span>
          <input value={version} onChange={(event) => setVersion(event.target.value)} />
        </label>
        <label className="form-field">
          <span>契约服务器地址</span>
          <input
            value={baseUrl}
            placeholder="https://api.example.com"
            spellCheck={false}
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </label>
        <label className="form-field form-field-wide">
          <span>描述</span>
          <textarea
            className="textarea"
            rows={5}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>
      </div>
    </DialogShell>
  )
}

const METHOD_OPTIONS: HttpMethod[] = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'TRACE']

interface OperationDialogProps {
  open: boolean
  initial: Operation | null
  onCancel: () => void
  onSubmit: (input: OperationInput) => Promise<void>
}

export function OperationDialog({ open, initial, onCancel, onSubmit }: OperationDialogProps) {
  const [method, setMethod] = useState<HttpMethod>('GET')
  const [path, setPath] = useState('')
  const [summary, setSummary] = useState('')
  const [tag, setTag] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setMethod(initial?.method ?? 'GET')
    setPath(initial?.path ?? '')
    setSummary(initial?.summary ?? '')
    setTag(initial?.tag ?? '')
    setDescription(initial?.description ?? '')
    setError('')
    setBusy(false)
  }, [open, initial])

  const submit = async () => {
    if (busy) return
    if (!path.trim()) {
      setError('接口 path 不能为空')
      return
    }
    setBusy(true)
    setError('')
    try {
      await onSubmit({
        method,
        path: path.trim(),
        summary: summary.trim(),
        tag: tag.trim(),
        description,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存接口失败')
      setBusy(false)
    }
  }

  return (
    <DialogShell
      open={open}
      className="dialog-project"
      title="编辑接口"
      description="调整请求方法、路径与摘要；参数、请求体与响应的结构仍由 OpenAPI 导入维护。"
      icon="layers"
      busy={busy}
      error={error}
      submitText="保存修改"
      canSubmit={Boolean(path.trim())}
      onCancel={onCancel}
      onSubmit={submit}
    >
      <div className="form-grid">
        <label className="form-field">
          <span>请求方法</span>
          <select value={method} onChange={(event) => setMethod(event.target.value as HttpMethod)}>
            {METHOD_OPTIONS.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <label className="form-field">
          <span>Path *</span>
          <input value={path} spellCheck={false} onChange={(event) => setPath(event.target.value)} />
        </label>
        <label className="form-field form-field-wide">
          <span>摘要</span>
          <input value={summary} onChange={(event) => setSummary(event.target.value)} />
        </label>
        <label className="form-field">
          <span>分组</span>
          <input value={tag} onChange={(event) => setTag(event.target.value)} />
        </label>
        <label className="form-field form-field-wide">
          <span>描述</span>
          <textarea
            className="textarea"
            rows={5}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>
      </div>
    </DialogShell>
  )
}
