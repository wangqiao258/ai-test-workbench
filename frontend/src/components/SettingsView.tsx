import { useEffect, useState } from 'react'
import type { Project, ProjectEntry } from '../types'
import type { UpdateProjectInput } from '../services/api'
import { ProjectEntriesEditor, emptyEntry, validateEntries } from './ProjectEntriesEditor'
import { ProjectTokensSection } from './ProjectTokensSection'
import { ProjectSecretsSection } from './ProjectSecretsSection'
import { ProjectAgentRulesSection } from './ProjectAgentRulesSection'
import { PromptEditorSection } from './PromptEditorSection'

export type SettingsSection = 'prompts' | 'basic' | 'rules' | 'tokens' | 'secrets' | 'danger' | 'account'

const PROJECT_TABS: { id: SettingsSection; label: string }[] = [
  { id: 'basic', label: '基本资料' },
  { id: 'rules', label: '项目规则' },
  { id: 'tokens', label: '接入令牌' },
  { id: 'secrets', label: '测试凭据' },
  { id: 'danger', label: '危险操作' },
]

const SCOPE: Record<SettingsSection, string> = {
  prompts: '平台配置 · 影响所有项目',
  basic: '项目配置 · 仅当前项目',
  rules: '项目配置 · 项目事实与偏好',
  tokens: '项目配置 · 仅当前项目',
  secrets: '项目配置 · 仅当前项目',
  danger: '项目配置 · 不可恢复',
  account: '个人配置 · 仅本人',
}

interface Props {
  section: SettingsSection
  onSection: (section: SettingsSection) => void
  onClose: () => void
  project: Project | null
  canEdit: boolean
  onUpdateProject: (projectId: string, input: UpdateProjectInput) => Promise<void>
  onDeleteProject: (projectId: string) => Promise<void>
  onChangePassword: (currentPassword: string, newPassword: string) => Promise<void>
}

export function SettingsView({
  section,
  onSection,
  onClose,
  project,
  canEdit,
  onUpdateProject,
  onDeleteProject,
  onChangePassword,
}: Props) {
  const [name, setName] = useState('')
  const [entries, setEntries] = useState<ProjectEntry[]>([emptyEntry()])
  const [testRepoUrl, setTestRepoUrl] = useState('')
  const [testRepoRef, setTestRepoRef] = useState('')
  const [casePolicy, setCasePolicy] = useState<'advisory' | 'strict'>('advisory')
  const [projectError, setProjectError] = useState('')
  const [projectBusy, setProjectBusy] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [passwordError, setPasswordError] = useState('')
  const [passwordBusy, setPasswordBusy] = useState(false)

  useEffect(() => {
    if (!project) return
    setName(project.name)
    setEntries(project.entries.length ? project.entries.map((entry) => ({ ...entry })) : [emptyEntry()])
    setTestRepoUrl(project.testRepoUrl ?? '')
    setTestRepoRef(project.testRepoRef ?? '')
    setCasePolicy(project.casePolicy ?? 'advisory')
    setProjectError('')
    setConfirmDelete(false)
  }, [project])

  const saveProject = async () => {
    if (!project || projectBusy) return
    if (!name.trim()) return setProjectError('项目名称不能为空')
    const checked = validateEntries(entries)
    if (checked.error) return setProjectError(checked.error)
    setProjectBusy(true)
    setProjectError('')
    try {
      await onUpdateProject(project.id, {
        name: name.trim(),
        entries: checked.entries,
        testRepoUrl: testRepoUrl.trim(),
        testRepoRef: testRepoRef.trim(),
        casePolicy,
      })
    } catch (err) {
      setProjectError(err instanceof Error ? err.message : '保存项目失败')
    } finally {
      setProjectBusy(false)
    }
  }

  const removeProject = async () => {
    if (!project || projectBusy) return
    if (!confirmDelete) return setConfirmDelete(true)
    setProjectBusy(true)
    setProjectError('')
    try {
      await onDeleteProject(project.id)
    } catch (err) {
      setProjectError(err instanceof Error ? err.message : '删除项目失败')
      setConfirmDelete(false)
    } finally {
      setProjectBusy(false)
    }
  }

  const savePassword = async () => {
    if (passwordBusy) return
    if (newPassword.length < 8) return setPasswordError('新密码至少 8 位')
    if (newPassword !== confirmPassword) return setPasswordError('两次输入的新密码不一致')
    if (newPassword === currentPassword) return setPasswordError('新密码不能与当前密码相同')
    setPasswordBusy(true)
    setPasswordError('')
    try {
      await onChangePassword(currentPassword, newPassword)
    } catch (err) {
      setPasswordError(err instanceof Error ? err.message : '修改密码失败')
      setPasswordBusy(false)
    }
  }

  const basicPanel = (
    <div className="form-grid">
      <label className="form-field form-field-wide">
        <span>项目名称 *</span>
        <input value={name} onChange={(event) => setName(event.target.value)} />
      </label>
      <ProjectEntriesEditor entries={entries} onChange={setEntries} />
      <label className="form-field form-field-wide">
        <span>测试仓库地址</span>
        <input
          value={testRepoUrl}
          placeholder="git@github.com:acme/qa.git"
          spellCheck={false}
          onChange={(event) => setTestRepoUrl(event.target.value)}
        />
      </label>
      <label className="form-field">
        <span>测试仓库分支</span>
        <input
          value={testRepoRef}
          placeholder="main"
          spellCheck={false}
          onChange={(event) => setTestRepoRef(event.target.value)}
        />
      </label>
      <label className="form-field">
        <span>用例策略</span>
        <select
          className="select"
          value={casePolicy}
          onChange={(event) => setCasePolicy(event.target.value as 'advisory' | 'strict')}
        >
          <option value="advisory">宽松：重复用例自动合并</option>
          <option value="strict">严格：只接受已登记用例</option>
        </select>
      </label>
      <p className="dialog-note form-field-wide">
        AI 生成用例后先 commit 并 push 到该仓库，再上报用例索引；平台只存索引与证据，不克隆仓库。
      </p>
      {projectError && <p className="dialog-error form-field-wide">{projectError}</p>}
      <div className="token-create form-field-wide">
        <button
          type="button"
          className="btn btn-primary btn-xs"
          onClick={() => void saveProject()}
          disabled={projectBusy}
        >
          {projectBusy ? '保存中…' : '保存修改'}
        </button>
      </div>
    </div>
  )

  const accountPanel = (
    <div className="form-grid">
      <label className="form-field form-field-wide">
        <span>当前密码</span>
        <input
          type="password"
          value={currentPassword}
          autoComplete="current-password"
          placeholder="请输入当前密码"
          onChange={(event) => setCurrentPassword(event.target.value)}
        />
      </label>
      <label className="form-field">
        <span>新密码</span>
        <input
          type="password"
          value={newPassword}
          autoComplete="new-password"
          placeholder="至少 8 位"
          onChange={(event) => setNewPassword(event.target.value)}
        />
      </label>
      <label className="form-field">
        <span>确认新密码</span>
        <input
          type="password"
          value={confirmPassword}
          autoComplete="new-password"
          placeholder="再次输入新密码"
          onChange={(event) => setConfirmPassword(event.target.value)}
        />
      </label>
      <p className="dialog-note form-field-wide">修改成功后会退出登录，需要使用新密码重新登录。</p>
      {passwordError && <p className="dialog-error form-field-wide">{passwordError}</p>}
      <div className="token-create form-field-wide">
        <button
          type="button"
          className="btn btn-primary btn-xs"
          onClick={() => void savePassword()}
          disabled={passwordBusy}
        >
          {passwordBusy ? '修改中…' : '修改密码'}
        </button>
      </div>
    </div>
  )

  const dangerPanel = (
    <>
      <p className="dialog-note">删除项目会一并移除其需求、接口、用例、运行、证据与缺陷，且不可恢复。</p>
      {confirmDelete && (
        <p className="dialog-note dialog-note-danger">
          再次点击「确认删除」将永久删除项目 {project?.name}，该操作不可撤销。
        </p>
      )}
      {projectError && <p className="dialog-error">{projectError}</p>}
      <div className="token-create">
        <button
          type="button"
          className="btn btn-danger btn-xs"
          onClick={() => void removeProject()}
          disabled={projectBusy}
        >
          {confirmDelete ? '确认删除' : '删除项目'}
        </button>
      </div>
    </>
  )

  const panel = () => {
    if (section === 'prompts') return <PromptEditorSection />
    if (section === 'account') return accountPanel
    if (!project) return <p className="token-hint">请先选择一个项目。</p>
    if (section === 'basic') return basicPanel
    if (section === 'rules') return <ProjectAgentRulesSection projectId={project.id} canEdit={canEdit} />
    if (section === 'tokens') return <ProjectTokensSection projectId={project.id} />
    if (section === 'secrets') return <ProjectSecretsSection projectId={project.id} canEdit={canEdit} />
    return dangerPanel
  }

  const primary = section === 'prompts' ? 'prompts' : section === 'account' ? 'account' : 'project'

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h2 className="view-title">设置</h2>
          <p className="view-desc">{SCOPE[section]}</p>
        </div>
        <div className="view-head-actions">
          <button type="button" className="btn btn-ghost btn-xs" onClick={onClose}>
            返回工作台
          </button>
        </div>
      </div>
      <div className="view-body" style={{ overflow: 'auto' }}>
        <div className="settings-tabs" role="tablist" aria-label="设置分区">
          <button
            type="button"
            role="tab"
            aria-selected={primary === 'prompts'}
            className={`settings-tab ${primary === 'prompts' ? 'is-active' : ''}`}
            onClick={() => onSection('prompts')}
          >
            平台接入契约
          </button>
          {project && (
            <button
              type="button"
              role="tab"
              aria-selected={primary === 'project'}
              className={`settings-tab ${primary === 'project' ? 'is-active' : ''}`}
              onClick={() => onSection('basic')}
            >
              项目设置
            </button>
          )}
          <button
            type="button"
            role="tab"
            aria-selected={primary === 'account'}
            className={`settings-tab ${primary === 'account' ? 'is-active' : ''}`}
            onClick={() => onSection('account')}
          >
            账号与密码
          </button>
        </div>
        {project && primary === 'project' && (
          <div className="settings-tabs" role="tablist" aria-label="项目设置分区">
            {PROJECT_TABS.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={section === item.id}
                className={`settings-tab ${section === item.id ? 'is-active' : ''}`}
                onClick={() => onSection(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
        )}
        <div style={{ marginTop: 14 }}>{panel()}</div>
      </div>
    </div>
  )
}
