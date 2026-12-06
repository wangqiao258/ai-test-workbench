import { useEffect } from 'react'
import type { Navigate, Operation, Requirement, TestCase } from '../../types'
import { formatDateTime } from '../../utils/format'
import { Icon, LoadMore, MethodTag, RunStatusBadge } from '../ui'
import { useSort, type SortField } from '../SortControl'

const scrollToHeading = (index: number) => {
  document.getElementById(`md-h-${index}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

interface RequirementSectionProps {
  requirements: Requirement[]
  requirement: Requirement
  rendered: string
  canEdit: boolean
  linkedOperations: Operation[]
  linkedCases: TestCase[]
  caseTotal: number
  caseHasMore: boolean
  caseLoading: boolean
  onLoadMoreCases: () => void
  focusSectionKey: string
  navigate: Navigate
  onEdit: () => void
  onDelete: () => void
}

const REQUIREMENT_SORTS: Array<SortField<Requirement>> = [
  { value: 'updated', label: '按更新时间', get: (row) => row.updatedAt },
  { value: 'id', label: '按需求编号', get: (row) => row.id },
  { value: 'title', label: '按标题', get: (row) => row.title },
]

export function RequirementSection({
  requirements,
  requirement,
  rendered,
  canEdit,
  linkedOperations,
  linkedCases,
  caseTotal,
  caseHasMore,
  caseLoading,
  onLoadMoreCases,
  focusSectionKey,
  navigate,
  onEdit,
  onDelete,
}: RequirementSectionProps) {
  const sections = requirement.sections ?? []
  const scenarios = requirement.scenarios ?? []
  const { sorted: sortedRequirements, control: sortControl } = useSort(requirements, REQUIREMENT_SORTS)

  useEffect(() => {
    if (!focusSectionKey || !sections.length) return
    const index = sections.findIndex((item) => item.key === focusSectionKey)
    if (index >= 0) scrollToHeading(index)
    navigate({ requirementSectionKey: '' })
  }, [focusSectionKey, navigate, requirement.id, sections])

  return (
    <div className="assets-body">
      <div className="asset-list">
        <div className="asset-list-head">
          <span>需求文档</span>
          <span className="count-pill">{requirements.length}</span>
        </div>
        {sortControl}
        <div className="asset-list-scroll">
          {sortedRequirements.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`asset-item ${item.id === requirement.id ? 'is-active' : ''}`}
              onClick={() => navigate({ assetTab: 'requirements', requirementId: item.id, requirementSectionKey: '' })}
            >
              <div className="asset-item-top">
                <span className="mono-id">{item.id}</span>
                {item.kind === 'risk' && <span className="count-pill">风险</span>}
                <span className="asset-time">{formatDateTime(item.updatedAt)}</span>
              </div>
              <div className="asset-item-title">{item.title}</div>
            </button>
          ))}
        </div>
      </div>

      <div className="doc-pane">
        <div className="doc-toolbar">
          <div className="doc-breadcrumb">
            <span className="mono-id">{requirement.id}</span>
            <span className="dot-sep" />
            <span>更新于 {formatDateTime(requirement.updatedAt)}</span>
          </div>
          <div className="doc-toolbar-actions">
            {canEdit && (
              <>
                <button type="button" className="btn btn-ghost btn-xs" onClick={onEdit}>
                  <Icon name="file" size={13} />
                  编辑
                </button>
                <button type="button" className="btn btn-ghost btn-xs" onClick={onDelete}>
                  <Icon name="x" size={13} />
                  删除
                </button>
              </>
            )}
          </div>
        </div>
        <div className="doc-scroll">
          <div className="doc-body">
            {scenarios.length > 0 && (
              <section className="panel" style={{ marginBottom: 12 }}>
                <div className="panel-head">
                  <h3>场景 × 验证手段</h3>
                  <span className="count-pill">{scenarios.length}</span>
                </div>
                {scenarios.map((scenario) => (
                  <div className="detail-part" key={scenario.key}>
                    <div className="detail-part-head">
                      <span className="detail-part-title">{scenario.title}</span>
                      <span className="count-pill">{scenario.status}</span>
                    </div>
                    <div className="evidence-meta">
                      {scenario.methods.map((method) => (
                        <details className="cell-fold" key={method.method}>
                          <summary>
                            <span className="count-pill">
                              {method.method} {method.verifiedCases}/{method.minCases}
                            </span>
                          </summary>
                          {method.caseNodeids.length === 0 && method.inferredCases.length === 0 && (
                            <p className="muted-line">没有匹配到用例</p>
                          )}
                          {method.caseNodeids.length > 0 && (
                            <div className="cell-fold-list">
                              {method.caseNodeids.map((nodeid) => (
                                <code className="evidence-nodeid" key={nodeid}>
                                  {nodeid}
                                </code>
                              ))}
                            </div>
                          )}
                          {method.inferredCases.length > 0 && (
                            <div className="cell-fold-list is-inferred">
                              <span className="muted-line">推断，未声明</span>
                              {method.inferredCases.map((nodeid) => (
                                <code className="evidence-nodeid" key={nodeid}>
                                  {nodeid}
                                </code>
                              ))}
                            </div>
                          )}
                        </details>
                      ))}
                    </div>
                  </div>
                ))}
              </section>
            )}
            <article className="md" dangerouslySetInnerHTML={{ __html: rendered }} />
          </div>
        </div>
      </div>

      <aside className="doc-rail">
        {sections.length > 0 && (
          <section className="rail-section">
            <div className="rail-title">
              章节大纲<span className="count-pill">{sections.length}</span>
            </div>
            {sections.map((section, index) => (
              <button
                key={section.key}
                type="button"
                className="rail-link"
                style={{ paddingLeft: 8 + (section.level - 1) * 10 }}
                onClick={() => scrollToHeading(index)}
              >
                <span>{section.title}</span>
                <span className="count-pill">
                  {section.covered ? section.caseCount || '已覆盖' : '未覆盖'}
                </span>
              </button>
            ))}
          </section>
        )}
        <section className="rail-section">
          <div className="rail-title">
            关联接口
            <span className="count-pill">{linkedOperations.length}</span>
          </div>
          {linkedOperations.length ? (
            linkedOperations.map((item) => (
              <button
                key={item.id}
                type="button"
                className="rail-link"
                onClick={() =>
                  navigate({
                    module: 'assets',
                    assetTab: 'openapi',
                    docId: item.docId,
                    operationId: item.id,
                  })
                }
              >
                <MethodTag method={item.method} />
                <code>{item.path}</code>
                <Icon name="arrowRight" size={13} />
              </button>
            ))
          ) : (
            <p className="rail-empty">暂无关联接口</p>
          )}
        </section>

        <section className="rail-section">
          <div className="rail-title">
            关联用例
            <span className="count-pill">{caseTotal}</span>
          </div>
          {linkedCases.length ? (
            linkedCases.map((item) => (
              <button
                key={item.nodeid}
                type="button"
                className="rail-case"
                onClick={() => navigate({ module: 'cases', caseNodeid: item.nodeid })}
              >
                <RunStatusBadge status={item.lastStatus} />
                <span className="rail-case-name">{item.name}</span>
              </button>
            ))
          ) : (
            <p className="rail-empty">{caseLoading ? '正在加载用例…' : '暂无关联用例'}</p>
          )}
          <LoadMore show={caseHasMore} loading={caseLoading} onClick={onLoadMoreCases} />
        </section>
      </aside>
    </div>
  )
}
