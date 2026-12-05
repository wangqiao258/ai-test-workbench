import type { ReactNode } from 'react'
import type { FindingReportData } from '../types'

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="finding-field">
      <span className="field-label">{label}</span>
      <p>{children}</p>
    </div>
  )
}

/** 人工阅读层：结论、影响、预期/实际并列，证据由调用方插在事实与根因之间。 */
export function FindingReport({
  summary,
  impact,
  expected,
  actual,
  rootCause,
  scenarioKey,
  method,
  expectedSource,
  report,
  children,
}: {
  summary: string
  impact: string
  expected?: string
  actual?: string
  rootCause: string
  scenarioKey?: string
  method?: string
  expectedSource?: string
  report?: FindingReportData
  children?: ReactNode
}) {
  const environment = Object.entries(report?.environment ?? {})
    .filter(([, value]) => value)
    .map(([key, value]) => `${key}=${value}`)
    .join(' / ')
  return (
    <>
      {(scenarioKey || method) && (
        <Field label="验证格子">
          {`${method || '—'} · ${scenarioKey || '—'}${expectedSource ? ` · 预期来自${expectedSource}` : ''}`}
        </Field>
      )}
      {report?.version === 'bug-contract-v1' && (
        <>
          <Field label="复现">
            {`${report.repro || '—'}${report.steps?.length ? `；步骤：${report.steps.join(' → ')}` : ''}`}
          </Field>
          {environment && <Field label="环境">{environment}</Field>}
        </>
      )}
      <Field label="结论">{summary || '—'}</Field>
      <Field label="影响">{impact || '—'}</Field>
      <Field label="预期 vs 实际">
        {`预期：${expected || '未提供'}；实际：${actual || '未提供'}`}
      </Field>
      {children}
      <Field label="根因（人工补充）">{rootCause || '—'}</Field>
    </>
  )
}
