import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { readFileSync } from 'node:fs'

export default defineConfig(({ command }) => {
  const config = { plugins: [vue()] }
  if (command === 'serve') {
    const source = readFileSync(new URL('../backend/config.py', import.meta.url), 'utf8')
    const port = source.match(/^PORT[ \t]*=[ \t]*(\d+)[ \t]*(?:#.*)?$/m)?.[1]
    if (!port) throw new Error('请在 backend/config.py 中使用 PORT = 数字 设置端口')
    config.server = { proxy: { '/api': { target: `http://127.0.0.1:${port}`, changeOrigin: true } } }
  }
  return config
})
