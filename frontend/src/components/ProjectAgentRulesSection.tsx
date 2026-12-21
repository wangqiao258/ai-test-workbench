import { useEffect, useState } from 'react'
import {
  api,
  type AgentRules,
  type AgentRulesInput,
  type PlatformRule,
  type RuleDiff,
} from '../services/api'
import { Icon } from './ui'

interface Props {
  projectId: string
  canEdit: boolean
}

export function ProjectAgentRulesSection({ projectId, canEdit }: Props) {
  const [mode, setMode] = useState<'append' | 'replace'>('append')
  const [additions, setAdditions] = useState('')
  const [platform, setPlatform] = useState<PlatformRule[]>([])
  const [overrides, setOverrides] = useState<Record<string, string>>({})
  const [disabled, setDisabled] = useState<string[]>([])
  const [isCustom, setIsCustom] = useState(false)
  const [effective, setEffective] = useState<string[]>([])
  const [diff, setDiff] = useState<RuleDiff | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [resetArmed, setResetArmed] = useState(false)

  const apply = (data: AgentRules) => {
    setMode(data.mode)
    setAdditions(data.additions.join('\n'))
    setPlatform(data.platform)
    setOverrides(data.overrides)
    setDisabled(data.disabled)
    setIsCustom(data.isCustom)
    setEffective(data.rules)
    setDiff(data.diff)
  }

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError('')
    api
      .fetchAgentRules(projectId)
      .then((data) => {
        if (alive) apply(data)
      })
      .catch((err) => {
        if (alive) {
          setError(err instanceof Error ? err.message : '读取项目规则失败')
        }
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [projectId])

  const input = (): AgentRulesInput => ({
    mode,
    rules: additions
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean),
    overrides,
    disabled,
  })

  const toggle = (key: string, enabled: boolean) => {
    setDisabled((prev) => (enabled ? prev.filter((item) => item !== key) : [...prev, key]))
    setDiff(null)
    setNotice('')
  }

  const override = (key: string, value: string) => {
    setOverrides((prev) => {
      const next = { ...prev }
      if (value.trim()) next[key] = value
      else delete next[key]
      return next
    })
    setDiff(null)
    setNotice('')
  }

  const save = async (dryRun: boolean) => {
    if (saving) return
    setSaving(true)
    setError('')
    setNotice('')
    try {
      const saved = await api.saveAgentRules(projectId, input(), dryRun)
      if (dryRun) {
        setDiff(saved.diff)
        setNotice('已生成预览，确认后再保存')
      } else {
        apply(saved)
        setDiff(null)
        setResetArmed(false)
        setNotice('已保存规则，下一次 AI 调用 whoami 立即生效')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存项目规则失败')
    } finally {
      setSaving(false)
    }
  }

  const reset = async () => {
    if (saving) return
    if (!resetArmed) {
      setResetArmed(true)
      return
    }
    setSaving(true)
    setError('')
    setNotice('')
    try {
      const restored = await api.resetAgentRules(projectId)
      apply(restored)
      setDiff(null)
      setResetArmed(false)
      setNotice('已恢复默认规则')
    } catch (err) {
      setError(err instanceof Error ? err.message : '恢复默认规则失败')
    } finally {
      setSaving(false)
    }
  }

  const projectRuleCount = additions.split('\n').filter((line) => line.trim()).length

  return (
    <section className="token-section" aria-label="项目补充规则">
      <div className="token-section-head">
        <div>
          <h4>项目补充规则</h4>
          <p>
            平台接入契约固定保留；项目规则只写本项目特有的事实与偏好（入口、环境、账号/数据准备、框架、命名、业务优先级），不要复述平台协议。保存前可预览变更，通过 whoami 下发给 AI。
          </p>
        </div>
        <span className="token-count">{isCustom ? '已自定义' : '默认规则'}</span>
      </div>

      {loading ? (
        <p className="token-hint">正在读取项目规则…</p>
      ) : (
        <>
          <label className="form-field form-field-wide">
            <span>规则模式</span>
            <select
              className="select select-sm"
              value={mode}
              disabled={!canEdit}
              onChange={(event) => {
                setMode(event.target.value as 'append' | 'replace')
                setDiff(null)
                setNotice('')
              }}
            >
              <option value="append">追加：保留平台契约，叠加项目规则（推荐）</option>
              <option value="replace">替换：用下方列表替换平台可调整的指导规则（平台契约仍保留）</option>
            </select>
          </label>

          <div className="agent-rule-list">
            {platform.map((rule) => (
              <div className="agent-rule-row" key={rule.key}>
                <label className="agent-rule-toggle">
                  <input
                    type="checkbox"
                    checked={!disabled.includes(rule.key)}
                    disabled={!canEdit || rule.locked || mode === 'replace'}
                    onChange={(event) => toggle(rule.key, event.target.checked)}
                  />
                  <span>{rule.text}</span>
                </label>
                <span className="agent-rule-tag">{rule.locked ? '平台契约' : '可调整'}</span>
                {!rule.locked && mode === 'append' && (
                  <input
                    className="agent-rule-override"
                    placeholder="覆盖文案（留空使用默认）"
                    value={overrides[rule.key] ?? ''}
                    disabled={!canEdit}
                    onChange={(event) => override(rule.key, event.target.value)}
                  />
                )}
              </div>
            ))}
          </div>

          <label className="form-field form-field-wide">
            <span>{mode === 'append' ? '项目补充规则（事实与偏好）' : '替换平台指导规则'}</span>
            <textarea
              className="textarea"
              rows={8}
              value={additions}
              readOnly={!canEdit}
              spellCheck={false}
              onChange={(event) => {
                setAdditions(event.target.value)
                setDiff(null)
                setNotice('')
              }}
            />
          </label>

          {canEdit && (
            <div className="token-create">
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => void save(true)}
                disabled={saving}
              >
                预览变更
              </button>
              <button
                type="button"
                className="btn btn-primary btn-xs"
                onClick={() => void save(false)}
                disabled={saving}
              >
                <Icon name="check" size={13} />
                {saving ? '保存中…' : '保存规则'}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => void reset()}
                disabled={saving || !isCustom}
              >
                {resetArmed ? '确认恢复默认' : '恢复默认'}
              </button>
            </div>
          )}

          {diff && (
            <div className="agent-rule-diff">
              {diff.added.map((text, index) => (
                <p key={`add-${index}`} className="agent-rule-diff-add">
                  + {text}
                </p>
              ))}
              {diff.removed.map((text, index) => (
                <p key={`del-${index}`} className="agent-rule-diff-del">
                  - {text}
                </p>
              ))}
              {!diff.added.length && !diff.removed.length && (
                <p className="token-hint">与当前生效规则一致</p>
              )}
            </div>
          )}

          <p className="token-hint">
            共 {platform.length} 条平台规则，其中不可调整{' '}
            {platform.filter((rule) => rule.locked).length} 条；追加 {projectRuleCount} 条项目规则。
          </p>

          <details style={{ marginTop: 10 }}>
            <summary className="token-hint">最终生效规则（{effective.length} 条，AI 调用时实际收到）</summary>
            {effective.map((text, index) => (
              <p key={index} className="token-hint">{index + 1}. {text}</p>
            ))}
          </details>
        </>
      )}

      {error && <p className="dialog-error">{error}</p>}
      {notice && <p className="token-hint">{notice}</p>}
    </section>
  )
}
