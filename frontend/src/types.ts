export type ModuleKey = 'assets' | 'cases' | 'inbox' | 'runs' | 'defects'
export type AssetTab = 'requirements' | 'openapi'
export type RunStatus = 'passed' | 'failed' | 'skipped' | 'error'
export type Severity = 'blocker' | 'critical' | 'major' | 'minor'
export type DefectStatus = 'open' | 'closed'
export type FindingType = 'regression' | 'spec-mismatch' | 'contract' | 'duplicate' | 'flaky'
export type Verdict = 'confirm' | 'reject' | 'false-positive'
export type FindingStatus = 'pending' | 'confirmed' | 'rejected' | 'false-positive' | 'linked'
export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE' | 'HEAD' | 'OPTIONS' | 'TRACE'
export type ToastTone = 'success' | 'info' | 'danger'

export interface ProjectEntry {
  name: string
  url: string
  note: string
}

export interface Project {
  id: string
  name: string
  entries: ProjectEntry[]
  testRepoUrl: string
  testRepoRef: string
  casePolicy: 'advisory' | 'strict'
  updatedAt: string
  /** 当前用户在该项目中的角色，仅真实后端返回 */
  role?: string
}

export type ProjectTokenStatus = 'active' | 'revoked' | 'expired'

export interface ProjectToken {
  id: string
  name: string
  prefix: string
  /** 明文令牌，历史令牌或密钥变更后为空 */
  token?: string | null
  scopes: string[]
  status: ProjectTokenStatus
  lastUsedAt?: string
  expiresAt?: string
  createdAt: string
}

export interface ProjectSecret {
  key: string
  description: string
  /** 明文凭据值，仅设置页返回 */
  value?: string | null
  expiresAt?: string
  lastUsedAt?: string
  updatedAt: string
  expired: boolean
}

export interface RequirementSection {
  key: string
  title: string
  level: number
  path: string[]
  start: number
  end: number
  chars: number
  leaf: boolean
  caseCount: number
  lastStatus?: string | null
  covered: boolean
}

export interface RequirementRef {
  id: string
  sectionKey?: string
  sectionTitle?: string
  sectionPath?: string[]
}

export interface ScenarioMethod {
  method: string
  required: boolean
  minCases: number
  maxCases: number
  status: string
  totalCases: number
  verifiedCases: number
  caseNodeids: string[]
}

export interface ScenarioMatrix {
  key: string
  title: string
  given: string
  when: string
  then: string
  businessRule: string
  sectionKey: string
  sectionTitle: string
  status: string
  methods: ScenarioMethod[]
}

export interface Requirement {
  projectId: string
  id: string
  kind: 'business' | 'risk'
  title: string
  updatedAt: string
  contentMd: string
  operationIds: string[]
  sections?: RequirementSection[]
  scenarios?: ScenarioMatrix[]
}

export interface SchemaField {
  name: string
  type: string
  required: boolean
  description: string
}

export interface OperationParam {
  name: string
  in: 'path' | 'query' | 'header'
  type: string
  required: boolean
  description: string
}

export interface OperationResponse {
  status: number
  description: string
  fields: SchemaField[]
}

export interface Operation {
  id: string
  docId: string
  method: HttpMethod
  path: string
  summary: string
  tag: string
  description: string
  params: OperationParam[]
  requestBody?: SchemaField[]
  responses: OperationResponse[]
  requirementIds: string[]
}

export interface OpenApiDoc {
  projectId: string
  id: string
  title: string
  version: string
  baseUrl: string
  updatedAt: string
  description: string
  operations: Operation[]
}

export interface TestCase {
  projectId: string
  nodeid: string
  name: string
  file: string
  specPath?: string
  framework: string
  scope: string
  tags: string[]
  requirementIds: string[]
  requirementRefs: RequirementRef[]
  operationIds: string[]
  lastRunId: string
  lastStatus: RunStatus
  lastDurationMs: number
  archivedAt?: string
}

export interface HarHeader {
  name: string
  value: string
}

export interface Exchange {
  index: number
  method: HttpMethod
  url: string
  status: number
  elapsedMs: number
  request: {
    headers: HarHeader[]
    body: string
  }
  response: {
    status: number
    headers: HarHeader[]
    body: string
  }
  error?: string
}

export interface RunCase {
  nodeid: string
  name?: string
  status: RunStatus
  durationMs: number
  error?: string
  logs: string[]
  exchanges: Exchange[]
  exchangeCount: number
}

export interface RunStats {
  total: number
  passed: number
  failed: number
  skipped: number
  error: number
}

export interface Run {
  projectId: string
  id: string
  startedAt: string
  durationMs: number
  environment: string
  branch: string
  commit: string
  stats: RunStats
  cases: RunCase[]
  /** 用例列表是否已加载；首屏只预取最近批次 */
  casesLoaded?: boolean
}

export interface FindingReportData {
  version?: string
  steps?: string[]
  environment?: Record<string, string>
  repro?: string
  signature?: string
}

export interface FindingOccurrence {
  id: string
  runId: string
  runExternalId: string
  nodeid: string
  type: FindingType
  title: string
  summary: string
  expected?: string
  actual?: string
  rootCause: string
  impact: string
  suggestedSeverity: Severity
  exchangeIndex?: number
  evidence: number[]
  requirementId?: string
  requirementSectionKey?: string
  scenarioKey?: string
  method?: string
  expectedSource?: string
  report?: FindingReportData
  status: FindingStatus
  defectId?: string
  relatedFindingId?: string
  createdAt: string
}

export interface Finding {
  projectId: string
  id: string
  runId: string
  nodeid: string
  type: FindingType
  title: string
  summary: string
  expected?: string
  actual?: string
  rootCause: string
  impact: string
  suggestedSeverity: Severity
  exchangeIndex?: number
  /** 按步骤排列的证据链，元素为 exchange index */
  evidence?: number[]
  requirementId?: string
  requirementSectionKey?: string
  scenarioKey?: string
  method?: string
  expectedSource?: string
  report?: FindingReportData
  operationId?: string
  status: FindingStatus
  note?: string
  judgedAt?: string
  defectId?: string
  createdAt: string
  clusterId: string
  isClusterRoot: boolean
  occurrenceCount: number
  firstSeenAt: string
  lastSeenAt: string
  relatedFindingId?: string
  occurrences: FindingOccurrence[]
}

export interface Defect {
  projectId: string
  id: string
  title: string
  severity: Severity
  status: DefectStatus
  findingId?: string
  runId: string
  nodeid: string
  requirementId?: string
  operationId?: string
  exchangeIndex?: number
  evidenceSummary: string
  source: 'AI 评审'
  decision: {
    verdict: Verdict
    note: string
    at: string
  }
  createdAt: string
  updatedAt: string
}

export interface AppData {
  projects: Project[]
  requirements: Requirement[]
  openapi: OpenApiDoc[]
  runs: Run[]
  findings: Finding[]
  defects: Defect[]
}

export interface NavState {
  projectId: string
  module: ModuleKey
  assetTab: AssetTab
  requirementId: string
  requirementSectionKey: string
  docId: string
  operationId: string
  caseNodeid: string
  runId: string
  evidenceNodeid: string
  exchangeIndex: number
  findingId: string
  defectId: string
}

export type Navigate = (patch: Partial<NavState>) => void
