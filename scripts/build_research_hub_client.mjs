// 将 lib/research-hub-ui.js 内嵌到宿主唯一伺服的 lib/client.js。
// 用法：node scripts/build_research_hub_client.mjs [--check]
// 无第三方依赖；原 UI 源码不用转译，更改后重新运行即可保证 bundle 同源。

import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const uiPath = join(root, 'lib', 'research-hub-ui.js')
const clientPath = join(root, 'lib', 'client.js')
const begin = '  // __RESEARCH_HUB_UI_BEGIN__（由 lib/research-hub-ui.js 生成，勿手改）'
const end = '  // __RESEARCH_HUB_UI_END__'
const anchor = '  // ── apply：注入三个槽位'
const ui = readFileSync(uiPath, 'utf8').trimEnd()
const block = `${begin}\n${ui}\n${end}\n\n`
const client = readFileSync(clientPath, 'utf8')
const start = client.indexOf(begin)
const finish = client.indexOf(end)
let next
if (start !== -1 && finish !== -1 && finish > start) {
  const afterEnd = finish + end.length
  next = client.slice(0, start) + block + client.slice(afterEnd).replace(/^\n+/, '')
} else if (client.includes(anchor)) {
  next = client.replace(anchor, block + anchor)
} else {
  throw new Error('找不到 Research Hub 内嵌锚点或已有标记')
}
if (process.argv.includes('--check')) {
  if (next !== client) {
    console.error('lib/client.js 与 lib/research-hub-ui.js 不同步，请运行 node scripts/build_research_hub_client.mjs')
    process.exit(1)
  }
  console.log('Research Hub UI 内嵌块已同步')
} else {
  writeFileSync(clientPath, next)
  console.log(`已更新 ${clientPath}`)
}
