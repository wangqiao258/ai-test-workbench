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
  children,
}: {
  summary: string
  impact: string
  expected?: string
  actual?: string
  rootCause: string
  children?: ReactNode
}) {
  return (
    <>
      <Field label="结论">{summary || '—'}</Field>
      <Field label="影响">{impact || '—'}</Field>
      <Field label="预期 vs 实际">
        <b>预期：</b>
        {expected || '未提供'}
        <br />
        <b>实际：</b>
        {actual || '未提供'}
      </Field>
      {children}
      <Field label="根因判断（AI）">{rootCause || '—'}</Field>
    </>
  )
}
