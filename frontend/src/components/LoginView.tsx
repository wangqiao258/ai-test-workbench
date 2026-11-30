import { useState, type FormEvent } from 'react'

interface Props {
  loading: boolean
  error?: string
  onSubmit: (username: string, password: string) => Promise<void>
}

export function LoginView({ loading, error, onSubmit }: Props) {
  const [username, setUsername] = useState('tester')
  const [password, setPassword] = useState('')

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (loading || !username.trim() || !password) return
    void onSubmit(username.trim(), password)
  }

  return (
    <div className="login-page">
      <form className="login-card" onSubmit={submit}>
        <div className="login-brand">
          <div>
            <h1>AI 协同测试工作台</h1>
            <p>登录后按项目查看运行证据与人工评审</p>
          </div>
        </div>

        <label className="login-field">
          <span>账号</span>
          <input
            type="text"
            value={username}
            autoComplete="username"
            placeholder="tester"
            onChange={(event) => setUsername(event.target.value)}
          />
        </label>

        <label className="login-field">
          <span>密码</span>
          <input
            type="password"
            value={password}
            autoComplete="current-password"
            placeholder="请输入密码"
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>

        {error && <p className="login-error">{error}</p>}

        <button
          type="submit"
          className="btn btn-primary btn-block"
          disabled={loading || !username.trim() || !password}
        >
          {loading ? '登录中…' : '登录'}
        </button>
      </form>
    </div>
  )
}
