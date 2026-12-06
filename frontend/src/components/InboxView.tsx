import { useMemo, useState } from 'react'
import type {
  AppData,
  Finding,
  Navigate,
  Severity,
} from '../types'
import {
  findingTarget,
  formatDateTime,
  latestOccurrence,
  severityLabel,
  severityRank,
} from '../utils/format'
import {
  EmptyState,
  FindingTypeBadge,
  Icon,
  LoadMore,
  SeverityBadge,
} from './ui'

interface Props {
  data: AppData
  navigate: Navigate
  hasMore: boolean
  loadingMore: boolean
  onLoadMore: () => void
}

const SEVERITIES: Severity[] = ['blocker', 'critical', 'major', 'minor']

export function InboxView({
  data,
  navigate,
  hasMore,
  loadingMore,
  onLoadMore,
}: Props) {
  const [severity, setSeverity] = useState<'all' | Severity>('all')
  const [runFilter, setRunFilter] = useState('all')
  const [keyword, setKeyword] = useState('')
  const [sort, setSort] = useState<'severity' | 'created'>('severity')

  const pending = useMemo(
    () => data.findings.filter((item) => item.isClusterRoot && item.status === 'pending'),
    [data.findings],
  )

  const { byRun, runsWithPending } = useMemo(() => {
    const counts = new Map<string, number>()
    for (const item of pending) {
      for (const runId of new Set(item.occurrences.map((o) => o.runId))) {
        counts.set(runId, (counts.get(runId) ?? 0) + 1)
      }
    }
    return {
      byRun: counts,
      runsWithPending: data.runs.filter((run) => counts.has(run.id)),
    }
  }, [data.runs, pending])

  const filtered = useMemo(() => {
    const lower = keyword.trim().toLowerCase()
    return pending
      .filter((item) => {
        if (severity !== 'all' && item.suggestedSeverity !== severity) return false
        if (runFilter !== 'all' && !item.occurrences.some((o) => o.runId === runFilter)) {
          return false
        }
        if (!lower) return true
        return `${item.id} ${item.title} ${item.summary} ${item.nodeid}`
          .toLowerCase()
          .includes(lower)
      })
      .sort((left, right) => {
        const bySeverity =
          severityRank[left.suggestedSeverity] - severityRank[right.suggestedSeverity]
        const byTime = right.createdAt.localeCompare(left.createdAt)
        return sort === 'severity' ? bySeverity || byTime : byTime || bySeverity
      })
  }, [keyword, pending, runFilter, severity, sort])

  const openFinding = (finding: Finding) =>
    navigate({ module: 'runs', ...findingTarget(finding) })

  return (
    <div className="view">
      <header className="view-head">
        <div>
          <h1 className="view-title">待评审</h1>
          <p className="view-desc">
            跨批次汇总 AI 发现，评审后自动跳到下一条。
          </p>
        </div>
      </header>

      <div className="view-body">
        <div className="table-card">
          <div className="table-toolbar">
            <label className="search-field">
              <Icon name="search" size={14} />
              <input
                value={keyword}
                onChange={(event) => setKeyword(event.target.value)}
                placeholder="搜索标题、根因、用例 nodeid"
                aria-label="搜索待评审发现"
              />
            </label>
            <select className="select" value={severity} onChange={(event) => setSeverity(event.target.value as 'all' | Severity)} aria-label="按严重度筛选">
              <option value="all">全部严重度</option>
              {SEVERITIES.map((item) => <option key={item} value={item}>{severityLabel[item]}</option>)}
            </select>
            <select className="select" value={sort} onChange={(event) => setSort(event.target.value as 'severity' | 'created')} aria-label="排序方式">
              <option value="severity">按严重度</option>
              <option value="created">按发现时间</option>
            </select>
            <select
              className="select"
              value={runFilter}
              onChange={(event) => setRunFilter(event.target.value)}
              aria-label="按批次筛选"
            >
              <option value="all">全部批次</option>
              {runsWithPending.map((run) => (
                <option key={run.id} value={run.id}>
                  {run.id} · {byRun.get(run.id)} 条
                </option>
              ))}
            </select>
            <div className="toolbar-spacer" />
            <span className="result-count">{filtered.length} 条</span>
          </div>

          <div className="table-scroll">
            {filtered.length ? (
              <table className="data-table">
                <thead>
                  <tr>
                    <th style={{ width: '9%' }}>严重度</th>
                    <th style={{ width: '36%' }}>AI 发现</th>
                    <th style={{ width: '23%' }}>用例</th>
                    <th style={{ width: '30%' }}>批次 / 时间</th>
                    <th style={{ width: '2%' }} />
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((finding) => {
                    const latest = latestOccurrence(finding) ?? finding
                    const runId = latest.runId
                    const nodeid = latest.nodeid
                    const createdAt = latest.createdAt
                    return (
                      <tr
                        key={finding.id}
                        className="is-clickable"
                        onClick={() => openFinding(finding)}
                      >
                        <td>
                          <SeverityBadge
                            severity={finding.suggestedSeverity}
                          />
                        </td>
                        <td>
                          <div className="case-name">{finding.title}</div>
                          {finding.summary && <div className="cell-sub">{finding.summary}</div>}
                          <div className="case-row-meta">
                            <FindingTypeBadge type={finding.type} />
                            {finding.occurrenceCount > 1 && (
                              <span className="warn-chip">
                                {finding.occurrenceCount} 次复现
                              </span>
                            )}
                            <code className="case-nodeid">{finding.id}</code>
                          </div>
                        </td>
                        <td>
                          <code className="case-nodeid">{nodeid}</code>
                        </td>
                        <td>
                          <code>{runId}</code>
                          <span className="cell-sub">发现 {formatDateTime(createdAt)}</span>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="icon-btn table-action"
                            aria-label="查看证据并评审"
                            onClick={(event) => {
                              event.stopPropagation()
                              openFinding(finding)
                            }}
                          >
                            <Icon name="arrowRight" size={14} />
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            ) : (
              <EmptyState
                icon={pending.length ? 'filter' : 'check'}
                title={pending.length ? '没有匹配的发现' : '待评审已清空'}
                description={
                  pending.length
                    ? '调整严重度、类型、批次或关键字后再试。'
                    : 'AI 机上传新的分析结果后，待评审发现会出现在这里。'
                }
              />
            )}
            <LoadMore show={hasMore} loading={loadingMore} onClick={onLoadMore} />
          </div>
        </div>
      </div>
    </div>
  )
}
