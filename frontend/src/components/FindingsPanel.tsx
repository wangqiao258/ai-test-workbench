import { useEffect, useRef, useState } from 'react'
import type { AppData, Defect, Exchange, Finding, Navigate, NavState, Run, ToastTone, Verdict } from '../types'
import { cmpSeverityThenTime, findingTarget, formatDateTime, latestOccurrence, occurrenceForCase } from '../utils/format'
import { EmptyState, FindingTypeBadge, Icon, Segmented, VerdictStamp } from './ui'
import { DefectReport } from './DefectReport'

interface Props {
  run: Run
  nodeid: string
  data: AppData
  nav: NavState
  navigate: Navigate
  onJudge: (id: string, verdict: Verdict, note: string) => Promise<{ finding: Finding; defect?: Defect }>
  onToast: (text: string, tone?: ToastTone) => void
  verification?: Record<string, unknown>
  exchanges?: Exchange[]
  open?: boolean
  onClose?: () => void
}

type Filter = 'pending' | 'judged' | 'all'

function findingVerdict(status: Finding['status']): Verdict {
  if (status === 'confirmed') return 'confirm'
  if (status === 'rejected') return 'reject'
  return 'false-positive'
}

export function FindingsPanel({
  run,
  nodeid,
  data,
  nav,
  navigate,
  onJudge,
  onToast,
  verification,
  exchanges,
  open,
  onClose,
}: Props) {
  const [filter, setFilter] = useState<Filter>('pending')
  const [verdict, setVerdict] = useState<Verdict | null>(null)
  const [note, setNote] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const activeCardRef = useRef<HTMLElement | null>(null)

  const roots = data.findings.filter((item) => item.isClusterRoot)
  const caseFindings = roots.filter((item) => occurrenceForCase(item, run.id, nodeid))
  const pendingCount = caseFindings.filter((item) => item.status === 'pending').length
  const judgedCount = caseFindings.length - pendingCount
  const filtered = caseFindings
    .filter((item) => {
      if (filter === 'pending') return item.status === 'pending'
      if (filter === 'judged') return item.status !== 'pending'
      return true
    })
    .sort(cmpSeverityThenTime)

  useEffect(() => {
    setVerdict(null)
    setNote('')
    setFilter('pending')
  }, [run.id, nodeid])

  useEffect(() => {
    setVerdict(null)
    setNote('')
  }, [nav.findingId])

  useEffect(() => {
    if (!nav.findingId) return
    const target = data.findings.find((item) => item.id === nav.findingId)
    if (target) {
      const root = data.findings.find((item) => item.isClusterRoot && item.id === target.clusterId) ?? target
      setFilter(root.status === 'pending' ? 'pending' : 'judged')
    }
  }, [data.findings, nav.findingId])

  useEffect(() => {
    activeCardRef.current?.scrollIntoView({ block: 'nearest' })
  }, [filter, nodeid, nav.findingId, run.id])

  const submitJudge = async (finding: Finding) => {
    if (!verdict || submitting) return
    setSubmitting(true)
    try {
      await onJudge(finding.id, verdict, note.trim())
      setVerdict(null)
      setNote('')
      const next = data.findings
        .filter((item) => item.isClusterRoot && item.status === 'pending' && item.id !== finding.id)
        .sort(cmpSeverityThenTime)[0]
      navigate(next ? findingTarget(next) : { findingId: '' })
    } catch {
      onToast('提交评审失败，请重试', 'danger')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <aside className={`pane pane-right ${open ? 'is-open' : ''}`}>
      <div className="trial-head">
        <div>
          <span className="eyebrow">DEFECT REPORT / 缺陷</span>
          <h2>缺陷报告</h2>
          <p>审阅左侧选中用例的缺陷报告，确认后生成缺陷。</p>
        </div>
        <div className="trial-head-actions">
          {onClose && (
            <button type="button" className="icon-btn trial-close" aria-label="关闭评审面板" onClick={onClose}>
              <Icon name="x" size={16} />
            </button>
          )}
        </div>
      </div>

      <div className="trial-body">
        <div className="findings-head">
          <h3>
            本用例缺陷报告
            <span className="count-pill">{caseFindings.length}</span>
          </h3>
          <Segmented
            size="sm"
            value={filter}
            onChange={(value) => setFilter(value)}
            options={[
              { value: 'pending', label: '待评审', count: pendingCount },
              { value: 'judged', label: '已处理', count: judgedCount },
              { value: 'all', label: '全部', count: caseFindings.length },
            ]}
          />
        </div>

        <div className="findings-list">
          {filtered.length ? (
            filtered.map((finding) => {
              const current = occurrenceForCase(finding, run.id, nodeid) ?? latestOccurrence(finding)
              const target = findingTarget(finding, current)
              const active = nav.findingId === finding.id || nav.findingId === current?.id
              const isPending = finding.status === 'pending'
              return (
                <article
                  key={finding.id}
                  ref={active ? activeCardRef : undefined}
                  className={`finding-card ${active ? 'is-active' : ''} ${isPending ? '' : 'is-judged'}`}
                  onClick={() => navigate(target)}
                >
                  <div className="finding-top">
                    <FindingTypeBadge type={finding.type} />
                    {!!finding.method && <span className="warn-chip">{finding.method}</span>}
                    {finding.expectedSource === 'legacy' && <span className="warn-chip">历史格式</span>}
                    {finding.occurrenceCount > 1 && <span className="warn-chip">{finding.occurrenceCount} 次复现</span>}
                    <span className="mono-id">{finding.id}</span>
                  </div>
                  <h4 className="finding-title">{finding.title}</h4>
                  {!active && <p className="finding-summary">{finding.summary}</p>}
                  <div className="finding-meta">
                    <span className="finding-case">
                      <Icon name="file" size={12} />
                      {(current?.nodeid ?? finding.nodeid).split('::')[1] ?? current?.nodeid ?? finding.nodeid}
                    </span>
                  </div>

                  {active && (
                    <div className="finding-detail">
                      <DefectReport
                        finding={finding}
                        run={run}
                        exchanges={exchanges}
                        verification={verification}
                      />

                      {isPending ? (
                        <div className="judge-form">
                          <div className="judge-form-head">
                            <span className="field-label">你的评审意见</span>
                            <span className="judge-hint">确认后才会生成缺陷</span>
                          </div>
                          <div className="verdict-buttons">
                            {([
                              ['confirm', '确认缺陷', 'check', 'verdict-btn-confirm'],
                              ['reject', '驳回', 'x', 'verdict-btn-reject'],
                              ['false-positive', '误报', 'alert', 'verdict-btn-false'],
                            ] as const).map(([value, label, icon, tone]) => (
                              <button
                                key={value}
                                type="button"
                                className={`verdict-btn ${tone} ${verdict === value ? 'is-active' : ''}`}
                                onClick={(event) => {
                                  event.stopPropagation()
                                  setVerdict(value)
                                }}
                              >
                                <Icon name={icon} size={14} />
                                {label}
                              </button>
                            ))}
                          </div>
                          <textarea
                            className="textarea"
                            value={note}
                            rows={3}
                            placeholder="补充判断依据（可选），例如复现条件、环境差异、历史缺陷编号"
                            onClick={(event) => event.stopPropagation()}
                            onChange={(event) => setNote(event.target.value)}
                          />
                          <button
                            type="button"
                            className="btn btn-primary btn-block"
                            disabled={!verdict || submitting}
                            onClick={(event) => {
                              event.stopPropagation()
                              submitJudge(finding)
                            }}
                          >
                            {submitting ? '提交中…' : '提交评审'}
                          </button>
                        </div>
                      ) : (
                        <div className="judged-block">
                          <div className="judged-head">
                            <VerdictStamp verdict={findingVerdict(finding.status)} />
                            <span className="judged-time">
                              {finding.judgedAt ? formatDateTime(finding.judgedAt) : '—'}
                            </span>
                            {finding.defectId && (
                              <button
                                type="button"
                                className="inline-link"
                                onClick={(event) => {
                                  event.stopPropagation()
                                  navigate({
                                    module: 'defects',
                                    defectId: finding.defectId ?? '',
                                  })
                                }}
                              >
                                查看缺陷 {finding.defectId}
                              </button>
                            )}
                          </div>
                          <p className="judged-note">{finding.note || '未填写评审理由。'}</p>
                        </div>
                      )}
                    </div>
                  )}
                </article>
              )
            })
          ) : (
            <EmptyState
              icon="shield"
              title={
                caseFindings.length === 0
                  ? '本用例没有缺陷报告'
                  : filter === 'pending'
                    ? '本用例的缺陷报告已全部评审'
                    : '本用例暂无已处理报告'
              }
              description={
                caseFindings.length === 0
                  ? '展开下方「本批次其他发现」查看其他用例，或切换到有报告的用例。'
                  : filter === 'pending'
                    ? '切换「已处理」回看评审记录。'
                    : 'AI 尚未为该用例提交缺陷报告。'
              }
              action={
                filter === 'pending' && caseFindings.length > 0 ? (
                  <button type="button" className="btn" onClick={() => setFilter('judged')}>
                    查看已处理
                  </button>
                ) : undefined
              }
            />
          )}
        </div>
      </div>
    </aside>
  )
}
