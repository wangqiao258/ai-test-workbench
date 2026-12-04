import { useCallback, useEffect, useState } from 'react'
import { api, type PromptState } from '../services/api'

/** 平台级全局提示词：结构化 JSON 编辑、发布新版本、历史回滚。 */
export function PromptEditorSection() {
  const [state, setState] = useState<PromptState | null>(null)
  const [text, setText] = useState('')
  const [note, setNote] = useState('')
  const [message, setMessage] = useState('')
  const [isError, setIsError] = useState(false)
  const [busy, setBusy] = useState(false)

  const show = (value: string, error = false) => {
    setMessage(value)
    setIsError(error)
  }
  const apply = (data: PromptState) => {
    setState(data)
    setText(JSON.stringify(data.content, null, 2))
  }

  const load = useCallback(async () => {
    setBusy(true)
    try {
      apply(await api.fetchPrompts())
      show('')
    } catch (err) {
      show(err instanceof Error ? err.message : '读取提示词失败', true)
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const run = async (body: Parameters<typeof api.savePrompts>[0], done: string) => {
    setBusy(true)
    try {
      apply(await api.savePrompts(body))
      show(done)
    } catch (err) {
      show(err instanceof Error ? err.message : '操作失败', true)
    } finally {
      setBusy(false)
    }
  }

  const format = () => {
    try {
      setText(JSON.stringify(JSON.parse(text), null, 2))
      show('已格式化')
    } catch {
      show('JSON 解析失败，请检查格式', true)
    }
  }

  const publish = () => {
    let content: Record<string, unknown>
    try {
      content = JSON.parse(text)
    } catch {
      show('JSON 解析失败，请检查格式', true)
      return
    }
    if (!confirm('发布后所有项目都会使用新提示词，确认发布？')) return
    void run({ action: 'publish', content, note: note.trim() }, '已发布新版本，服务重载后生效')
  }

  const activate = (version: string) => {
    if (confirm(`回滚到 ${version}？`)) void run({ action: 'activate', version }, `已回滚到 ${version}`)
  }

  return (
    <section className="token-section" aria-label="全局提示词">
      <div className="token-section-head">
        <div>
          <h4>全局提示词 · 影响所有项目</h4>
          <p>规则、工具说明与场景模板统一在这里维护；发布后写入 active.json，约 1–2 秒自动生效。</p>
        </div>
        <span className="token-count">
          {state ? (state.source === 'runtime' ? `运行版本 v${state.version}` : '代码默认') : '读取中'}
        </span>
      </div>

      <textarea
        className="textarea"
        rows={20}
        value={text}
        spellCheck={false}
        aria-label="提示词 JSON"
        onChange={(event) => setText(event.target.value)}
      />

      <div className="token-create">
        <input placeholder="版本备注（可选）" value={note} onChange={(event) => setNote(event.target.value)} />
        <button type="button" className="btn btn-ghost btn-xs" onClick={format} disabled={busy}>
          格式化
        </button>
        <button type="button" className="btn btn-ghost btn-xs" onClick={() => void load()} disabled={busy}>
          刷新
        </button>
        <button type="button" className="btn btn-primary btn-xs" onClick={publish} disabled={busy}>
          {busy ? '处理中…' : '发布新版本'}
        </button>
      </div>

      {message && <p className={isError ? 'dialog-error' : 'token-hint'}>{message}</p>}

      <div className="agent-rule-list">
        {state?.versions.length ? (
          state.versions.map((item) => (
            <div className="agent-rule-row" key={item.id}>
              <span>
                {item.id}
                {item.version ? ` · v${item.version}` : ''}
                {item.note ? ` · ${item.note}` : ''}
                {item.savedAt ? ` · ${new Date(item.savedAt).toLocaleString('zh-CN', { hour12: false })}` : ''}
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                style={{ marginLeft: 'auto' }}
                disabled={busy}
                onClick={() => activate(item.id)}
              >
                回滚
              </button>
            </div>
          ))
        ) : (
          <p className="token-hint">还没有发布过版本，当前使用代码内默认提示词。</p>
        )}
      </div>
    </section>
  )
}
