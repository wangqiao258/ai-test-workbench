import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type {
  AiSummary,
  AppData,
  Defect,
  Finding,
  Navigate,
  NavState,
  RunCase,
  RunStatus,
  ToastTone,
  Verdict,
} from '../types'
import { api } from '../services/api'
import {
  findingTarget,
  formatDateTime,
  formatDuration,
  occurrenceForCase,
  occurrenceForRun,
  severityRank,
} from '../utils/format'
import { EvidencePanel } from './EvidencePanel'
import { FindingsPanel } from './FindingsPanel'
import { RunBatchPicker } from './runs/RunBatchPicker'
import { EmptyState, Icon } from './ui'

interface Props {
  data: AppData
  nav: NavState
  navigate: Navigate
  onJudge: (id: string, verdict: Verdict, note: string) => Promise<{ finding: Finding; defect?: Defect }>
  onToast: (text: string, tone?: ToastTone) => void
  hasMoreRuns: boolean
  loadingMoreRuns: boolean
  onLoadMoreRuns: () => void
}

const STAT_ITEMS: Array<{ key: RunStatus; label: string }> = [
  { key: 'passed', label: '通过' },
  { key: 'failed', label: '失败' },
  { key: 'error', label: '错误' },
  { key: 'skipped', label: '跳过' },
]

function RunHeader() {
  return (
    <header className="view-head">
      <div>
        <h1 className="view-title">运行证据</h1>
        <p className="view-desc">按批次查看运行结果与 HAR 证据。</p>
      </div>
    </header>
  )
}

function RunEmpty({ header, title, description }: { header: ReactNode; title: string; description: string }) {
  return (
    <div className="view">
      {header}
      <div className="view-body">
        <EmptyState icon="play" title={title} description={description} />
      </div>
    </div>
  )
}

export function RunTrialView({
  data,
  nav,
  navigate,
  onJudge,
  onToast,
  hasMoreRuns,
  loadingMoreRuns,
  onLoadMoreRuns,
}: Props) {
  const [onlyFailed, setOnlyFailed] = useState(false)
  const [trialOpen, setTrialOpen] = useState(false)
  const [caseDetails, setCaseDetails] = useState<Record<string, RunCase>>({})
  const [casesByRun, setCasesByRun] = useState<Record<string, RunCase[]>>({})
  const [summary, setSummary] = useState<AiSummary | undefined>(undefined)

  const header = <RunHeader />

  const run = data.runs.find((item) => item.id === nav.runId) ?? data.runs[0]
  const runCases = run ? (run.casesLoaded ? run.cases : casesByRun[run.id]) : undefined
  const runCase = runCases?.find((item) => item.nodeid === nav.evidenceNodeid) ?? runCases?.[0]
  const detailKey = run && runCase ? `${run.id}::${runCase.nodeid}` : ''
  const detail = detailKey ? caseDetails[detailKey] : undefined

  useEffect(() => {
    if (!run || run.casesLoaded || casesByRun[run.id]) return
    const { id: runId } = run
    let alive = true
    api
      .fetchRunCases(nav.projectId, runId)
      .then((items) => alive && setCasesByRun((prev) => ({ ...prev, [runId]: items })))
      .catch(() => alive && setCasesByRun((prev) => ({ ...prev, [runId]: [] })))
    return () => {
      alive = false
    }
  }, [casesByRun, nav.projectId, run])

  useEffect(() => {
    if (!run || !runCase || !detailKey || caseDetails[detailKey]) return
    let alive = true
    api
      .fetchRunCaseDetail(nav.projectId, run.id, runCase.nodeid)
      .then((item) => {
        if (alive) setCaseDetails((prev) => ({ ...prev, [detailKey]: item }))
      })
      .catch(() => {
        if (alive) setCaseDetails((prev) => ({ ...prev, [detailKey]: runCase }))
      })
    return () => {
      alive = false
    }
  }, [caseDetails, detailKey, nav.projectId, run, runCase])

  useEffect(() => {
    if (!run) return
    if (data.summaries[run.id]) {
      setSummary(data.summaries[run.id])
      return
    }
    let alive = true
    setSummary(undefined)
    api
      .fetchRunAnalysis(nav.projectId, run.id)
      .then((item) => {
        if (alive) setSummary(item)
      })
      .catch(() => {
        if (alive) setSummary(undefined)
      })
    return () => {
      alive = false
    }
  }, [data.summaries, nav.projectId, run])

  const pendingByRun = useMemo(() => {
    const counts = new Map<string, number>()
    const seen = new Set<string>()
    for (const item of data.findings) {
      if (!item.isClusterRoot || item.status !== 'pending') continue
      for (const occurrence of item.occurrences) {
        const key = `${item.id}:${occurrence.runId}`
        if (seen.has(key)) continue
        seen.add(key)
        counts.set(occurrence.runId, (counts.get(occurrence.runId) ?? 0) + 1)
      }
    }
    return counts
  }, [data.findings])

  const findingCounts = useMemo(() => {
    const counts = new Map<string, { total: number; pending: number }>()
    if (!run) return counts
    for (const item of data.findings) {
      if (!item.isClusterRoot) continue
      const occurrence = occurrenceForRun(item, run.id)
      if (!occurrence) continue
      const current = counts.get(occurrence.nodeid) ?? { total: 0, pending: 0 }
      current.total += 1
      if (item.status === 'pending') current.pending += 1
      counts.set(occurrence.nodeid, current)
    }
    return counts
  }, [data.findings, run])

  const activeCaseRef = useRef<HTMLButtonElement | null>(null)
  const lastNodeidRef = useRef('')

  useEffect(() => {
    activeCaseRef.current?.scrollIntoView({ block: 'nearest' })
  }, [onlyFailed, run?.id, runCase?.nodeid])

  useEffect(() => {
    const nodeid = runCase?.nodeid ?? ''
    if (nodeid === lastNodeidRef.current) return
    lastNodeidRef.current = nodeid
    if (onlyFailed && runCase && runCase.status !== 'failed' && runCase.status !== 'error') {
      setOnlyFailed(false)
    }
  }, [onlyFailed, runCase])

  if (!run) {
    return (
      <RunEmpty
        header={header}
        title="还没有运行批次"
        description="AI 上传运行结果与证据后，这里会显示批次、用例与证据。"
      />
    )
  }
  if (!runCase) {
    if (!run.casesLoaded && !casesByRun[run.id]) {
      return <RunEmpty header={header} title="用例加载中…" description="正在拉取该批次的用例列表。" />
    }
    return <RunEmpty header={header} title="本次运行没有用例" description="重新上传运行结果后再查看证据与 AI 发现。" />
  }
  const activeRunCase = detail ?? runCase
  const testCase = data.cases.find((item) => item.nodeid === runCase.nodeid)
  const runFindings = data.findings.filter((item) => item.isClusterRoot && occurrenceForRun(item, run.id))
  const caseFindings = runFindings.filter((item) => occurrenceForCase(item, run.id, runCase.nodeid))
  const pendingCount = caseFindings.filter((item) => item.status === 'pending').length

  const cases = runCases ?? []
  const visibleCases = onlyFailed ? cases.filter((item) => item.status === 'failed' || item.status === 'error') : cases

  const openTrial = () => {
    const casePending = data.findings.filter(
      (item) => item.isClusterRoot && item.status === 'pending' && occurrenceForCase(item, run.id, runCase.nodeid)
    )
    const target =
      casePending.find((item) => item.id === nav.findingId) ??
      casePending.sort(
        (left, right) =>
          severityRank[left.suggestedSeverity] - severityRank[right.suggestedSeverity] ||
          right.createdAt.localeCompare(left.createdAt)
      )[0]
    if (target) {
      const next = findingTarget(target, occurrenceForCase(target, run.id, runCase.nodeid))
      if (next.findingId !== nav.findingId) {
        navigate(next)
      }
    }
    setTrialOpen(true)
  }

  const selectRun = (runId: string) => {
    const nextRun = data.runs.find((item) => item.id === runId)
    if (!nextRun) return
    const nextPending = data.findings
      .filter((item) => item.isClusterRoot && item.status === 'pending' && occurrenceForRun(item, runId))
      .sort((left, right) => severityRank[left.suggestedSeverity] - severityRank[right.suggestedSeverity])[0]
    const nextCases = nextRun.casesLoaded ? nextRun.cases : (casesByRun[nextRun.id] ?? [])
    const fallbackCase = nextCases.find((item) => item.status === 'failed' || item.status === 'error') ?? nextCases[0]
    if (nextPending) {
      const occurrence = occurrenceForRun(nextPending, runId)
      navigate({
        ...findingTarget(nextPending, occurrence),
        runId,
      })
      return
    }
    navigate({
      runId,
      evidenceNodeid: fallbackCase?.nodeid ?? '',
      exchangeIndex: 0,
      findingId: '',
    })
  }

  const selectCase = (nodeid: string) => {
    const matched = data.findings
      .filter((item) => item.isClusterRoot && occurrenceForCase(item, run.id, nodeid))
      .sort(
        (left, right) =>
          (left.status === 'pending' ? 0 : 1) - (right.status === 'pending' ? 0 : 1) ||
          severityRank[left.suggestedSeverity] - severityRank[right.suggestedSeverity]
      )[0]
    const occurrence = matched ? occurrenceForCase(matched, run.id, nodeid) : undefined
    navigate({
      ...(matched ? findingTarget(matched, occurrence) : { exchangeIndex: 0, findingId: '' }),
      evidenceNodeid: nodeid,
    })
  }

  return (
    <div className="view">
      {header}

      <div className="workspace-wrap">
        <div className="workspace">
          <aside className="pane pane-left">
            <div className="run-switcher">
              <span className="run-select-label">RUN BATCH</span>
              <RunBatchPicker
                runs={data.runs}
                activeRunId={run.id}
                pendingByRun={pendingByRun}
                onSelect={selectRun}
                hasMore={hasMoreRuns}
                loadingMore={loadingMoreRuns}
                onLoadMore={onLoadMoreRuns}
              />
              <div className="run-meta-line">
                <span>
                  <Icon name="clock" size={12} />
                  {formatDateTime(run.startedAt)} · {formatDuration(run.durationMs)}
                </span>
                <span>
                  <Icon name="branch" size={12} />
                  {run.branch}
                  <code>{run.commit}</code>
                </span>
              </div>
              <div className="run-stats">
                {STAT_ITEMS.map((item) => (
                  <div key={item.key} className={`run-stat run-stat-${item.key}`}>
                    <b>{run.stats[item.key]}</b>
                    <span>{item.label}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="case-list-head">
              <div className="case-list-title">
                用例
                <span className="count-pill">{visibleCases.length}</span>
              </div>
              <label className="switch">
                <input type="checkbox" checked={onlyFailed} onChange={(event) => setOnlyFailed(event.target.checked)} />
                <span className="switch-track" />
                仅看失败
              </label>
            </div>

            <div className="case-list">
              {visibleCases.length ? (
                visibleCases.map((item) => {
                  const meta = data.cases.find((test) => test.nodeid === item.nodeid)
                  const active = item.nodeid === runCase.nodeid
                  const findingCount = findingCounts.get(item.nodeid)
                  return (
                    <button
                      key={item.nodeid}
                      type="button"
                      ref={active ? activeCaseRef : undefined}
                      className={`case-row ${active ? 'is-active' : ''}`}
                      onClick={() => selectCase(item.nodeid)}
                    >
                      <span className={`case-dot case-dot-${item.status}`} />
                      <div className="case-row-main">
                        <div className="case-row-name">{meta?.name ?? item.nodeid.split('::')[1]}</div>
                        <div className="case-row-meta">
                          <span>{item.nodeid.split('::')[0]}</span>
                          {findingCount && (
                            <span
                              className={`case-row-finding ${findingCount.pending > 0 ? 'is-pending' : ''}`}
                              title={`本用例 ${findingCount.total} 条 AI 发现，${findingCount.pending} 条待评审`}
                            >
                              <Icon name="spark" size={11} />
                              {findingCount.pending > 0
                                ? `${findingCount.pending} 待评审`
                                : `${findingCount.total} 条发现`}
                            </span>
                          )}
                          {item.error && (
                            <span className="case-row-error">
                              <Icon name="alert" size={11} />
                              失败
                            </span>
                          )}
                        </div>
                      </div>
                      <span className="case-row-time">{formatDuration(item.durationMs)}</span>
                    </button>
                  )
                })
              ) : (
                <div className="case-list-empty">当前批次没有失败用例。</div>
              )}
            </div>

            {run.environment && (
              <div className="pane-left-foot">
                <span className="mono-id">{run.environment}</span>
              </div>
            )}
          </aside>

          <EvidencePanel
            data={data}
            nav={nav}
            navigate={navigate}
            runId={run.id}
            runCase={activeRunCase}
            testCase={testCase}
            pendingCount={pendingCount}
            loading={!detail}
            onOpenTrial={openTrial}
            onToast={onToast}
          />

          {trialOpen && <div className="trial-scrim" onClick={() => setTrialOpen(false)} aria-hidden="true" />}

          <FindingsPanel
            run={run}
            nodeid={runCase.nodeid}
            data={data}
            nav={nav}
            navigate={navigate}
            summary={summary}
            onJudge={onJudge}
            onToast={onToast}
            open={trialOpen}
            onClose={() => setTrialOpen(false)}
          />
        </div>
      </div>
    </div>
  )
}
