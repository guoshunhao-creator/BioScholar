import { useState, useEffect, useMemo } from 'react'
import type { SourceInfo, AppConfig, UserInfo, DepartmentInfo } from '../types'
import * as api from '../api'

type TabKey = 'search' | 'model' | 'report' | 'profile' | 'admin' | 'system'

// 每个 Provider 对应的预设模型列表
const MODEL_OPTIONS: Record<string, string[]> = {
  openai: ['gpt-4o', 'gpt-4o-mini', 'gpt-4-turbo', 'gpt-3.5-turbo', 'o1', 'o1-mini', 'o3-mini'],
  anthropic: ['claude-sonnet-4-5-20250929', 'claude-opus-4-6', 'claude-haiku-4-5-20251001'],
  local: [],
}

interface Props {
  open: boolean
  onClose: () => void
  sources: SourceInfo[]
  enabledSources: Set<string>
  onToggle: (id: string) => void
  config: AppConfig | null
  onConfigSave: (data: Partial<AppConfig>) => Promise<void>
  maxResults: number
  onMaxResultsChange: (n: number) => void
  dateFrom: string
  dateTo: string
  onDateFromChange: (v: string) => void
  onDateToChange: (v: string) => void
  authEnabled?: boolean
  user?: UserInfo | null
}

export default function SettingsPanel({
  open, onClose,
  sources, enabledSources, onToggle,
  config, onConfigSave,
  maxResults, onMaxResultsChange,
  dateFrom, dateTo, onDateFromChange, onDateToChange,
  authEnabled, user,
}: Props) {
  const [tab, setTab] = useState<TabKey>('search')
  const [saving, setSaving] = useState(false)

  // LLM 编辑态
  const [llmProvider, setLlmProvider] = useState('')
  const [llmModel, setLlmModel] = useState('')
  const [llmTemp, setLlmTemp] = useState('0.3')
  const [llmBaseUrl, setLlmBaseUrl] = useState('')
  const [llmDirty, setLlmDirty] = useState(false)
  const [customModel, setCustomModel] = useState(false)

  // 输出语言 + 报告 prompt
  const [language, setLanguage] = useState('')
  const [analysisPrompt, setAnalysisPrompt] = useState('')
  const [langDirty, setLangDirty] = useState(false)

  // 修改密码
  const [oldPwd, setOldPwd] = useState('')
  const [newPwd, setNewPwd] = useState('')
  const [confirmPwd, setConfirmPwd] = useState('')
  const [pwdMsg, setPwdMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)
  const [pwdSaving, setPwdSaving] = useState(false)

  // 管理员：部门管理
  const [departments, setDepartments] = useState<DepartmentInfo[]>([])
  const [newDeptName, setNewDeptName] = useState('')
  const [deptMsg, setDeptMsg] = useState('')
  const [users, setUsers] = useState<UserInfo[]>([])

  // 管理员：重置密码
  const [resetUserId, setResetUserId] = useState<string | null>(null)
  const [resetPwd, setResetPwd] = useState('')
  const [resetMsg, setResetMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)
  const [resetSaving, setResetSaving] = useState(false)

  // 管理员：数据管理
  const [cacheCount, setCacheCount] = useState<number | null>(null)
  const [cacheClearing, setCacheClearing] = useState(false)

  // 系统设置：存储路径
  const [storageDir, setStorageDir] = useState('')
  const [storageDirOriginal, setStorageDirOriginal] = useState('')
  const [resolvedPath, setResolvedPath] = useState('')
  const [storageSaving, setStorageSaving] = useState(false)
  const [storageMsg, setStorageMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  // 构建 tab 列表
  const tabs = useMemo(() => {
    const list: { key: TabKey; label: string }[] = [
      { key: 'search', label: '搜索策略' },
      { key: 'report', label: '报告生成' },
    ]
    if (authEnabled && user) {
      list.push({ key: 'profile', label: '个人信息' })
      if (user.role === 'admin') {
        list.push({ key: 'admin', label: '用户管理' })
        list.push({ key: 'system', label: '系统设置' })
      }
    }
    return list
  }, [authEnabled, user])

  // config 加载后初始化
  useEffect(() => {
    if (!config) return
    setLlmProvider(config.llm.provider)
    setLlmModel(config.llm.model)
    setLlmTemp(String(config.llm.temperature ?? ''))
    setLlmBaseUrl(config.llm.base_url)
    setLanguage(config.output.language)
    setAnalysisPrompt(config.output.analysis_prompt || '')
    const presets = MODEL_OPTIONS[config.llm.provider] ?? []
    setCustomModel(presets.length === 0 || !presets.includes(config.llm.model))
  }, [config])

  // 管理员 tab 打开时加载数据
  useEffect(() => {
    if (tab === 'admin' && authEnabled && user?.role === 'admin') {
      api.listDepartments().then(setDepartments).catch(() => {})
      api.listUsers().then(setUsers).catch(() => {})
      api.getCacheStats().then(s => setCacheCount(s.total)).catch(() => {})
    }
    if (tab === 'system' && user?.role === 'admin') {
      api.getStorageSettings().then(s => {
        setStorageDir(s.data_dir)
        setStorageDirOriginal(s.data_dir)
        setResolvedPath(s.resolved_path)
      }).catch(() => {})
    }
  }, [tab, authEnabled, user])

  const modelOptions = useMemo(() => {
    const presets = MODEL_OPTIONS[llmProvider] ?? []
    if (llmModel && !presets.includes(llmModel) && !customModel) {
      return [llmModel, ...presets]
    }
    return presets
  }, [llmProvider, llmModel, customModel])

  const handleProviderChange = (provider: string) => {
    setLlmProvider(provider)
    setLlmDirty(true)
    const presets = MODEL_OPTIONS[provider] ?? []
    if (presets.length > 0) {
      setLlmModel(presets[0])
      setCustomModel(false)
    } else {
      setCustomModel(true)
      if (provider !== llmProvider) setLlmModel('')
    }
  }

  const handleModelSelect = (value: string) => {
    if (value === '__custom__') {
      setCustomModel(true)
      setLlmModel('')
    } else {
      setCustomModel(false)
      setLlmModel(value)
    }
    setLlmDirty(true)
  }

  const handleSave = async () => {
    const updates: Partial<AppConfig> = {}
    if (llmDirty) {
      updates.llm = {
        provider: llmProvider,
        model: llmModel,
        temperature: parseFloat(llmTemp) || 0.3,
        base_url: llmBaseUrl,
      }
    }
    if (langDirty) {
      updates.output = { language, analysis_prompt: analysisPrompt }
    }
    if (Object.keys(updates).length === 0) return
    setSaving(true)
    try {
      await onConfigSave(updates)
      setLlmDirty(false)
      setLangDirty(false)
    } finally {
      setSaving(false)
    }
  }

  const handleCancel = () => {
    if (config) {
      setLlmProvider(config.llm.provider)
      setLlmModel(config.llm.model)
      setLlmTemp(String(config.llm.temperature ?? ''))
      setLlmBaseUrl(config.llm.base_url)
      setLanguage(config.output.language)
      setAnalysisPrompt(config.output.analysis_prompt || '')
      const presets = MODEL_OPTIONS[config.llm.provider] ?? []
      setCustomModel(presets.length === 0 || !presets.includes(config.llm.model))
    }
    setLlmDirty(false)
    setLangDirty(false)
    onClose()
  }

  const handleChangePassword = async () => {
    setPwdMsg(null)
    if (!newPwd) { setPwdMsg({ type: 'err', text: '请输入新密码' }); return }
    if (newPwd !== confirmPwd) { setPwdMsg({ type: 'err', text: '两次输入的密码不一致' }); return }
    setPwdSaving(true)
    try {
      await api.changePassword(oldPwd, newPwd)
      setPwdMsg({ type: 'ok', text: '密码修改成功' })
      setOldPwd(''); setNewPwd(''); setConfirmPwd('')
    } catch (e) {
      setPwdMsg({ type: 'err', text: e instanceof Error ? e.message : '修改失败' })
    } finally {
      setPwdSaving(false)
    }
  }

  const handleCreateDept = async () => {
    if (!newDeptName.trim()) return
    setDeptMsg('')
    try {
      await api.createDepartment(newDeptName.trim())
      setNewDeptName('')
      const depts = await api.listDepartments()
      setDepartments(depts)
      setDeptMsg('部门创建成功')
    } catch (e) {
      setDeptMsg(e instanceof Error ? e.message : '创建失败')
    }
  }

  const handleDeleteDept = async (id: number) => {
    try {
      await api.deleteDepartment(id)
      setDepartments(prev => prev.filter(d => d.id !== id))
    } catch (e) {
      setDeptMsg(e instanceof Error ? e.message : '删除失败')
    }
  }

  const handleResetPassword = async () => {
    if (!resetUserId || !resetPwd) return
    setResetMsg(null)
    setResetSaving(true)
    try {
      await api.adminResetPassword(resetUserId, resetPwd)
      setResetMsg({ type: 'ok', text: '密码重置成功' })
      setResetPwd('')
      setTimeout(() => { setResetUserId(null); setResetMsg(null) }, 1500)
    } catch (e) {
      setResetMsg({ type: 'err', text: e instanceof Error ? e.message : '重置失败' })
    } finally {
      setResetSaving(false)
    }
  }

  const handleRoleChange = async (userId: string, newRole: string, displayName: string) => {
    const action = newRole === 'admin' ? '提升为管理员' : '撤销管理员权限'
    if (!window.confirm(`确定要将「${displayName}」${action}吗？`)) return
    try {
      const updated = await api.updateUserRole(userId, newRole)
      setUsers(prev => prev.map(u => u.id === userId ? updated : u))
    } catch (e) {
      alert(e instanceof Error ? e.message : '操作失败')
    }
  }

  const handleClearCache = async () => {
    if (!window.confirm('确定要清空本地文献缓存吗？\n\n所有缓存的文献数据将被永久删除。\n（各会话内的文献不受影响）\n\n此操作不可撤销。')) return
    setCacheClearing(true)
    try {
      const res = await api.clearCache()
      setCacheCount(0)
      alert(`已清除 ${res.removed} 篇文献缓存`)
    } catch (e) {
      alert(`清空失败: ${e instanceof Error ? e.message : '未知错误'}`)
    } finally {
      setCacheClearing(false)
    }
  }

  const handleSaveStorage = async () => {
    if (!storageDir.trim()) return
    setStorageMsg(null)
    setStorageSaving(true)
    try {
      const res = await api.updateStorageSettings(storageDir.trim())
      setStorageDirOriginal(res.data_dir)
      setResolvedPath(res.resolved_path)
      if (res.migrated && res.migrated_items?.length) {
        setStorageMsg({ type: 'ok', text: `存储路径已更新，已迁移: ${res.migrated_items.join('、')}` })
      } else if (res.migrated === false) {
        setStorageMsg({ type: 'ok', text: '路径未变化，无需迁移' })
      } else {
        setStorageMsg({ type: 'ok', text: '存储路径已更新' })
      }
    } catch (e) {
      setStorageMsg({ type: 'err', text: e instanceof Error ? e.message : '保存失败' })
    } finally {
      setStorageSaving(false)
    }
  }

  if (!open) return null

  return (
    <div className="drawer-overlay" onClick={onClose}>
      <div className="drawer-panel" onClick={e => e.stopPropagation()}>
        <div className="drawer-header">
          <h3>设置</h3>
          <button className="drawer-close" onClick={onClose}>&times;</button>
        </div>

        <div className="drawer-tabs">
          {tabs.map(t => (
            <button
              key={t.key}
              className={`drawer-tab ${tab === t.key ? 'active' : ''}`}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="drawer-body">
          {/* Tab: 搜索策略 */}
          {tab === 'search' && (
            <div className="settings-tab-content">
              <div className="settings-section">
                <h5 className="settings-section-title">数据源</h5>
                <div className="source-list">
                  {sources.map(s => {
                    const checked = enabledSources.has(s.id)
                    const noKey = s.key_required && !s.has_api_key
                    return (
                      <label
                        key={s.id}
                        className={`source-item ${noKey ? 'source-unavailable' : ''}`}
                        title={noKey ? `需配置环境变量 ${s.api_key_env}` : s.description}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => onToggle(s.id)}
                          disabled={noKey}
                        />
                        <span className="source-name">{s.name}</span>
                        {noKey && <span className="source-key-hint">需 API Key</span>}
                      </label>
                    )
                  })}
                </div>
              </div>
              <div className="settings-section">
                <h5 className="settings-section-title">检索参数</h5>
                <div className="settings-field">
                  <label>每源每次获取数</label>
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={maxResults}
                    onChange={e => onMaxResultsChange(parseInt(e.target.value) || 200)}
                  />
                </div>
                <div className="settings-field">
                  <label>起始日期</label>
                  <input
                    type="date"
                    value={dateFrom}
                    onChange={e => onDateFromChange(e.target.value)}
                  />
                </div>
                <div className="settings-field">
                  <label>截止日期</label>
                  <input
                    type="date"
                    value={dateTo}
                    onChange={e => onDateToChange(e.target.value)}
                  />
                </div>
              </div>
            </div>
          )}

          {/* Tab: 模型配置 */}
          {tab === 'model' && (
            <div className="settings-tab-content">
              <div className="settings-section">
                <div className="settings-field">
                  <label>Provider</label>
                  <select value={llmProvider} onChange={e => handleProviderChange(e.target.value)}>
                    <option value="openai">OpenAI</option>
                    <option value="anthropic">Anthropic</option>
                    <option value="local">Local</option>
                  </select>
                </div>
                <div className="settings-field">
                  <label>Model</label>
                  {modelOptions.length > 0 && !customModel ? (
                    <select value={llmModel} onChange={e => handleModelSelect(e.target.value)}>
                      {modelOptions.map(m => (
                        <option key={m} value={m}>{m}</option>
                      ))}
                      <option value="__custom__">自定义...</option>
                    </select>
                  ) : (
                    <div className="settings-model-custom">
                      <input
                        type="text"
                        value={llmModel}
                        onChange={e => { setLlmModel(e.target.value); setLlmDirty(true) }}
                        placeholder="输入模型名称"
                      />
                      {(MODEL_OPTIONS[llmProvider] ?? []).length > 0 && (
                        <button
                          className="settings-model-back"
                          onClick={() => {
                            setCustomModel(false)
                            const first = (MODEL_OPTIONS[llmProvider] ?? [])[0]
                            if (first) setLlmModel(first)
                            setLlmDirty(true)
                          }}
                          title="返回预设列表"
                        >
                          列表
                        </button>
                      )}
                    </div>
                  )}
                </div>
                <div className="settings-field">
                  <label>Temperature</label>
                  <input
                    type="number"
                    step="0.1"
                    min={0}
                    max={2}
                    value={llmTemp}
                    onChange={e => { setLlmTemp(e.target.value); setLlmDirty(true) }}
                  />
                </div>
                <div className="settings-field">
                  <label>Base URL</label>
                  <input
                    type="text"
                    value={llmBaseUrl}
                    onChange={e => { setLlmBaseUrl(e.target.value); setLlmDirty(true) }}
                    placeholder="留空使用默认"
                  />
                </div>
              </div>
              {llmDirty && (
                <div className="settings-btn-group">
                  <button className="settings-save-btn" onClick={handleSave} disabled={saving}>
                    {saving ? '保存中...' : '保存模型配置'}
                  </button>
                  <button className="settings-cancel-btn" onClick={handleCancel} disabled={saving}>
                    取消
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Tab: 报告生成 */}
          {tab === 'report' && (
            <div className="settings-tab-content">
              <div className="settings-section">
                <div className="settings-field">
                  <label>输出语言</label>
                  <select
                    value={language}
                    onChange={e => { setLanguage(e.target.value); setLangDirty(true) }}
                  >
                    <option value="zh">中文</option>
                    <option value="en">English</option>
                  </select>
                </div>
              </div>
              {/* TODO: 综述报告要求（暂时隐藏）
              <div className="settings-section">
                <h5 className="settings-section-title">综述报告要求</h5>
                <textarea
                  className="settings-prompt-textarea"
                  value={analysisPrompt}
                  onChange={e => { setAnalysisPrompt(e.target.value); setLangDirty(true) }}
                  rows={14}
                />
              </div>
              */}
              {langDirty && (
                <div className="settings-btn-group">
                  <button className="settings-save-btn" onClick={handleSave} disabled={saving}>
                    {saving ? '保存中...' : '保存报告设置'}
                  </button>
                  <button className="settings-cancel-btn" onClick={handleCancel} disabled={saving}>
                    取消
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Tab: 个人信息 */}
          {tab === 'profile' && user && (
            <div className="settings-tab-content">
              <div className="settings-section">
                <h5 className="settings-section-title">账户信息</h5>
                <div className="profile-info">
                  <div className="profile-row">
                    <span className="profile-label">用户名</span>
                    <span className="profile-value">{user.username}</span>
                  </div>
                  <div className="profile-row">
                    <span className="profile-label">显示名称</span>
                    <span className="profile-value">{user.display_name}</span>
                  </div>
                  <div className="profile-row">
                    <span className="profile-label">部门</span>
                    <span className="profile-value">{user.department_name || '未分配'}</span>
                  </div>
                  <div className="profile-row">
                    <span className="profile-label">角色</span>
                    <span className="profile-value">{user.role === 'admin' ? '管理员' : '普通用户'}</span>
                  </div>
                </div>
              </div>
              <div className="settings-section">
                <h5 className="settings-section-title">修改密码</h5>
                <div className="settings-field">
                  <label>原密码</label>
                  <input type="password" value={oldPwd} onChange={e => setOldPwd(e.target.value)} />
                </div>
                <div className="settings-field">
                  <label>新密码</label>
                  <input type="password" value={newPwd} onChange={e => setNewPwd(e.target.value)} />
                </div>
                <div className="settings-field">
                  <label>确认密码</label>
                  <input type="password" value={confirmPwd} onChange={e => setConfirmPwd(e.target.value)} />
                </div>
                {pwdMsg && (
                  <div className={`pwd-msg ${pwdMsg.type === 'ok' ? 'pwd-ok' : 'pwd-err'}`}>
                    {pwdMsg.text}
                  </div>
                )}
                <button
                  className="settings-save-btn"
                  onClick={handleChangePassword}
                  disabled={pwdSaving || !oldPwd || !newPwd}
                  style={{ marginTop: 8 }}
                >
                  {pwdSaving ? '修改中...' : '修改密码'}
                </button>
              </div>
            </div>
          )}

          {/* Tab: 用户管理（管理员） */}
          {tab === 'admin' && user?.role === 'admin' && (
            <div className="settings-tab-content">
              <div className="settings-section">
                <h5 className="settings-section-title">部门管理</h5>
                <div className="admin-dept-add">
                  <input
                    type="text"
                    value={newDeptName}
                    onChange={e => setNewDeptName(e.target.value)}
                    placeholder="输入部门名称"
                    onKeyDown={e => e.key === 'Enter' && handleCreateDept()}
                  />
                  <button onClick={handleCreateDept} disabled={!newDeptName.trim()}>添加</button>
                </div>
                {deptMsg && <div className="admin-msg">{deptMsg}</div>}
                <div className="admin-dept-list">
                  {departments.length === 0 ? (
                    <div className="admin-empty">暂无部门</div>
                  ) : (
                    departments.map(d => (
                      <div key={d.id} className="admin-dept-item">
                        <span>{d.name}</span>
                        <button
                          className="admin-delete-btn"
                          onClick={() => handleDeleteDept(d.id)}
                          title="删除部门"
                        >
                          删除
                        </button>
                      </div>
                    ))
                  )}
                </div>
              </div>
              <div className="settings-section">
                <h5 className="settings-section-title">用户列表</h5>
                <div className="admin-user-list">
                  {users.length === 0 ? (
                    <div className="admin-empty">暂无用户</div>
                  ) : (
                    <table className="admin-user-table">
                      <thead>
                        <tr>
                          <th>用户名</th>
                          <th>显示名</th>
                          <th>部门</th>
                          <th>角色</th>
                          <th>操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {users.map(u => (
                          <tr key={u.id}>
                            <td>{u.username}</td>
                            <td>{u.display_name}</td>
                            <td>{u.department_name || '-'}</td>
                            <td>{u.role === 'admin' ? '管理员' : '用户'}</td>
                            <td>
                              <div className="admin-actions-cell">
                                {resetUserId === u.id ? (
                                  <div className="reset-pwd-inline">
                                    <input
                                      type="text"
                                      value={resetPwd}
                                      onChange={e => setResetPwd(e.target.value)}
                                      placeholder="输入新密码"
                                      className="reset-pwd-input"
                                      onKeyDown={e => e.key === 'Enter' && handleResetPassword()}
                                    />
                                    <button
                                      className="reset-pwd-confirm"
                                      onClick={handleResetPassword}
                                      disabled={resetSaving || !resetPwd}
                                    >
                                      确定
                                    </button>
                                    <button
                                      className="reset-pwd-cancel"
                                      onClick={() => { setResetUserId(null); setResetPwd(''); setResetMsg(null) }}
                                    >
                                      取消
                                    </button>
                                  </div>
                                ) : (
                                  <>
                                    <button
                                      className="admin-reset-btn"
                                      onClick={() => { setResetUserId(u.id); setResetPwd(''); setResetMsg(null) }}
                                    >
                                      重置密码
                                    </button>
                                    {u.id !== user?.id && (
                                      <button
                                        className={u.role === 'admin' ? 'admin-demote-btn' : 'admin-promote-btn'}
                                        onClick={() => handleRoleChange(u.id, u.role === 'admin' ? 'user' : 'admin', u.display_name)}
                                      >
                                        {u.role === 'admin' ? '撤销管理员' : '提升为管理员'}
                                      </button>
                                    )}
                                  </>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                  {resetMsg && (
                    <div className={`pwd-msg ${resetMsg.type === 'ok' ? 'pwd-ok' : 'pwd-err'}`}>
                      {resetMsg.text}
                    </div>
                  )}
                </div>
              </div>
              <div className="settings-section">
                <h5 className="settings-section-title">数据管理</h5>
                <div className="admin-data-row">
                  <span>本地文献缓存：{cacheCount ?? '...'} 篇</span>
                  <button
                    className="admin-danger-btn"
                    onClick={handleClearCache}
                    disabled={cacheClearing || cacheCount === 0}
                  >
                    {cacheClearing ? '清空中...' : '清空缓存'}
                  </button>
                </div>
              </div>
            </div>
          )}
          {/* Tab: 系统设置（管理员） */}
          {tab === 'system' && user?.role === 'admin' && (
            <div className="settings-tab-content">
              <div className="settings-section">
                <h5 className="settings-section-title">数据存储路径</h5>
                <p className="settings-hint">
                  所有会话、缓存和下载文件的存储目录。支持相对路径（相对于项目根目录）或绝对路径。
                </p>
                <div className="settings-field">
                  <label>存储路径</label>
                  <input
                    type="text"
                    value={storageDir}
                    onChange={e => { setStorageDir(e.target.value); setStorageMsg(null) }}
                    placeholder="例如: data 或 /mnt/storage/bioscholars"
                  />
                </div>
                {resolvedPath && (
                  <div className="settings-resolved-path">
                    实际路径：{resolvedPath}
                  </div>
                )}
                {storageMsg && (
                  <div className={`pwd-msg ${storageMsg.type === 'ok' ? 'pwd-ok' : 'pwd-err'}`}>
                    {storageMsg.text}
                  </div>
                )}
                {storageDir.trim() !== storageDirOriginal && (
                  <div className="settings-btn-group">
                    <button
                      className="settings-save-btn"
                      onClick={handleSaveStorage}
                      disabled={storageSaving || !storageDir.trim()}
                    >
                      {storageSaving ? '保存中...' : '保存'}
                    </button>
                    <button
                      className="settings-cancel-btn"
                      onClick={() => { setStorageDir(storageDirOriginal); setStorageMsg(null) }}
                      disabled={storageSaving}
                    >
                      取消
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
