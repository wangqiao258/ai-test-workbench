import type {
  AiSummary,
  Defect,
  DefectStatus,
  Exchange,
  Finding,
  FindingOccurrence,
  FindingStatus,
  FindingType,
  HttpMethod,
  Run,
  RunCase,
  RunStatus,
  Severity,
  TestCase,
  Verdict,
} from '../../types'
import { fetchJson } from './client'
import type {
  BackendAnalysis,
  BackendCase,
  BackendDefect,
  BackendExchange,
  BackendFinding,
  BackendFindingOccurrence,
  BackendRun,
  BackendRunCase,
  BackendRunCaseDetail,
} from './contracts'

/**
 * 运行、用例、证据交换、finding、defect 与分析。
 */

export interface AiTicket {
  url: string
  expiresAt: string
  ttlSeconds: number
  prompt: string
  promptVersion: string
}

export function mapExchange(exchange: BackendExchange): Exchange {
  const status = exchange.status ?? exchange.response.status ?? 0
  return {
    index: exchange.index,
    method: exchange.method as HttpMethod,
    url: exchange.url,
    status,
    elapsedMs: exchange.elapsedMs,
    request: {
      headers: exchange.request.headers ?? [],
      body: exchange.request.body ?? '',
    },
    response: {
      status: exchange.response.status ?? status,
      headers: exchange.response.headers ?? [],
      body: exchange.response.body ?? '',
    },
    error: exchange.error ?? undefined,
  }
}

function mapRunCase(
  nodeid: string,
  detail: BackendRunCaseDetail,
  exchanges: Exchange[],
): RunCase {
  return {
    nodeid,
    status: detail.status as RunStatus,
    durationMs: detail.durationMs,
    error: detail.error ?? undefined,
    logs: detail.logs,
    exchanges,
    exchangeCount: exchanges.length,
  }
}

export function mapRunCaseMeta(item: BackendRunCase): RunCase {
  return {
    nodeid: item.nodeid,
    status: item.status as RunStatus,
    durationMs: item.durationMs,
    error: item.error ?? undefined,
    logs: [],
    exchanges: [],
    exchangeCount: item.exchangeCount,
  }
}

export function mapRunMeta(projectId: string, item: BackendRun): Run {
  return {
    projectId,
    id: item.externalId,
    startedAt: item.startedAt,
    durationMs: item.durationMs,
    environment: item.environment,
    branch: item.branch,
    commit: item.commit,
    stats: item.stats,
    cases: [],
    casesLoaded: false,
  }
}

export function mapCase(
  projectId: string,
  item: BackendCase,
  runIdByUuid: Map<string, string>,
): TestCase {
  return {
    projectId,
    nodeid: item.nodeid,
    name: item.name ?? item.nodeid.split('::').pop() ?? item.nodeid,
    file: item.file ?? item.nodeid.split('::')[0],
    specPath: item.specPath ?? undefined,
    framework: item.framework ?? '',
    tags: item.tags ?? [],
    requirementIds: item.requirementIds ?? [],
    operationIds: item.operationIds ?? [],
    lastRunId: item.lastRunId ? runIdByUuid.get(item.lastRunId) ?? '' : '',
    lastStatus: (item.lastStatus ?? 'skipped') as RunStatus,
    lastDurationMs: item.lastDurationMs ?? 0,
    archivedAt: item.archivedAt ?? undefined,
  }
}

function mapOccurrence(
  projectId: string,
  item: BackendFindingOccurrence,
  root: BackendFinding,
): Finding {
  return {
    projectId,
    id: item.id,
    runId: item.runExternalId || item.runId,
    nodeid: item.nodeid,
    type: item.type as FindingType,
    title: item.title,
    summary: item.summary,
    expected: item.expected ?? undefined,
    actual: item.actual ?? undefined,
    rootCause: item.rootCause,
    impact: item.impact,
    suggestedSeverity: item.suggestedSeverity as Severity,
    exchangeIndex: item.exchangeIndex ?? undefined,
    evidence: item.evidence ?? [],
    requirementId: item.requirementId ?? undefined,
    status: item.status as FindingStatus,
    defectId: item.defectId ?? undefined,
    relatedFindingId: item.relatedFindingId ?? undefined,
    createdAt: item.createdAt,
    clusterId: root.id,
    isClusterRoot: false,
    occurrenceCount: 1,
    firstSeenAt: item.createdAt,
    lastSeenAt: item.createdAt,
    occurrences: [],
  }
}

export function mapFinding(
  projectId: string,
  item: BackendFinding,
): Finding {
  const occurrences: FindingOccurrence[] = (item.occurrences ?? []).map((occurrence) => ({
    id: occurrence.id,
    runId: occurrence.runExternalId || occurrence.runId,
    runExternalId: occurrence.runExternalId,
    nodeid: occurrence.nodeid,
    type: occurrence.type as FindingType,
    title: occurrence.title,
    summary: occurrence.summary,
    expected: occurrence.expected ?? undefined,
    actual: occurrence.actual ?? undefined,
    rootCause: occurrence.rootCause,
    impact: occurrence.impact,
    suggestedSeverity: occurrence.suggestedSeverity as Severity,
    exchangeIndex: occurrence.exchangeIndex ?? undefined,
    evidence: occurrence.evidence ?? [],
    requirementId: occurrence.requirementId ?? undefined,
    status: occurrence.status as FindingStatus,
    defectId: occurrence.defectId ?? undefined,
    relatedFindingId: occurrence.relatedFindingId ?? undefined,
    createdAt: occurrence.createdAt,
  }))
  return {
    projectId,
    id: item.id,
    runId: item.runExternalId || item.runId,
    nodeid: item.nodeid,
    type: item.type as FindingType,
    title: item.title,
    summary: item.summary,
    expected: item.expected ?? undefined,
    actual: item.actual ?? undefined,
    rootCause: item.rootCause,
    impact: item.impact,
    suggestedSeverity: item.suggestedSeverity as Severity,
    exchangeIndex: item.exchangeIndex ?? undefined,
    evidence: item.evidence ?? [],
    requirementId: item.requirementId ?? undefined,
    operationId: item.operationId ?? undefined,
    status: item.status as FindingStatus,
    note: item.note ?? undefined,
    judgedAt: item.judgedAt ?? undefined,
    defectId: item.defectId ?? undefined,
    createdAt: item.createdAt,
    clusterId: item.clusterId,
    isClusterRoot: item.isClusterRoot,
    occurrenceCount: item.occurrenceCount,
    firstSeenAt: item.firstSeenAt,
    lastSeenAt: item.lastSeenAt,
    relatedFindingId: item.relatedFindingId ?? undefined,
    occurrences,
  }
}

export function mapFindingCluster(projectId: string, item: BackendFinding): Finding[] {
  const root = mapFinding(projectId, item)
  const occurrences = (item.occurrences ?? [])
    .filter((occurrence) => occurrence.id !== item.id)
    .map((occurrence) => mapOccurrence(projectId, occurrence, item))
  return [root, ...occurrences]
}

export function mapDefect(projectId: string, item: BackendDefect): Defect {
  return {
    projectId,
    id: item.id,
    title: item.title,
    severity: item.severity as Severity,
    status: item.status as DefectStatus,
    findingId: item.findingId ?? undefined,
    runId: item.runExternalId ?? '',
    nodeid: item.nodeid,
    requirementId: item.requirementId ?? undefined,
    operationId: item.operationId ?? undefined,
    exchangeIndex: item.exchangeIndex ?? undefined,
    evidenceSummary: item.evidenceSummary,
    source: 'AI 评审',
    decision: {
      verdict: item.decision.verdict as Verdict,
      note: item.decision.note,
      at: item.decision.at,
    },
    createdAt: item.createdAt,
    updatedAt: item.updatedAt,
  }
}

export async function fetchRunCaseDetail(
  projectId: string,
  runId: string,
  nodeid: string,
): Promise<RunCase> {
  const detail = await fetchJson<BackendRunCaseDetail>(
    `/projects/${projectId}/runs/${runId}/cases/${nodeid}`,
  )
  const exchanges = await Promise.all(
    detail.exchanges.map(async (summary) => {
      const exchange = await fetchJson<BackendExchange>(
        `/projects/${projectId}/runs/${runId}/cases/${nodeid}/exchanges/${summary.index}`,
      )
      return mapExchange(exchange)
    }),
  )
  return mapRunCase(nodeid, detail, exchanges)
}

export async function fetchRunAnalysis(
  projectId: string,
  runId: string,
): Promise<AiSummary> {
  const analysis = await fetchJson<BackendAnalysis>(
    `/projects/${projectId}/runs/${runId}/analysis`,
  )
  return {
    runId,
    text: analysis.summary,
    generatedAt: analysis.generatedAt,
    analyzer: analysis.analyzer,
    model: analysis.model,
  }
}

export async function setCaseArchived(
  projectId: string,
  nodeid: string,
  archived: boolean,
): Promise<{ nodeid: string; archived: boolean }> {
  return fetchJson(`/projects/${projectId}/cases`, {
    method: 'PATCH',
    body: JSON.stringify({ nodeid, archived }),
  })
}

export async function judgeFinding(
  projectId: string,
  id: string,
  verdict: Verdict,
  note: string,
): Promise<{ finding: Finding; defect?: Defect }> {
  const result = await fetchJson<{
    finding: BackendFinding
    defect?: BackendDefect | null
  }>(`/projects/${projectId}/findings/${id}/judge`, {
    method: 'POST',
    body: JSON.stringify({ verdict, note }),
  })
  return {
    finding: mapFinding(projectId, result.finding),
    defect: result.defect ? mapDefect(projectId, result.defect) : undefined,
  }
}

export async function createFindingTicket(
  projectId: string,
  findingId: string,
): Promise<AiTicket> {
  const origin = encodeURIComponent(window.location.origin)
  return fetchJson<AiTicket>(
    `/projects/${projectId}/findings/${findingId}/ai-ticket?origin=${origin}`,
    { method: 'POST' },
  )
}

export async function createDefectTicket(
  projectId: string,
  defectId: string,
): Promise<AiTicket> {
  const origin = encodeURIComponent(window.location.origin)
  return fetchJson<AiTicket>(
    `/projects/${projectId}/defects/${defectId}/ai-ticket?origin=${origin}`,
    { method: 'POST' },
  )
}

export async function updateDefectStatus(
  projectId: string,
  id: string,
  status: DefectStatus,
): Promise<Defect> {
  const result = await fetchJson<BackendDefect>(
    `/projects/${projectId}/defects/${id}`,
    {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    },
  )
  return mapDefect(projectId, result)
}
