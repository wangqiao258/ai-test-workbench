import { useMemo, useState } from 'react'

export type SortDir = 'asc' | 'desc'

export interface SortField<T> {
  value: string
  label: string
  get: (row: T) => string | number | null | undefined
}

/** 空值永远沉底，方向只影响有值的项。 */
export function cmpAny(
  left: string | number | null | undefined,
  right: string | number | null | undefined,
): number {
  if (left == null) return right == null ? 0 : 1
  if (right == null) return -1
  if (typeof left === 'number' && typeof right === 'number') return left - right
  return String(left).localeCompare(String(right))
}

/**
 * 排序状态 + 比较器 + 可直接渲染的控件。
 * 平铺列表用 `sorted`，分组列表用 `compare` 自己排每组。
 */
export function useSort<T>(rows: T[], fields: Array<SortField<T>>, initial?: string, initialDir: SortDir = 'desc') {
  const [value, setValue] = useState(initial ?? fields[0]?.value ?? '')
  const [asc, setAsc] = useState(initialDir === 'asc')
  const field = fields.find((item) => item.value === value) ?? fields[0]
  const compare = (left: T, right: T) =>
    (asc ? 1 : -1) * (field ? cmpAny(field.get(left), field.get(right)) : 0)
  const sorted = useMemo(() => (field ? [...rows].sort(compare) : rows), [rows, value, asc, fields])
  const control = (
    <>
      <select
        className="select select-sm"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        aria-label="排序字段"
      >
        {fields.map((item) => (
          <option key={item.value} value={item.value}>
            {item.label}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="btn btn-ghost btn-xs"
        onClick={() => setAsc(!asc)}
        aria-label={asc ? '当前正序，点击切换为倒序' : '当前倒序，点击切换为正序'}
        title={asc ? '正序（点击改为倒序）' : '倒序（点击改为正序）'}
      >
        {asc ? '↑ 正序' : '↓ 倒序'}
      </button>
    </>
  )
  return { sorted, control, compare }
}
