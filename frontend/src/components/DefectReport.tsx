import type { ReactNode } from 'react'
import type { Exchange, Finding, Run } from '../types'

const LEVELS: Record<string, string> = { critical: 'S1', major: 'S2', minor: 'S3' }
const SEVERITIES = ['S1', 'S2', 'S3', 'S4']

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="finding-field">
      <span className="field-label">{label}</span>
      <p>{children}</p>
    </div>
  )
}

function textOf(value: unknown) {
  if (value === null || value === undefined || value === '') return ''
  return Array.isArray(value) ? value.map(String).join('；') : typeof value === 'object' ? JSON.stringify(value) : String(value)
}

function pathOf(url: string) {
  try {
    return new URL(url).pathname
  } catch {
    return url
  }
}

function bizOf(exchange: Exchange) {
  try {
    const body = JSON.parse(exchange.response.body) as { code?: unknown; msg?: unknown }
    return typeof body.code === 'number' ? { code: body.code, msg: String(body.msg ?? '') } : null
  } catch {
    return null
  }
}

function observedOf(exchanges: Exchange[]) {
  for (const item of [...exchanges].reverse()) {
    const biz = bizOf(item)
    if (biz && biz.code !== 0) return `HTTP ${item.status} · code ${biz.code}${biz.msg ? ` · ${biz.msg}` : ''}`
    if (item.status >= 400) return `HTTP ${item.status}`
  }
  return ''
}

/** 缺陷报告：标题由卡片头部承担；环境/复现率/附件由平台生成，AI 只补人话字段。 */
export function DefectReport({
  finding,
  run,
  exchanges = [],
  verification,
}: {
  finding: Finding
  run: Run
  exchanges?: Exchange[]
  verification?: Record<string, unknown>
}) {
  const card = verification ?? {}
  const aiSteps = Array.isArray(card.steps) ? card.steps.map(String).filter(Boolean) : []
  const steps = aiSteps.length
    ? aiSteps.map((step) => step.replace(/^\d+[.、]\s*/, ''))
    : exchanges.map((item) => {
        const biz = bizOf(item)
        return `${item.method} ${pathOf(item.url)} → HTTP ${item.status}${biz ? ` · code ${biz.code}` : ''}`
      })
  const observed = observedOf(exchanges)
  const aiActual = textOf(card.actual)
  const actual = aiActual || observed || finding.actual || '—'
  const expected = textOf(card.expected) || finding.expected || '—'
  const env = [textOf(card.environment) || run.environment, run.branch && `${run.branch}@${run.commit.slice(0, 7)}`]
    .filter(Boolean)
    .join(' / ')
  const level = SEVERITIES.includes(textOf(card.severity))
    ? textOf(card.severity)
    : LEVELS[finding.suggestedSeverity] ?? finding.suggestedSeverity
  const mismatch = !!aiActual && !!observed && !observed.split(' · ').some((token) => aiActual.includes(token.replace('code ', '')))
  const analysis = card.analysis && typeof card.analysis === 'object' ? (card.analysis as Record<string, unknown>) : {}
  const layer = textOf(analysis.layer)
  const ruledOut = textOf(analysis.ruled_out) || textOf(card.ruled_out)
  const falsify = textOf(analysis.falsify_if) || textOf(card.falsify_if)
  return (
    <>
      <Field label="环境">{env || '—'}</Field>
      <Field label="复现步骤">
        <span style={{ whiteSpace: 'pre-wrap' }}>
          {steps.map((step, index) => `${index + 1}. ${step}`).join('\n') || '—'}
        </span>
      </Field>
      <Field label="实际结果">{mismatch ? `${actual}（与抓包不一致）` : actual}</Field>
      <Field label="预期结果">{expected}</Field>
      <Field label="复现率">{finding.occurrenceCount ? `${finding.occurrenceCount} 次复现（平台统计）` : '—'}</Field>
      <Field label="严重级别">{`${level}（${card.severity ? 'AI 建议' : '平台建议'}）`}</Field>
      <Field label="附件">HAR / 运行日志 / 原始交换（见证据区）</Field>
      {finding.rootCause && <Field label="根因（人工补充）">{finding.rootCause}</Field>}
      {(layer || ruledOut || falsify) && (
        <details className="logs-block">
          <summary>
            <span>AI 归因</span>
            <span className="logs-hint" />
          </summary>
          <div className="detail-part">
            {layer && <Field label="失败层">{layer}</Field>}
            {ruledOut && <Field label="已排除">{ruledOut}</Field>}
            {falsify && <Field label="反证条件">{falsify}</Field>}
          </div>
        </details>
      )}
    </>
  )
}
