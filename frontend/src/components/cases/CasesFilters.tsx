import type { Operation, Requirement, RunStatus } from '../../types'
import { Icon } from '../ui'
import { SORT_OPTIONS, STATUS_OPTIONS } from './constants'

export interface CasesFiltersState {
  keyword: string
  requirementFilter: string
  operationFilter: string
  frameworkFilter: string
  statusFilter: 'all' | RunStatus
  sort: string
  includeArchived: boolean
  requirements: Requirement[]
  operations: Operation[]
  frameworkOptions: Array<{ value: string; label: string }>
  resultCount: number
  onKeywordChange: (value: string) => void
  onRequirementFilterChange: (value: string) => void
  onOperationFilterChange: (value: string) => void
  onFrameworkFilterChange: (value: string) => void
  onStatusFilterChange: (value: 'all' | RunStatus) => void
  onSortChange: (value: string) => void
  asc: boolean
  onToggleOrder: () => void
  onIncludeArchivedChange: (value: boolean) => void
}

interface SelectFieldProps {
  label: string
  value: string
  onChange: (value: string) => void
  options: Array<{ value: string; label: string }>
}
function SelectField({ label, value, onChange, options }: SelectFieldProps) {
  return (
    <select className="select select-sm" value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
      {options.map((item) => (
        <option key={item.value} value={item.value}>{item.label}</option>
      ))}
    </select>
  )
}

export function CasesFilters({ state }: { state: CasesFiltersState }) {
  const { requirements, operations, frameworkOptions } = state
  return (
    <div className="table-toolbar">
      <label className="search-field">
        <Icon name="search" size={14} />
        <input
          value={state.keyword}
          onChange={(event) => state.onKeywordChange(event.target.value)}
          placeholder="搜索用例名、nodeid、标签"
          aria-label="搜索用例"
        />
      </label>
      <SelectField
        label="按需求筛选"
        value={state.requirementFilter}
        onChange={state.onRequirementFilterChange}
        options={[
          { value: 'all', label: '全部需求' },
          ...requirements.map((item) => ({ value: item.id, label: `${item.id} · ${item.title}` })),
        ]}
      />
      <SelectField
        label="按接口筛选"
        value={state.operationFilter}
        onChange={state.onOperationFilterChange}
        options={[
          { value: 'all', label: '全部接口' },
          ...operations.map((item) => ({ value: item.id, label: `${item.method} ${item.path}` })),
        ]}
      />
      <SelectField
        label="按框架筛选"
        value={state.frameworkFilter}
        onChange={state.onFrameworkFilterChange}
        options={[{ value: 'all', label: '全部框架' }, ...frameworkOptions]}
      />
      <SelectField
        label="按状态筛选"
        value={state.statusFilter}
        onChange={(value) => state.onStatusFilterChange(value as 'all' | RunStatus)}
        options={STATUS_OPTIONS}
      />
      <SelectField label="排序方式" value={state.sort} onChange={state.onSortChange} options={SORT_OPTIONS} />
      <button type="button" className="btn btn-ghost btn-xs" onClick={state.onToggleOrder} title={state.asc ? '正序（点击改为倒序）' : '倒序（点击改为正序）'}>
        {state.asc ? '↑ 正序' : '↓ 倒序'}
      </button>
      <label className="check-field">
        <input type="checkbox" checked={state.includeArchived} onChange={(event) => state.onIncludeArchivedChange(event.target.checked)} />
        显示已归档
      </label>
      <div className="toolbar-spacer" />
      <span className="result-count">{state.resultCount} 条用例</span>
    </div>
  )
}
