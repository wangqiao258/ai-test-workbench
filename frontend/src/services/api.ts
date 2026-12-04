import { changePassword, fetchSession, hasToken, login, logout } from './api/client'
import {
  createProject,
  createProjectToken,
  deleteProject,
  deleteProjectSecret,
  fetchAgentRules,
  fetchTokenAiPrompt,
  fetchTokenMeta,
  listProjectSecrets,
  listProjectTokens,
  purgeProjectToken,
  purgeRevokedProjectTokens,
  resetAgentRules,
  revokeProjectToken,
  saveAgentRules,
  updateProject,
  upsertProjectSecret,
} from './api/projects'
import {
  deleteOpenApiDoc,
  deleteRequirement,
  deleteSpec,
  fetchRequirement,
  fetchSpecContent,
  importOpenApiDoc,
  saveSpecContent,
  updateOpenApiDoc,
  updateOperation,
  updateRequirement,
  upsertRequirement,
} from './api/assets'
import {
  createDefectTicket,
  createFindingTicket,
  fetchRunCaseDetail,
  judgeFinding,
  setCaseArchived,
  updateDefectStatus,
} from './api/runs'
import {
  bootstrap,
  fetchCasesPage,
  fetchDefectsPage,
  fetchFindingsPage,
  fetchRunCases,
  fetchRunsPage,
  refreshProject,
} from './api/workspace'
import { fetchPrompts, savePrompts } from './api/prompts'

/**
 * 数据出入口门面：只对接真实后端。
 * 具体实现按域拆分在 ./api 目录，组件层统一通过 api.xxx 调用。
 */

export type { Session } from './api/client'
export type {
  CreateProjectInput,
  UpdateProjectInput,
  AgentRules,
  AgentRulesInput,
  PlatformRule,
  RuleDiff,
  TokenMeta,
} from './api/projects'
export type { RequirementInput, OpenApiImportInput, OperationInput, SpecContent } from './api/assets'
export type { ProjectBundle } from './api/workspace'
export { PAGE_SIZE } from './api/workspace'
export type { ListKind } from './api/workspace'
export type { PromptState, PromptVersion } from './api/prompts'

export const api = {
  bootstrap,
  refreshProject,
  fetchRunCaseDetail,
  fetchRunCases,
  fetchRunsPage,
  fetchFindingsPage,
  fetchDefectsPage,
  fetchCasesPage,
  fetchPrompts,
  savePrompts,
  login,
  fetchSession,
  hasToken,
  logout,
  changePassword,
  createProject,
  updateProject,
  deleteProject,
  fetchAgentRules,
  saveAgentRules,
  resetAgentRules,
  fetchTokenAiPrompt,
  listProjectTokens,
  fetchTokenMeta,
  createProjectToken,
  revokeProjectToken,
  purgeProjectToken,
  purgeRevokedProjectTokens,
  listProjectSecrets,
  upsertProjectSecret,
  deleteProjectSecret,
  upsertRequirement,
  updateRequirement,
  deleteRequirement,
  fetchRequirement,
  importOpenApiDoc,
  updateOpenApiDoc,
  deleteOpenApiDoc,
  updateOperation,
  fetchSpecContent,
  saveSpecContent,
  deleteSpec,
  setCaseArchived,
  judgeFinding,
  updateDefectStatus,
  createFindingTicket,
  createDefectTicket,
}
