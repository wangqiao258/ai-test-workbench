import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const rootDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const normalizeVersion = (value?: string) => value?.trim().replace(/^v/, '') || ''

/** 优先使用部署注入，其次读取 version.env，最后回退到 Git tag，避免本地构建显示 vdev。 */
function resolveAppVersion() {
  const injected = normalizeVersion(process.env.APP_VERSION)
  if (injected) return injected

  const versionFile = resolve(rootDir, 'version.env')
  if (existsSync(versionFile)) {
    const match = readFileSync(versionFile, 'utf8').match(/^\s*(?:export\s+)?APP_VERSION\s*=\s*(.*?)\s*$/m)
    const fromFile = normalizeVersion(match?.[1].replace(/^(['"])(.*)\1$/, '$2'))
    if (fromFile) return fromFile
  }

  try {
    const fromGit = execFileSync('git', ['describe', '--tags', '--abbrev=0'], {
      cwd: rootDir,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    })
    const version = normalizeVersion(fromGit)
    if (version) return version
  } catch {
    // 源码包可能不包含 .git，此时保留 dev 作为最后回退。
  }

  return 'dev'
}

const APP_VERSION = resolveAppVersion()

export default defineConfig({
  plugins: [react()],
  // dev 下 TS/TSX 由 esbuild 处理，只写 define 不会替换（浏览器里会拿到未定义的标识符，
  // 版本号显示成空白）。esbuild.define 才真正作用于源码，两处都写才能覆盖 dev 与 build。
  define: {
    __APP_VERSION__: JSON.stringify(APP_VERSION),
  },
  esbuild: {
    define: {
      __APP_VERSION__: JSON.stringify(APP_VERSION),
    },
  },
  server: {
    port: 5173,
    host: '127.0.0.1',
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/ingest': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
