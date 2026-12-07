import type { ReactNode } from 'react'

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
  children?: ReactNode
}) {
  const conclusion = summary.includes('验证未通过；')
    ? summary.replace(/验证未通过；.*$/, '验证未通过')
    : summary
  return (
    <>
      {(scenarioKey || method) && (
        <Field label="验证格子">
          {`${method || '—'} · ${scenarioKey || '—'}${expectedSource ? ` · 预期来自${expectedSource}` : ''}`}
        </Field>
      )}
      <Field label="结论">{conclusion || '—'}</Field>
      <Field label="影响">{impact || '—'}</Field>
      <Field label="预期 vs 实际">
        {`预期：${expected || '未提供'}；实际：${actual || '未提供'}`}
      </Field>
      {children}
      {rootCause && <Field label="根因（人工补充）">{rootCause}</Field>}
    </>
  )
}
