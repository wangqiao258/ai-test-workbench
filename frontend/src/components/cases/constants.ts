import type { RunStatus } from '../../types'

export const STATUS_OPTIONS: Array<{ value: 'all' | RunStatus; label: string }> = [
  { value: 'all', label: '全部状态' },
  { value: 'passed', label: '通过' },
  { value: 'failed', label: '失败' },
  { value: 'error', label: '错误' },
  { value: 'skipped', label: '跳过' },
]

export const SORT_OPTIONS = [
  { value: 'created:desc', label: '录入时间 新→旧' },
  { value: 'created:asc', label: '录入时间 旧→新' },
  { value: 'seen:desc', label: '最近上报 新→旧' },
  { value: 'seen:asc', label: '最近上报 旧→新' },
  { value: 'recent:desc', label: '最近运行 新→旧' },
  { value: 'recent:asc', label: '最近运行 旧→新' },
]

export const FRAMEWORK_LABELS: Record<string, string> = {
  pytest: 'pytest',
  tavern: 'Tavern',
  postman: 'Postman',
  playwright: 'Playwright',
  cypress: 'Cypress',
  'miniprogram-automator': '小程序自动化',
}
