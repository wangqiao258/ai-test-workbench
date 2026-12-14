import { useEffect, useMemo, useRef, useState } from 'react'
import type { AppData, Navigate, NavState, RunStatus, TestCase, ToastTone } from '../types'
import { api } from '../services/api'
import { ConfirmDialog, Pagination } from './ui'
import { SpecEditorDialog } from './SpecEditorDialog'
import { CaseDrawer } from './cases/CaseDrawer'
import { CasesFilters } from './cases/CasesFilters'
import { CasesTable } from './cases/CasesTable'
import { CASES_PAGE_SIZE, FRAMEWORK_LABELS } from './cases/constants'

interface Props {
  data: AppData
  nav: NavState
  navigate: Navigate
  onToast: (text: string, tone?: ToastTone) => void
  onRefresh: () => Promise<void>
}

export function CasesView({ data, nav, navigate, onToast, onRefresh }: Props) {
  const [keyword, setKeyword] = useState('')
  const [query, setQuery] = useState('')
  const [requirementFilter, setRequirementFilter] = useState('all')
  const [operationFilter, setOperationFilter] = useState('all')
  const [frameworkFilter, setFrameworkFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState<'all' | RunStatus>('all')
  const [includeArchived, setIncludeArchived] = useState(false)
  const [sort, setSort] = useState('created')
  const [asc, setAsc] = useState(false)
  const [cases, setCases] = useState<TestCase[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(CASES_PAGE_SIZE)
  const [loading, setLoading] = useState(false)
  const [reload, setReload] = useState(0)
  const [selectedCase, setSelectedCase] = useState<TestCase | undefined>()
  const [specEditor, setSpecEditor] = useState<{ open: boolean; path: string }>({ open: false, path: '' })
  const [archiveTarget, setArchiveTarget] = useState<TestCase | null>(null)
  const tableRef = useRef<HTMLDivElement>(null)

  /** 筛选条件变化后回到第一页，避免停留在新结果不存在的页码。 */
  const withPageReset =
    <T,>(setter: (value: T) => void) =>
    (value: T) => {
      setter(value)
      setPage(1)
    }

  const project = data.projects.find((item) => item.id === nav.projectId)
  const canEdit = project?.role === 'admin' || project?.role === 'tester'
  const allOperations = useMemo(() => data.openapi.flatMap((item) => item.operations), [data.openapi])
  const frameworkOptions = useMemo(() => Object.entries(FRAMEWORK_LABELS).map(([value, label]) => ({ value, label })), [])
  const filterQuery = {
    q: query.trim() || undefined,
    status: statusFilter === 'all' ? undefined : statusFilter,
    requirement: requirementFilter === 'all' ? undefined : requirementFilter,
    operation: operationFilter === 'all' ? undefined : operationFilter,
    framework: frameworkFilter === 'all' ? undefined : frameworkFilter,
    includeArchived,
    sort,
    order: asc ? 'asc' : 'desc',
  }

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(keyword), 300)
    return () => window.clearTimeout(timer)
  }, [keyword])

  useEffect(() => {
    let alive = true
    setLoading(true)
    api
      .fetchCasesPage(nav.projectId, { ...filterQuery, page, page_size: pageSize })
      .then((result) => {
        if (!alive) return
        // 归档或数据变化后当前页可能超出范围，退回最后一页重新加载
        const lastPage = Math.max(1, Math.ceil(result.total / pageSize))
        if (page > lastPage) {
          setPage(lastPage)
          return
        }
        setCases(result.items)
        setTotal(result.total)
      })
      .catch(() => {
        if (alive) {
          setCases([])
          setTotal(0)
          onToast('用例加载失败，请稍后重试', 'danger')
        }
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [
    nav.projectId,
    page,
    pageSize,
    query,
    statusFilter,
    requirementFilter,
    operationFilter,
    frameworkFilter,
    includeArchived,
    sort,
    asc,
    reload,
    onToast,
  ])

  const goToPage = (next: number) => {
    if (loading || next === page) return
    tableRef.current?.scrollTo({ top: 0 })
    setPage(next)
  }

  /** 调整每页条数后回到第一页，总页数会随每页条数变化。 */
  const changePageSize = (size: number) => {
    if (loading || size === pageSize) return
    tableRef.current?.scrollTo({ top: 0 })
    setPageSize(size)
    setPage(1)
  }

  useEffect(() => {
    if (!nav.caseNodeid) {
      setSelectedCase(undefined)
      return
    }
    const local = cases.find((item) => item.nodeid === nav.caseNodeid)
    if (local) {
      setSelectedCase(local)
      return
    }
    api
      .fetchCasesPage(nav.projectId, { nodeid: nav.caseNodeid, includeArchived: true, page: 1 })
      .then((result) => setSelectedCase(result.items[0]))
      .catch(() => setSelectedCase(undefined))
  }, [cases, nav.caseNodeid, nav.projectId])

  const setArchived = async (nodeid: string, archived: boolean) => {
    try {
      await api.setCaseArchived(nav.projectId, nodeid, archived)
      onToast(archived ? '用例已归档，可随时恢复' : '用例已恢复', 'success')
      setReload((value) => value + 1)
      await onRefresh()
    } catch (err) {
      onToast(err instanceof Error ? err.message : '操作失败', 'danger')
    }
  }

  const handleArchive = async () => {
    if (!archiveTarget) return
    setArchiveTarget(null)
    await setArchived(archiveTarget.nodeid, true)
  }

  const handleSpecSaved = async (message: string) => {
    setSpecEditor({ open: false, path: '' })
    onToast(message, 'success')
    setReload((value) => value + 1)
    await onRefresh()
  }

  return (
    <div className="view">
      <header className="view-head">
        <div>
          <h1 className="view-title">用例覆盖</h1>
          <p className="view-desc">Git 与规格文件中的用例，自动关联需求、接口与运行。</p>
        </div>
      </header>

      <div className="view-body cases-body">
        <div className="table-card">
          <CasesFilters
            state={{
              keyword,
              onKeywordChange: withPageReset(setKeyword),
              requirementFilter,
              onRequirementFilterChange: withPageReset(setRequirementFilter),
              operationFilter,
              onOperationFilterChange: withPageReset(setOperationFilter),
              frameworkFilter,
              onFrameworkFilterChange: withPageReset(setFrameworkFilter),
              statusFilter,
              onStatusFilterChange: withPageReset(setStatusFilter),
              sort,
              onSortChange: withPageReset(setSort),
              asc,
              onToggleOrder: () => withPageReset(setAsc)((value) => !value),
              includeArchived,
              onIncludeArchivedChange: withPageReset(setIncludeArchived),
              requirements: data.requirements,
              operations: allOperations,
              frameworkOptions,
              resultCount: total,
            }}
          />

          <CasesTable
            cases={cases}
            requirements={data.requirements}
            operations={allOperations}
            navigate={navigate}
            scrollRef={tableRef}
            onResetFilters={() => {
              setKeyword('')
              setRequirementFilter('all')
              setOperationFilter('all')
              setStatusFilter('all')
              setPage(1)
            }}
          />
          <Pagination
            page={page}
            pageSize={pageSize}
            total={total}
            loading={loading}
            onPageChange={goToPage}
            onPageSizeChange={changePageSize}
          />
        </div>
      </div>

      {selectedCase && (
        <CaseDrawer
          testCase={selectedCase}
          data={data}
          navigate={navigate}
          canEdit={canEdit}
          onEditSpec={(path) => setSpecEditor({ open: true, path })}
          onArchive={(testCase) => setArchiveTarget(testCase)}
          onRestore={(nodeid) => setArchived(nodeid, false)}
        />
      )}

      <SpecEditorDialog
        open={specEditor.open}
        projectId={nav.projectId}
        path={specEditor.path}
        onCancel={() => setSpecEditor({ open: false, path: '' })}
        onSaved={handleSpecSaved}
      />

      <ConfirmDialog
        open={Boolean(archiveTarget)}
        title="归档用例"
        description={`归档「${archiveTarget?.name ?? ''}」后，默认不再执行；可随时恢复。`}
        confirmText="归档"
        onCancel={() => setArchiveTarget(null)}
        onConfirm={handleArchive}
      />
    </div>
  )
}
