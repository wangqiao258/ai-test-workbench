import type { RunStatus } from '../../types'

export const STATUS_OPTIONS: Array<{ value: 'all' | RunStatus; label: string }> = [
  { value: 'all', label: '全部状态' },
  { value: 'passed', label: '通过' },
  { value: 'failed', label: '失败' },
  { value: 'error', label: '错误' },
  { value: 'skipped', label: '跳过' },
]

export const SORT_OPTIONS = [
  { value: 'created', label: '按录入时间' },
  { value: 'seen', label: '按最近上报' },
  { value: 'recent', label: '按最近运行' },
]

/** 用例列表每页条数，与后端 `/cases` 的 page_size 保持一致。 */
export const CASES_PAGE_SIZE = 20

export const FRAMEWORK_LABELS: Record<string, string> = {
  pytest: 'pytest',
  tavern: 'Tavern',
  postman: 'Postman',
  playwright: 'Playwright',
  cypress: 'Cypress',
  'miniprogram-automator': '小程序自动化',
}
