import type {
  AppData,
  Defect,
  Finding,
  OpenApiDoc,
  Project,
  Requirement,
  Run,
  RunCase,
  TestCase,
} from '../../types'
import { fetchJson } from './client'
import type {
  BackendCase,
  BackendDefect,
  BackendDoc,
  BackendFinding,
  BackendProject,
  BackendRequirement,
  BackendRun,
  BackendRunCase,
  Page,
} from './contracts'
import { mapDoc, mapRequirement } from './assets'
import { mapProject } from './projects'
import {
  mapCase,
  mapDefect,
  mapFindingCluster,
  mapRunCaseMeta,
  mapRunMeta,
} from './runs'

/**
 * 工作区初始化：首屏只拉当前项目的第一页数据，切换项目或翻页时再按需加载。
 */

/** 各列表的每页条数，前端翻页时与首屏保持一致。 */
export const PAGE_SIZE = { runs: 50, findings: 100, defects: 100 } as const
export type ListKind = keyof typeof PAGE_SIZE
export type PageResult<T> = { items: T[]; total: number }

export interface ProjectBundle {
  project: Project
  requirements: Requirement[]
  openapi: OpenApiDoc[]
  cases: TestCase[]
  runs: Run[]
  findings: Finding[]
  defects: Defect[]
}

async function loadProject(project: BackendProject): Promise<ProjectBundle> {
  const projectId = project.id
  const [requirements, docs, casesPage, runsPage, findingsPage, defectsPage] =
    await Promise.all([
      fetchJson<BackendRequirement[]>(`/projects/${projectId}/requirements`),
      fetchJson<BackendDoc[]>(`/projects/${projectId}/openapi`),
      fetchJson<Page<BackendCase>>(`/projects/${projectId}/cases?includeArchived=true&page=1&page_size=100`),
      fetchJson<Page<BackendRun>>(`/projects/${projectId}/runs?page=1&page_size=${PAGE_SIZE.runs}`),
      fetchJson<Page<BackendFinding>>(`/projects/${projectId}/findings?page=1&page_size=${PAGE_SIZE.findings}`),
      fetchJson<Page<BackendDefect>>(`/projects/${projectId}/defects?page=1&page_size=${PAGE_SIZE.defects}`),
    ])

  const runIdByUuid = new Map(
    runsPage.items.map((item) => [item.id, item.externalId]),
  )
  const preloaded = new Map<string, RunCase[]>()
  await Promise.all(
    runsPage.items.slice(0, 20).map(async (run) => {
      try {
        const items = await fetchJson<BackendRunCase[]>(
          `/projects/${projectId}/runs/${run.id}/cases`,
        )
        preloaded.set(run.id, items.map(mapRunCaseMeta))
      } catch {
        // 单个批次用例读取失败时按需重试，不阻塞首屏
      }
    }),
  )

  return {
    project: mapProject(project),
    requirements: requirements.map((item) => mapRequirement(projectId, item)),
    openapi: docs.map((item) => mapDoc(projectId, item)),
    cases: casesPage.items.map((item) => mapCase(projectId, item, runIdByUuid)),
    runs: runsPage.items.map((item) => ({
      ...mapRunMeta(projectId, item),
      cases: preloaded.get(item.id) ?? [],
      casesLoaded: preloaded.has(item.id),
    })),
    findings: findingsPage.items.flatMap((item) => mapFindingCluster(projectId, item)),
    defects: defectsPage.items.map((item) => mapDefect(projectId, item)),
  }
}

async function bootstrapHttp(): Promise<AppData> {
  const projects = await fetchJson<BackendProject[]>('/projects')
  const bundle = projects[0] ? await loadProject(projects[0]) : null
  return {
    projects: projects.map(mapProject),
    requirements: bundle?.requirements ?? [],
    openapi: bundle?.openapi ?? [],
    cases: bundle?.cases ?? [],
    runs: bundle?.runs ?? [],
    findings: bundle?.findings ?? [],
    defects: bundle?.defects ?? [],
  }
}

export async function bootstrap(): Promise<AppData> {
  return bootstrapHttp()
}

/** 切页时只刷新当前项目，避免重新拉取全部项目。 */
export async function refreshProject(projectId: string): Promise<ProjectBundle> {
  const projects = await fetchJson<BackendProject[]>('/projects')
  const project = projects.find((item) => item.id === projectId)
  if (!project) {
    throw new Error('项目不存在或无权访问')
  }
  return loadProject(project)
}

async function fetchPage<T, R>(path: string, map: (item: T) => R): Promise<PageResult<R>> {
  const result = await fetchJson<Page<T>>(path)
  return { items: result.items.map(map), total: result.total }
}

export const fetchRunsPage = (projectId: string, page: number) =>
  fetchPage<BackendRun, Run>(
    `/projects/${projectId}/runs?page=${page}&page_size=${PAGE_SIZE.runs}`,
    (item) => mapRunMeta(projectId, item),
  )

export const fetchFindingsPage = async (
  projectId: string,
  page: number,
): Promise<PageResult<Finding>> => {
  const result = await fetchJson<Page<BackendFinding>>(
    `/projects/${projectId}/findings?page=${page}&page_size=${PAGE_SIZE.findings}`,
  )
  return {
    items: result.items.flatMap((item) => mapFindingCluster(projectId, item)),
    total: result.total,
  }
}

export const fetchDefectsPage = (projectId: string, page: number) =>
  fetchPage<BackendDefect, Defect>(
    `/projects/${projectId}/defects?page=${page}&page_size=${PAGE_SIZE.defects}`,
    (item) => mapDefect(projectId, item),
  )

export async function fetchCasesPage(
  projectId: string,
  query: Record<string, string | number | boolean | undefined> = {},
): Promise<PageResult<TestCase>> {
  const params = new URLSearchParams(Object.entries({ page: 1, page_size: 50, ...query }).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)]))
  const result = await fetchJson<Page<BackendCase>>(`/projects/${projectId}/cases?${params}`)
  return { items: result.items.map((item) => mapCase(projectId, item, new Map())), total: result.total }
}

/** 按需加载单个批次的用例元数据，用于首屏未预取的批次。 */
export async function fetchRunCases(projectId: string, runId: string): Promise<RunCase[]> {
  const items = await fetchJson<BackendRunCase[]>(`/projects/${projectId}/runs/${runId}/cases`)
  return items.map(mapRunCaseMeta)
}
