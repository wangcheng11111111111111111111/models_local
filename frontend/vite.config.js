import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { readFileSync } from 'node:fs'

export function validHost(host) {
  if (typeof host !== 'string' || !host || host.length > 253) return false
  const labels = host.split('.')
  if (labels.length === 4 && labels.every(label => /^\d+$/.test(label))) {
    return labels.every(label => Number(label) <= 255 && String(Number(label)) === label)
      && labels.some(label => Number(label) !== 0)
  }
  if (/^[0-9.]+$/.test(host)) return false
  return labels.every(label => /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(label))
}

function readBackendTarget() {
  const configUrl = new URL('../backend/config/config.json', import.meta.url)
  let runtimeConfig
  try {
    runtimeConfig = JSON.parse(readFileSync(configUrl, 'utf8').replace(/^\uFEFF/, ''))
  } catch (error) {
    throw new Error(`无法读取后端配置 ${configUrl.pathname}：${error.message}`, { cause: error })
  }

  const { host, port } = runtimeConfig
  if (!validHost(host) || !Number.isInteger(port) || port < 1024 || port > 65535) {
    throw new Error('backend/config/config.json 中的 host 或 port 无效')
  }
  return `http://${host}:${port}`
}

export default defineConfig(({ command }) => {
  const config = { plugins: [vue()] }
  if (command === 'serve') {
    config.server = {
      proxy: { '/api': { target: readBackendTarget(), changeOrigin: true } },
    }
  }
  return config
})
