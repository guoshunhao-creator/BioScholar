import { createContext, useContext, useState, useEffect, useCallback } from 'react'
import type { ReactNode } from 'react'
import type { UserInfo } from '../types'
import * as api from '../api'

interface AuthContextType {
  user: UserInfo | null
  authEnabled: boolean
  loading: boolean
  login: (username: string, password: string) => Promise<void>
  register: (username: string, password: string, displayName: string, departmentId?: number | null) => Promise<void>
  logout: () => void
}

const AuthContext = createContext<AuthContextType | null>(null)

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth 必须在 AuthProvider 内部使用')
  return ctx
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserInfo | null>(null)
  const [authEnabled, setAuthEnabled] = useState(false)
  const [loading, setLoading] = useState(true)

  // 启动时检查认证状态
  useEffect(() => {
    let cancelled = false

    async function init() {
      try {
        // 先获取配置，判断是否启用认证
        const cfg = await api.getConfig()
        if (cancelled) return

        if (!cfg.auth.enabled) {
          // 认证未开启，直接进入
          setAuthEnabled(false)
          setLoading(false)
          return
        }

        setAuthEnabled(true)

        // 认证开启，检查已有 token
        const token = api.getToken()
        if (token) {
          try {
            const me = await api.getMe()
            if (!cancelled) setUser(me)
          } catch {
            // token 无效，清除
            api.clearToken()
          }
        }
      } catch {
        // 配置加载失败（可能后端未启动），默认不需要认证
        setAuthEnabled(false)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    init()
    return () => { cancelled = true }
  }, [])

  const login = useCallback(async (username: string, password: string) => {
    const res = await api.login(username, password)
    api.setToken(res.access_token)
    setUser(res.user)
  }, [])

  const register = useCallback(async (
    username: string,
    password: string,
    displayName: string,
    departmentId?: number | null,
  ) => {
    const res = await api.register(username, password, displayName, departmentId)
    api.setToken(res.access_token)
    setUser(res.user)
  }, [])

  const logout = useCallback(() => {
    api.clearToken()
    setUser(null)
  }, [])

  return (
    <AuthContext.Provider value={{ user, authEnabled, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  )
}
