import { useEffect, useMemo, useState } from 'react'
import type { AppData, Navigate, NavState, RunStatus, TestCase, ToastTone } from '../types'
import { api } from '../services/api'
import { ConfirmDialog, LoadMore } from './ui'
import { SpecEditorDialog } from './SpecEditorDialog'
import { CaseDrawer } from './cases/CaseDrawer'
import { CasesFilters } from './cases/CasesFilters'
import { CasesTable } from './cases/CasesTable'
import { FRAMEWORK_LABELS } from './cases/constants'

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
  const [loading, setLoading] = useState(false)
  const [reload, setReload] = useState(0)
  const [selectedCase, setSelectedCase] = useState<TestCase | undefined>()
  const [specEditor, setSpecEditor] = useState<{ open: boolean; path: string }>({ open: false, path: '' })
  const [archiveTarget, setArchiveTarget] = useState<TestCase | null>(null)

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
      .fetchCasesPage(nav.projectId, { ...filterQuery, page: 1 })
      .then((result) => {
        if (!alive) return
        setCases(result.items)
        setTotal(result.total)
        setPage(1)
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

  const loadMore = () => {
    if (loading || cases.length >= total) return
    setLoading(true)
    api
      .fetchCasesPage(nav.projectId, { ...filterQuery, page: page + 1 })
      .then((result) => {
        setCases((prev) => [...prev, ...result.items])
        setPage(page + 1)
        setTotal(result.total)
      })
      .catch(() => onToast('加载更多用例失败', 'danger'))
      .finally(() => setLoading(false))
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
              onKeywordChange: setKeyword,
              requirementFilter,
              onRequirementFilterChange: setRequirementFilter,
              operationFilter,
              onOperationFilterChange: setOperationFilter,
              frameworkFilter,
              onFrameworkFilterChange: setFrameworkFilter,
              statusFilter,
              onStatusFilterChange: setStatusFilter,
              sort,
              onSortChange: setSort,
              asc,
              onToggleOrder: () => setAsc((value) => !value),
              includeArchived,
              onIncludeArchivedChange: setIncludeArchived,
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
            onResetFilters={() => {
              setKeyword('')
              setRequirementFilter('all')
              setOperationFilter('all')
              setStatusFilter('all')
            }}
          />
          <LoadMore show={cases.length < total} loading={loading} onClick={loadMore} />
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
