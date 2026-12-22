// advisor-agent 宿主侧入口（node 侧）。
//
// 职责分三块：
//  1. 注册可持久化的配置 schema（enable 总开关 / 每技能开关 / 默认目标会话），
//     通过一个 /config 端点暴露给浏览器面板读写（参照官方 dsh-dafeiyu 的模式）。
//  2. 资产分发：把随包分发的脚本/方法论文档送进目标工作区。主通道是 /provision
//     预置端点——面板在投递技能指令前，把所需资产直接写进目标工作区 scripts/，
//     指令里不出现任何下载 URL，分发不依赖会话 shell 的网络权限（DSH NEXT 桌面
//     原生外壳下，会话 shell 既不认识 dsh-app:// 协议、又被宿主「浏览器访问」门禁
//     拦在 HTTP 端点之外，「让 agent 自己下载」恒不可达——2026-10 排查结论）。
//     静态下载端点（makeAssetHandler 那批）保留，供可直连宿主 HTTP 服务的场景
//     （纯 web 部署 / 手动调试）使用，面板流程不再依赖它们。
//  3. 前端所有 UI（侧边栏入口 + 技能表单 + 投递）都在 lib/client.js，
//     本文件不做任何端点外的重活，保持 payload 最小、可开源。
//
// 配置项：
//   enabled        总开关：关闭后侧边栏不出现「投研工具」入口
//   enabledSkills  启用的 skill id 列表（对应 lib/client.js 内联注册表 ADVISOR_SKILLS）
//   defaultTarget  点「运行」的默认投递目标：'new'（新开会话，默认）| 'current'（当前会话）
//                  表单内可临时覆盖。
//   tushareToken   tushare pro token：配置后由面板随工具指令以 --token 参数传给
//                  fetch_quotes.py（脚本侧最高优先级）；留空回退环境变量 TUSHARE_TOKEN
//                  / 工作区 .env。仅存于宿主设置，不入仓库。

import { createRequire } from 'node:module'
import { spawn } from 'node:child_process'
import { mkdirSync, readFileSync, realpathSync, renameSync, statSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, isAbsolute, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  createResearchHubScheduler,
} from './research-hub/scheduler.js'

const require = createRequire(import.meta.url)

export const name = 'advisor-agent'
export const inject = ['settings']
export const CONFIG_ENDPOINT = '/plugins/advisor-agent/config'
// workspace-init 脚本的静态下载端点（保留的辅助通道，供纯 web 部署/手动调试直连宿主
// HTTP 服务时用；面板流程走 /provision 预置，桌面原生外壳下会话 shell 拿不到本端点）：
// 脚本随包分发（src/workspace-init/init_workspace.py 在 files 内）。
export const ASSET_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/init_workspace.py'
const ASSET_PATH = fileURLToPath(new URL('./workspace-init/init_workspace.py', import.meta.url))
// W底筛选自包含脚本的静态分发端点（与 workspace-init 同模式）：
// 纯标准库、零 quantify 依赖，目标工作区 agent 下载后直接 python 运行。
export const WB_SCREEN_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/w_bottom_screen.py'
const WB_SCREEN_PATH = fileURLToPath(new URL('./workspace-init/w_bottom_screen.py', import.meta.url))
// 中期动量排名自包含脚本的静态分发端点（与 w-bottom-screener 同模式）：
// 纯标准库、零 quantify 依赖，目标工作区 agent 下载后直接 python 运行，一次性出目标组合。
export const MOMENTUM_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/momentum_strategy.py'
const MOMENTUM_PATH = fileURLToPath(new URL('./workspace-init/momentum_strategy.py', import.meta.url))
// ETF 动量轮动自包含脚本的静态分发端点（与 momentum-rotation 同模式）：
// 纯标准库、零 quantify 依赖，目标工作区 agent 下载后直接 python 运行，出前 K 等权目标组合。
export const ETF_ROTATION_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/etf_rotation_strategy.py'
const ETF_ROTATION_PATH = fileURLToPath(new URL('./workspace-init/etf_rotation_strategy.py', import.meta.url))
// 商品期货近/中/远期多空信号自包含脚本的静态分发端点（与 momentum-rotation 同模式）：
// 纯标准库、零 quantify 依赖，直连 tushare 增量刷库并计算四维三周期多空信号（趋势+期限结构Carry+仓单+波动率仓位）。
export const FUTURES_SIGNAL_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/futures_signal.py'
const FUTURES_SIGNAL_PATH = fileURLToPath(new URL('./workspace-init/futures_signal.py', import.meta.url))
// 宏观风格、流动性与估值分析自包含脚本的静态分发端点（与 futures-signal 同模式）：
// 纯标准库、零 quantify 依赖，输出四维透明打分与三档哑铃攻防配比建议。
export const MACRO_REGIME_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/macro_regime.py'
const MACRO_REGIME_PATH = fileURLToPath(new URL('./workspace-init/macro_regime.py', import.meta.url))
// ETF 目录（etf-map.yaml）的静态分发端点：方法与运行分离——常驻层+行业主题菜单，
// pool-build 时按 output/prosperity/state.yaml 在跟景气板块从目录映射生成当期池
// output/etf-rotation/pool.yaml（见 etf-rotation 技能），目录本身可由 agent 在池复核时补录。
export const ETF_MAP_ENDPOINT = '/plugins/advisor-agent/assets/etf-rotation/etf-map.yaml'
const ETF_MAP_PATH = fileURLToPath(new URL('../.agents/skills/etf-rotation/references/etf-map.yaml', import.meta.url))
// B站视频转录（自包含脚本）的静态分发端点：目标工作区 agent 下载后直接 python 运行，
// 不依赖 .agents/skills。脚本真源 src/workspace-init/transcribe_video.py。
export const TRANSCRIBE_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/transcribe_video.py'
const TRANSCRIBE_PATH = fileURLToPath(new URL('./workspace-init/transcribe_video.py', import.meta.url))
// 运行时环境准备（自包含脚本）的静态分发端点：在目标工作区建持久 .venv 并装
// yt-dlp/faster-whisper 等依赖。脚本真源 src/workspace-init/setup_runtime.py ——
// 由 workspace-init 职责承载，bili-video-summary 等依赖第三方库的技能统一走它。
export const SETUP_RUNTIME_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/setup_runtime.py'
const SETUP_RUNTIME_PATH = fileURLToPath(new URL('./workspace-init/setup_runtime.py', import.meta.url))
// 观察仓清单管理（自包含脚本）的静态分发端点（与 w-bottom-screener 同模式）：
// 纯标准库、零 quantify 依赖，目标工作区 agent 下载后直接 python 运行。
// watchlist-manager 技能的脚本真源，供 stock-valuation / copy-trade 等流程委托调用。
export const WATCHLIST_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/manage_watchlist.py'
const WATCHLIST_PATH = fileURLToPath(new URL('./workspace-init/manage_watchlist.py', import.meta.url))
// 景气板块跟踪状态（自包含脚本）的静态分发端点（与 watchlist-manager 同模式）：
// 纯标准库、零 quantify 依赖。prosperity-picking 技能的脚本真源，管理
// output/prosperity/state.yaml（在跟景气板块 + 剔除历史），供面板筛选/复核/选股流程调用。
export const PROSPERITY_STATE_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/prosperity_state.py'
const PROSPERITY_STATE_PATH = fileURLToPath(new URL('./workspace-init/prosperity_state.py', import.meta.url))
// 统一行情取数 CLI（自包含脚本）的静态分发端点：直连 tushare pro REST API，
// 对照本地 CSV 行情库 output/quotes-store/ 增量刷库 / 出估值快照。
// w-bottom-screener / momentum-rotation 的取数步骤，以及估值、持仓复核、
// 论据核查等即取即用场景统一走它（fetch_quotes.py --snapshot）。
export const FETCH_QUOTES_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/fetch_quotes.py'
const FETCH_QUOTES_PATH = fileURLToPath(new URL('./workspace-init/fetch_quotes.py', import.meta.url))
// 机构业绩预测取数（自包含脚本）的静态分发端点：直连同花顺 F10「盈利预测」页，
// 解析净利润/EPS 一致预期年度汇总、机构预测明细与详细指标历史实际值——
// tushare 快照没有前瞻数据，前瞻PE/PEG 的分母统一走它（stock-valuation 方法论
// 与 prosperity-picking 选股估值复用；纯标准库、无需 token、只读不写）。
export const FETCH_FORECAST_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/fetch_forecast.py'
const FETCH_FORECAST_PATH = fileURLToPath(new URL('./workspace-init/fetch_forecast.py', import.meta.url))
// 研报阅读器（自包含脚本）的静态分发端点：把一份卖方研报（本地文件或 http(s) 链接）
// 拆成可核查的主张，做一轮「只找证据」的批判性核查（有证据证伪才替换/作废，
// 拿不出证据就默认采信研报估算），再用采信后的预测推估值桥
// （前瞻PE/PEG/逐年PE/合理价区间/现价隐含要求/方向结论）。证据文件由 fetch_quotes.py
// 快照与 fetch_forecast.py 一致预期的原样输出喂入，数字不经过会话手工转抄。
export const REPORT_READER_ENDPOINT = '/plugins/advisor-agent/assets/workspace-init/report_reader.py'
const REPORT_READER_PATH = fileURLToPath(new URL('./workspace-init/report_reader.py', import.meta.url))
// 飞神交易逻辑（非脚本型方法论资产）的静态分发端点：目标工作区可能是空目录，
// 会话里没有 .agents/skills，因此不能靠 skill 调用；下载这三份 Markdown 后按其执行。
export const FEISHEN_SKILL_ENDPOINT = '/plugins/advisor-agent/assets/feishen-trading-logic/SKILL.md'
export const FEISHEN_RULEBOOK_ENDPOINT = '/plugins/advisor-agent/assets/feishen-trading-logic/feishen-rulebook.md'
export const FEISHEN_ALIASES_ENDPOINT = '/plugins/advisor-agent/assets/feishen-trading-logic/feishen-aliases.md'
const FEISHEN_SKILL_PATH = fileURLToPath(new URL('../.agents/skills/feishen-trading-logic/SKILL.md', import.meta.url))
const FEISHEN_RULEBOOK_PATH = fileURLToPath(new URL('../.agents/skills/feishen-trading-logic/references/feishen-rulebook.md', import.meta.url))
const FEISHEN_ALIASES_PATH = fileURLToPath(new URL('../.agents/skills/feishen-trading-logic/references/feishen-aliases.md', import.meta.url))
const FEISHEN_ASSETS = [
  [FEISHEN_SKILL_ENDPOINT, FEISHEN_SKILL_PATH, 'feishen-trading-logic/SKILL.md'],
  [FEISHEN_RULEBOOK_ENDPOINT, FEISHEN_RULEBOOK_PATH, 'feishen-trading-logic/feishen-rulebook.md'],
  [FEISHEN_ALIASES_ENDPOINT, FEISHEN_ALIASES_PATH, 'feishen-trading-logic/feishen-aliases.md'],
]
// 个股估值资产的静态分发端点（保留的辅助通道，主通道为 /provision 预置）：
// 与 feishen-trading-logic 同模式（工具类调用、不走 skill）——目标工作区可能是空目录
// （会话里没有 .agents/skills），投研面板的「个股估值」工具与 prosperity-picking 的
// 选股估值步骤按预置到 scripts/stock-valuation/ 的方法论文档执行，任意工作区都能拿到
// 完整 stock-valuation 方法论；fetch_snapshot.py 是方法论中「fetch_quotes.py 不可用时
// 退回」的纯标准库双源直连取数脚本，一并分发保证取数链完整。
export const STOCK_VAL_SKILL_ENDPOINT = '/plugins/advisor-agent/assets/stock-valuation/SKILL.md'
export const STOCK_VAL_DATA_ENDPOINT = '/plugins/advisor-agent/assets/stock-valuation/data-source.md'
export const STOCK_VAL_SNAPSHOT_ENDPOINT = '/plugins/advisor-agent/assets/stock-valuation/fetch_snapshot.py'
const STOCK_VAL_SKILL_PATH = fileURLToPath(new URL('../.agents/skills/stock-valuation/SKILL.md', import.meta.url))
const STOCK_VAL_DATA_PATH = fileURLToPath(new URL('../.agents/skills/stock-valuation/references/data-source.md', import.meta.url))
const STOCK_VAL_SNAPSHOT_PATH = fileURLToPath(new URL('../.agents/skills/stock-valuation/scripts/fetch_snapshot.py', import.meta.url))
const STOCK_VAL_ASSETS = [
  [STOCK_VAL_SKILL_ENDPOINT, STOCK_VAL_SKILL_PATH, 'stock-valuation/SKILL.md', 'text/markdown; charset=utf-8'],
  [STOCK_VAL_DATA_ENDPOINT, STOCK_VAL_DATA_PATH, 'stock-valuation/data-source.md', 'text/markdown; charset=utf-8'],
  [STOCK_VAL_SNAPSHOT_ENDPOINT, STOCK_VAL_SNAPSHOT_PATH, 'stock-valuation/fetch_snapshot.py', 'text/x-python; charset=utf-8'],
]
// 题材催化与 9:25 竞价路由引擎（纯标准库多文件包）：随包分发到目标工作区
// scripts/theme_catalyst/，面板指令以 python -m scripts.theme_catalyst.cli 调用；
// 注册表与方法论文档以 .agents/skills/theme-catalyst/ 为单一真源，仓库根
// skills/theme-catalyst/ 仅保留同名文件软链以兼容规格文档中的 CLI 命令。
const THEME_CATALYST_PACKAGE_DIR = fileURLToPath(new URL('./quantify/theme_catalyst/', import.meta.url))
const THEME_CATALYST_SKILL_PATH = fileURLToPath(new URL('../.agents/skills/theme-catalyst/SKILL.md', import.meta.url))
const THEME_CATALYST_REGISTRY_PATH = fileURLToPath(new URL('../.agents/skills/theme-catalyst/themes_registry.json', import.meta.url))

// ── /provision 预置资产白名单 ─────────────────────────────────────────────────
// 键 = 目标工作区内的相对路径（POSIX 风格），值 = 随包分发的源文件绝对路径。
// 端点只接受白名单键：不接受任意路径，目标永远落在目标工作区 scripts/ 树内
// （feishen 方法论与 stock-valuation 方法论各自收拢到 scripts/ 下同名子目录，
// 与技能指令中的引用路径一致）。
export const PROVISION_ENDPOINT = '/plugins/advisor-agent/provision'
export const RESEARCH_HUB_STATE_ENDPOINT = '/plugins/advisor-agent/research-hub/state'
export const RESEARCH_HUB_REPLAY_ENDPOINT = '/plugins/advisor-agent/research-hub/replay'
export const RESEARCH_HUB_SANDBOX_ENDPOINT = '/plugins/advisor-agent/research-hub/sandbox'
export const RESEARCH_HUB_REFRESH_ENDPOINT = '/plugins/advisor-agent/research-hub/refresh'
export const RESEARCH_HUB_LEDGER_ENDPOINT = '/plugins/advisor-agent/research-hub/ledger'
export const RESEARCH_HUB_STAGE_ENDPOINT = '/plugins/advisor-agent/research-hub/stage'
export const RESEARCH_HUB_IMPORT_LEGACY_ENDPOINT = '/plugins/advisor-agent/research-hub/import-legacy'
export const RESEARCH_HUB_PROBE_ENDPOINT = '/plugins/advisor-agent/research-hub/probe-workspaces'
export const RESEARCH_HUB_SCHEDULED_SESSION_ENDPOINT = '/plugins/advisor-agent/research-hub/scheduled-session'
const PLUGIN_ROOT = fileURLToPath(new URL('..', import.meta.url))
const RESEARCH_HUB_FIXTURE_DIR = join(PLUGIN_ROOT, 'src', 'research-hub', 'replays')
const RESEARCH_HUB_PYTHON = process.env.RESEARCH_HUB_PYTHON || 'python3'
const PROVISION_ASSETS = new Map([
  ['scripts/init_workspace.py', ASSET_PATH],
  ['scripts/setup_runtime.py', SETUP_RUNTIME_PATH],
  ['scripts/fetch_quotes.py', FETCH_QUOTES_PATH],
  ['scripts/fetch_forecast.py', FETCH_FORECAST_PATH],
  ['scripts/report_reader.py', REPORT_READER_PATH],
  ['scripts/w_bottom_screen.py', WB_SCREEN_PATH],
  ['scripts/momentum_strategy.py', MOMENTUM_PATH],
  ['scripts/etf_rotation_strategy.py', ETF_ROTATION_PATH],
  ['scripts/futures_signal.py', FUTURES_SIGNAL_PATH],
  ['scripts/macro_regime.py', MACRO_REGIME_PATH],
  ['scripts/theme_catalyst/__init__.py', join(THEME_CATALYST_PACKAGE_DIR, '__init__.py')],
  ['scripts/theme_catalyst/engine.py', join(THEME_CATALYST_PACKAGE_DIR, 'engine.py')],
  ['scripts/theme_catalyst/cli.py', join(THEME_CATALYST_PACKAGE_DIR, 'cli.py')],
  ['scripts/theme_catalyst/hub_cli.py', join(THEME_CATALYST_PACKAGE_DIR, 'hub_cli.py')],
  ['scripts/theme_catalyst/hub_runtime.py', join(THEME_CATALYST_PACKAGE_DIR, 'hub_runtime.py')],
  ['scripts/theme_catalyst/data_sources.py', join(THEME_CATALYST_PACKAGE_DIR, 'data_sources.py')],
  ['scripts/research_hub/__init__.py', join(THEME_CATALYST_PACKAGE_DIR, '..', 'research_hub', '__init__.py')],
  ['scripts/research_hub/common.py', join(THEME_CATALYST_PACKAGE_DIR, '..', 'research_hub', 'common.py')],
  ['scripts/research_hub/momentum_adapter.py', join(THEME_CATALYST_PACKAGE_DIR, '..', 'research_hub', 'momentum_adapter.py')],
  ['scripts/research_hub/futures_adapter.py', join(THEME_CATALYST_PACKAGE_DIR, '..', 'research_hub', 'futures_adapter.py')],
  ['scripts/research_hub/ledger_store.py', join(THEME_CATALYST_PACKAGE_DIR, '..', 'research_hub', 'ledger_store.py')],
  ['scripts/research_hub/state.py', join(THEME_CATALYST_PACKAGE_DIR, '..', 'research_hub', 'state.py')],
  ['scripts/theme_catalyst/themes_registry.json', THEME_CATALYST_REGISTRY_PATH],
  ['scripts/theme_catalyst/SKILL.md', THEME_CATALYST_SKILL_PATH],
  // ETF 目录是用户可补录的运行时资产，缺失才初始化，不能随每次投递覆盖。
  ['output/etf-rotation/etf-map.yaml', ETF_MAP_PATH],
  ['scripts/transcribe_video.py', TRANSCRIBE_PATH],
  ['scripts/manage_watchlist.py', WATCHLIST_PATH],
  ['scripts/manage_holdings.py', join(PLUGIN_ROOT, '.agents', 'skills', 'portfolio-tracker', 'scripts', 'manage_holdings.py')],
  ['scripts/portfolio-tracker/SKILL.md', join(PLUGIN_ROOT, '.agents', 'skills', 'portfolio-tracker', 'SKILL.md')],
  ['scripts/prosperity_state.py', PROSPERITY_STATE_PATH],
  ['scripts/feishen-trading-logic/SKILL.md', FEISHEN_SKILL_PATH],
  ['scripts/feishen-trading-logic/feishen-rulebook.md', FEISHEN_RULEBOOK_PATH],
  ['scripts/feishen-trading-logic/feishen-aliases.md', FEISHEN_ALIASES_PATH],
  ['scripts/stock-valuation/SKILL.md', STOCK_VAL_SKILL_PATH],
  ['scripts/stock-valuation/data-source.md', STOCK_VAL_DATA_PATH],
  ['scripts/fetch_snapshot.py', STOCK_VAL_SNAPSHOT_PATH],
])

let Schema = null
try {
  Schema = require('@deepseek-ai/schemastery')
} catch (e) {
  // schemastery 未安装：跳过宿主配置 schema，仅保留 /config 端点（值取默认）。
}

// 默认启用的技能固定来自 lib/client.js 内联注册表 ADVISOR_SKILLS 的 id 集合；若丢失，用最小兜底。
export const DEFAULT_ENABLED_SKILLS = ['stock-valuation', 'report-reading', 'copy-trade', 'workspace-init', 'w-bottom-screener', 'momentum-rotation', 'etf-rotation', 'futures-signal', 'macro-regime', 'theme-catalyst', 'bili-video-summary', 'feishen-trading-logic', 'prosperity-picking']

const defaults = Object.freeze({
  enabled: true,
  enabledSkills: DEFAULT_ENABLED_SKILLS,
  defaultTarget: 'new',
  tushareToken: '',
  researchHubWorkspace: '',
  wechatNotifyEnabled: true,
  wechatTarget: '文件传输助手',
})

function publicConfig(config = {}) {
  return {
    enabled: config.enabled !== false,
    // 升级兼容：把「新默认启用的技能」并入已保存列表，避免旧 settings 里只有旧默认，
    // 导致新增技能（如 copy-trade）被 enabledSkills 过滤掉、入口消失。
    enabledSkills: (() => {
      const saved = Array.isArray(config.enabledSkills) ? config.enabledSkills : defaults.enabledSkills.slice()
      const merged = new Set(saved)
      for (const id of defaults.enabledSkills) merged.add(id)
      return [...merged]
    })(),
    defaultTarget: config.defaultTarget === 'current' ? 'current' : 'new',
    tushareToken: typeof config.tushareToken === 'string' ? config.tushareToken : '',
    researchHubWorkspace: typeof config.researchHubWorkspace === 'string'
      ? config.researchHubWorkspace
      : '',
    wechatNotifyEnabled: config.wechatNotifyEnabled !== false,
    wechatTarget: typeof config.wechatTarget === 'string' && config.wechatTarget.trim()
      ? config.wechatTarget.trim()
      : defaults.wechatTarget,
  }
}

function localSettingsScope(value) {
  return {
    get: () => value,
    watch: () => () => {},
    update: async () => {},
  }
}

export function defaultAdvisorConfigPath() {
  return process.env.ADVISOR_AGENT_CONFIG_PATH
    || join(homedir(), '.config', 'advisor-agent', 'settings.json')
}

export function createPersistentSettingsScope(initial = {}, hostSettings = null, options = {}) {
  const configPath = options.configPath || defaultAdvisorConfigPath()
  let disk = {}
  try {
    const parsed = JSON.parse(readFileSync(configPath, 'utf8'))
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) disk = parsed
  } catch {}
  let hostInitial = {}
  try {
    const value = hostSettings && typeof hostSettings.get === 'function' ? hostSettings.get() : null
    if (value && typeof value === 'object' && !Array.isArray(value)) hostInitial = value
  } catch {}
  let current = publicConfig({ ...(initial || {}), ...hostInitial, ...disk })
  const persist = () => {
    mkdirSync(dirname(configPath), { recursive: true })
    const temp = `${configPath}.${process.pid}.${Date.now()}.tmp`
    writeFileSync(temp, JSON.stringify(current, null, 2), 'utf8')
    renameSync(temp, configPath)
  }
  return {
    get: () => publicConfig(current),
    watch: (...args) => {
      try { return hostSettings && typeof hostSettings.watch === 'function' ? hostSettings.watch(...args) : () => {} } catch { return () => {} }
    },
    update: async (patch = {}) => {
      current = publicConfig({ ...current, ...(patch || {}) })
      persist()
      try {
        if (hostSettings && typeof hostSettings.update === 'function') await hostSettings.update(patch)
      } catch {}
      return publicConfig(current)
    },
  }
}

export const Config = Schema
  ? Schema.object({
      enabled: Schema.boolean().default(true).description('启用投研工具入口（关闭后侧边栏不显示）'),
      enabledSkills: Schema.array(Schema.string())
        .default(DEFAULT_ENABLED_SKILLS)
        .role('list')
        .description('在投研工具面板中启用的技能'),
      defaultTarget: Schema.union([
        Schema.const('new').description('新开会话'),
        Schema.const('current').description('当前会话'),
      ]).default('new').description('点击「运行」后默认把技能指令投递到哪里（表单内可临时切换）'),
      tushareToken: Schema.string().default('')
        .description('tushare pro token：配置后随工具指令以 --token 参数传给 fetch_quotes.py；'
          + '留空回退环境变量 TUSHARE_TOKEN / 工作区 .env'),
      researchHubWorkspace: Schema.string().default('')
        .description('Research Hub 定时任务写入的工作区绝对路径；首次打开窗口会自动绑定当前工作区'),
      wechatNotifyEnabled: Schema.boolean().default(true)
        .description('结论通过 Computer Use 微信推送到手机'),
      wechatTarget: Schema.string().default('文件传输助手')
        .description('微信接收对象（默认「文件传输助手」，也可填备注名或群名）'),
    }).description('投研工具：以表单化方式调用投顾技能（个股估值等）')
  : null

// ── /config 端点 ──────────────────────────────────────────────────────────────
// 前端只允许本地回环访问（与 dsh-dafeiyu 一致）：防跨源、防远程篡改配置。

function jsonResponse(res, status, body) {
  const payload = JSON.stringify(body)
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
    'content-length': Buffer.byteLength(payload),
  })
  res.end(payload)
}

function isLoopback(address) {
  return address === '127.0.0.1' || address === '::1' || address === '::ffff:127.0.0.1'
}

// 读请求体并按 JSON 解析（/config PATCH 与 /provision POST 共用，均限 8KB）。
async function readJsonBody(req) {
  const chunks = []
  let bytes = 0
  for await (const chunk of req) {
    bytes += chunk.length
    if (bytes > 8192) throw new Error('request body is too large')
    chunks.push(chunk)
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'))
}

async function readPatch(req) {
  const value = await readJsonBody(req)
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('patch must be an object')
  }
  const allowed = new Set(Object.keys(defaults))
  if (Object.keys(value).some((key) => !allowed.has(key))) {
    throw new Error('patch contains an unknown setting')
  }
  return value
}

export function createConfigHandler(settings) {
  return async (req, res) => {
    if (!isLoopback(req.socket?.remoteAddress)) {
      jsonResponse(res, 403, { error: 'local access only' })
      return
    }
    const origin = req.headers?.origin
    if (origin) {
      let originHost
      try { originHost = new URL(origin).host } catch {}
      if (!originHost || originHost !== req.headers.host) {
        jsonResponse(res, 403, { error: 'origin mismatch' })
        return
      }
    }
    if (req.method === 'GET') {
      jsonResponse(res, 200, publicConfig(settings.get()))
      return
    }
    if (req.method !== 'PATCH') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      await settings.update(await readPatch(req))
      jsonResponse(res, 200, publicConfig(settings.get()))
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

// 静态资产下载端点（泛化）：仅回环、仅 GET，返回随包分发的脚本/方法论文本。
function makeAssetHandler(filePath, label, contentType = 'text/x-python; charset=utf-8') {
  const cached = (() => {
    try {
      return readFileSync(filePath, 'utf8')
    } catch (e) {
      return null
    }
  })()
  return async (req, res) => {
    if (!isLoopback(req.socket?.remoteAddress)) {
      jsonResponse(res, 403, { error: 'local access only' })
      return
    }
    if (req.method !== 'GET') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    if (cached === null) {
      jsonResponse(res, 404, { error: `asset not found: ${label}` })
      return
    }
    res.writeHead(200, {
      'content-type': contentType,
      'cache-control': 'no-store',
      'content-length': Buffer.byteLength(cached),
    })
    res.end(cached)
  }
}

// ── /provision 预置端点 ───────────────────────────────────────────────────────
// 面板投递技能指令前调用：把所需资产按白名单直接写进目标工作区 scripts/。
// 与 /config 同信任级（仅回环 + 同源），但只接受 POST，且只写白名单内的
// 相对路径——不接受任意路径、不越出目标工作区（relative 防御纵深校验）。
// 源文件按请求时读取（不缓存）：插件目录经符号链接直连本仓库，脚本更新后
// 无需重启宿主即可预置到最新版。按字节原样写入（Buffer 读写），不经编码往返。

function parseProvisionRequest(body) {
  if (body === null || typeof body !== 'object' || Array.isArray(body)) {
    throw new Error('provision body must be an object')
  }
  const { workspaceRoot, assets } = body
  if (typeof workspaceRoot !== 'string' || !workspaceRoot.trim()) {
    throw new Error('workspaceRoot is required')
  }
  if (!isAbsolute(workspaceRoot)) {
    throw new Error('workspaceRoot must be an absolute path')
  }
  if (!Array.isArray(assets) || assets.length === 0) {
    throw new Error('assets must be a non-empty array')
  }
  if (assets.length > PROVISION_ASSETS.size) {
    throw new Error('too many assets')
  }
  for (const key of assets) {
    if (typeof key !== 'string' || !PROVISION_ASSETS.has(key)) {
      throw new Error(`unknown asset: ${key}`)
    }
  }
  return { workspaceRoot: workspaceRoot.trim(), assets: [...new Set(assets)] }
}

export function createProvisionHandler(logger = console) {
  return async (req, res) => {
    if (!isLoopback(req.socket?.remoteAddress)) {
      jsonResponse(res, 403, { error: 'local access only' })
      return
    }
    const origin = req.headers?.origin
    if (origin) {
      let originHost
      try { originHost = new URL(origin).host } catch {}
      if (!originHost || originHost !== req.headers.host) {
        jsonResponse(res, 403, { error: 'origin mismatch' })
        return
      }
    }
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    let root
    try {
      const { workspaceRoot, assets } = parseProvisionRequest(await readJsonBody(req))
      try {
        root = realpathSync(workspaceRoot)
      } catch (e) {
        jsonResponse(res, 400, { error: `workspaceRoot not accessible: ${workspaceRoot}` })
        return
      }
      if (!statSync(root).isDirectory()) {
        jsonResponse(res, 400, { error: `workspaceRoot is not a directory: ${workspaceRoot}` })
        return
      }
      const written = []
      for (const key of assets) {
        const src = PROVISION_ASSETS.get(key)
        const dest = join(root, key)
        // 防御纵深：白名单键本身不含 ..，这里再校验一次解析结果不越出工作区根。
        const rel = relative(root, dest)
        if (rel === '' || rel.startsWith('..') || isAbsolute(rel)) {
          jsonResponse(res, 400, { error: `asset path escapes workspace: ${key}` })
          return
        }
        let content
        try {
          content = readFileSync(src)
        } catch (e) {
          logger.error?.(`advisor-agent: provision source missing: ${key} -> ${src}`)
          jsonResponse(res, 500, { error: `asset source not found: ${key}` })
          return
        }
        try {
          mkdirSync(dirname(dest), { recursive: true })
          // flag wx 原子实现「不存在才创建」，保留用户在运行时目录中的补录。
          writeFileSync(dest, content, { flag: key === 'output/etf-rotation/etf-map.yaml' ? 'wx' : 'w' })
        } catch (e) {
          if (key === 'output/etf-rotation/etf-map.yaml' && e?.code === 'EEXIST') {
            written.push(key)
            continue
          }
          logger.error?.(`advisor-agent: provision write failed: ${dest}: ${e instanceof Error ? e.message : e}`)
          jsonResponse(res, 500, { error: `write failed: ${key}` })
          return
        }
        written.push(key)
      }
      jsonResponse(res, 200, { written, workspaceRoot: root })
    } catch (error) {
      // 请求体过大 / JSON 不合法 / 字段校验失败 → 400（与 /config PATCH 同口径）。
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

// ── Research Hub：本地 API、Python 调用与调度状态装饰 ─────────────────────────

function localRequestAllowed(req, res) {
  if (!isLoopback(req.socket?.remoteAddress)) {
    jsonResponse(res, 403, { error: 'local access only' })
    return false
  }
  const origin = req.headers?.origin
  if (origin) {
    let originHost
    try { originHost = new URL(origin).host } catch {}
    if (!originHost || originHost !== req.headers.host) {
      jsonResponse(res, 403, { error: 'origin mismatch' })
      return false
    }
  }
  return true
}

function resolveWorkspaceRoot(value) {
  if (typeof value !== 'string' || !value.trim()) throw new Error('workspaceRoot is required')
  if (!isAbsolute(value)) throw new Error('workspaceRoot must be an absolute path')
  let root
  try {
    root = realpathSync(value.trim())
  } catch {
    throw new Error(`workspaceRoot not accessible: ${value}`)
  }
  if (!statSync(root).isDirectory()) throw new Error(`workspaceRoot is not a directory: ${value}`)
  return root
}

function runResearchHubCli(workspaceRoot, args, logger = console, timeoutMs = 45000, tushareToken = '') {
  return new Promise((resolve, reject) => {
    const env = {
      ...process.env,
      PYTHONPATH: [join(PLUGIN_ROOT, 'src'), process.env.PYTHONPATH].filter(Boolean).join(process.platform === 'win32' ? ';' : ':'),
      PYTHONIOENCODING: 'utf-8',
    }
    if (typeof tushareToken === 'string' && tushareToken.trim()) {
      env.TUSHARE_TOKEN = tushareToken.trim()
    }
    const child = spawn(RESEARCH_HUB_PYTHON, ['-m', 'quantify.theme_catalyst.hub_cli', ...args], {
      cwd: workspaceRoot,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    })
    let stdout = ''
    let stderr = ''
    let timedOut = false
    const timeout = setTimeout(() => {
      timedOut = true
      child.kill('SIGTERM')
      setTimeout(() => child.kill('SIGKILL'), 2000).unref?.()
    }, timeoutMs)
    timeout.unref?.()
    child.stdout.on('data', (chunk) => { stdout += chunk.toString('utf8') })
    child.stderr.on('data', (chunk) => { stderr += chunk.toString('utf8') })
    child.once('error', (error) => {
      clearTimeout(timeout)
      reject(error)
    })
    child.once('close', (code) => {
      clearTimeout(timeout)
      if (timedOut) {
        reject(new Error('Research Hub Python 子进程超时'))
        return
      }
      if (code !== 0) {
        let detail = stderr.trim()
        try {
          const parsed = JSON.parse(stderr.trim().split('\n').at(-1) || '{}')
          detail = parsed.error || detail
        } catch {}
        logger.error?.(`[research-hub] Python 退出码 ${code}: ${detail.slice(-600)}`)
        reject(new Error(detail || `Research Hub Python 退出码 ${code}`))
        return
      }
      try {
        resolve(JSON.parse(stdout))
      } catch (error) {
        reject(new Error(`Research Hub Python 输出不是 JSON：${error instanceof Error ? error.message : error}`))
      }
    })
  })
}

function stageTargetDate(tradeDate, stage) {
  const [year, month, day] = tradeDate.split('-').map(Number)
  const [hour, minute, second] = (stage === 'stage1' ? '09:00:00' : '09:25:02').split(':').map(Number)
  return new Date(Date.UTC(year, month - 1, day, hour - 8, minute, second))
}

function decorateResearchHubState(state, settings, scheduler) {
  const config = publicConfig(settings.get())
  const schedulerStatus = scheduler ? scheduler.getStatus() : null
  state.scheduler = {
    ...(schedulerStatus || {
      timezone: 'Asia/Shanghai',
      startedAt: null,
      next: { stage1: null, stage2: null, momentum_intraday: null, daily_close_sync: null },
      running: {},
      lastRuns: {},
    }),
    workspaceRoot: config.researchHubWorkspace || process.cwd(),
    workspaceBound: Boolean(config.researchHubWorkspace),
    python: RESEARCH_HUB_PYTHON,
    enabled: Boolean(scheduler),
  }
  const scheduledWorkspace = config.researchHubWorkspace || process.cwd()
  const scheduledDate = state.selected_date || state.phase2_replay_date || null
  state.scheduled_session = scheduler && typeof scheduler.getDispatchState === 'function' && scheduledDate
    ? scheduler.getDispatchState(scheduledWorkspace, scheduledDate)
    : null
  state.scheduled_pending = scheduler && typeof scheduler.getPendingSessionTask === 'function'
    ? scheduler.getPendingSessionTask(scheduledWorkspace)
    : null
  const active = state.active
  const selected = state.selected_date
  if (!active || !selected || typeof selected !== 'string') return state
  if (!active.status) active.status = {}
  if (!active.status.stages) active.status.stages = {}
  const stages = active.status.stages
  for (const stage of ['stage1', 'stage2']) {
    const label = stage === 'stage1' ? '09:00 冻结' : '09:25:02 竞价'
    const current = stages[stage]
    if (current && ['done', 'error'].includes(current.state)) continue
    const scheduled = stageTargetDate(selected, stage)
    const last = schedulerStatus?.lastRuns?.[stage]
    if (last && last.tradeDate === selected && last.ok === false) {
      stages[stage] = {
        state: 'error',
        at: last.finishedAt || last.startedAt,
        label,
        detail: last.error || '定时任务失败',
      }
    } else if (scheduled.getTime() < Date.now()) {
      stages[stage] = {
        state: 'missed',
        at: scheduled.toISOString(),
        label,
        detail: '到点未产出（宿主未运行、未绑定工作区或任务失败）',
      }
    } else {
      stages[stage] = {
        state: 'pending',
        at: scheduled.toISOString(),
        label,
        detail: stage === 'stage1' ? `等待 ${selected} 09:00:00 冻结` : `等待 ${selected} 09:25:02 抓竞价`,
      }
    }
  }
  return state
}

function hubWorkspaceFromRequest(req, body, settings) {
  if (body && body.workspaceRoot !== undefined) return resolveWorkspaceRoot(body.workspaceRoot)
  let fromQuery = ''
  try {
    fromQuery = new URL(req.url || '/', 'http://localhost').searchParams.get('workspaceRoot') || ''
  } catch {}
  if (fromQuery) return resolveWorkspaceRoot(fromQuery)
  return resolveWorkspaceRoot(String(publicConfig(settings.get()).researchHubWorkspace || process.cwd()))
}

export function createResearchHubStateHandler(settings, scheduler, logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'GET') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const url = new URL(req.url || '/', 'http://localhost')
      const date = url.searchParams.get('date') || null
      if (date && !/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error('date 格式应为 YYYY-MM-DD')
      const workspaceRoot = hubWorkspaceFromRequest(req, null, settings)
      const args = ['state', '--root', workspaceRoot, '--fixture-dir', RESEARCH_HUB_FIXTURE_DIR]
      if (date) args.push('--date', date)
      if (url.searchParams.get('replay') === '1') args.push('--replay')
      if (url.searchParams.get('dryRun') === '1') args.push('--dryrun')
      const token = publicConfig(settings.get()).tushareToken
      const state = await runResearchHubCli(workspaceRoot, args, logger, 90000, token)
      jsonResponse(res, 200, decorateResearchHubState(state, settings, scheduler))
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubReplayHandler(settings, logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const body = await readJsonBody(req)
      const workspaceRoot = resolveWorkspaceRoot(body.workspaceRoot)
      const date = typeof body.date === 'string' ? body.date : ''
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error('date 格式应为 YYYY-MM-DD')
      const fixture = join(RESEARCH_HUB_FIXTURE_DIR, `${date}.json`)
      let fixtureStat
      try { fixtureStat = statSync(fixture) } catch { fixtureStat = null }
      if (!fixtureStat || !fixtureStat.isFile()) throw new Error(`没有 ${date} 的内置真实回放夹具`)
      const result = await runResearchHubCli(workspaceRoot, [
        'replay', '--root', workspaceRoot, '--fixture', fixture, ...(body.force === true ? ['--force'] : []),
      ], logger, 30000, publicConfig(settings.get()).tushareToken)
      jsonResponse(res, 200, { ...result, workspaceRoot })
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubSandboxHandler(settings, logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const body = await readJsonBody(req)
      const workspaceRoot = resolveWorkspaceRoot(body.workspaceRoot)
      const date = typeof body.date === 'string' ? body.date : ''
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error('date 格式应为 YYYY-MM-DD')
      const config = body.config && typeof body.config === 'object' && !Array.isArray(body.config)
        ? body.config
        : {}
      const configJson = JSON.stringify(config)
      if (configJson.length > 3500) throw new Error('沙盒参数过大')
      const tab = ['theme', 'momentum', 'futures'].includes(body.tab) ? body.tab : 'theme'
      const result = await runResearchHubCli(workspaceRoot, [
        'sandbox', '--root', workspaceRoot, '--date', date, '--tab', tab, '--config-json', configJson,
        ...(body.dryRun === true ? ['--dryrun'] : []),
      ], logger, 120000, publicConfig(settings.get()).tushareToken)
      jsonResponse(res, 200, { ...result, workspaceRoot })
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubRefreshHandler(settings, logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const body = await readJsonBody(req)
      const workspaceRoot = resolveWorkspaceRoot(body.workspaceRoot)
      const target = body.target
      if (!['momentum', 'futures', 'ledger'].includes(target)) {
        throw new Error('refresh target 仅支持 momentum / futures / ledger')
      }
      const args = ['refresh', '--root', workspaceRoot, '--target', target]
      if (body.fetchRemote === true && body.dryRun !== true) args.push('--fetch-remote')
      if (body.dryRun === true) args.push('--dryrun')
      const result = await runResearchHubCli(
        workspaceRoot, args, logger, 120000, publicConfig(settings.get()).tushareToken,
      )
      jsonResponse(res, 200, { ...result, workspaceRoot })
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubLedgerHandler(logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const body = await readJsonBody(req)
      const workspaceRoot = resolveWorkspaceRoot(body.workspaceRoot)
      const action = body.action
      if (!['record_fill', 'void_fill', 'update_meta', 'clear_dryrun'].includes(action)) {
        throw new Error('ledger action 仅支持 record_fill / void_fill / update_meta / clear_dryrun')
      }
      let payload = body.payload && typeof body.payload === 'object' && !Array.isArray(body.payload)
        ? body.payload
        : Object.fromEntries(Object.entries(body).filter(([key]) => !['workspaceRoot', 'action', 'payload'].includes(key)))
      const payloadJson = JSON.stringify(payload)
      if (payloadJson.length > 3500) throw new Error('账本请求体过大')
      const result = await runResearchHubCli(workspaceRoot, [
        'ledger', '--root', workspaceRoot, '--action', action, '--payload-json', payloadJson,
        ...(body.dryRun === true ? ['--dryrun'] : []),
      ], logger, 45000)
      jsonResponse(res, 200, { ...result, workspaceRoot })
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubStageHandler(settings, logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const body = await readJsonBody(req)
      const workspaceRoot = resolveWorkspaceRoot(body.workspaceRoot)
      const date = typeof body.date === 'string' ? body.date : ''
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error('date 格式应为 YYYY-MM-DD')
      const stage = body.stage
      if (!['stage1', 'stage2', 'stage2_backfill'].includes(stage)) {
        throw new Error('stage 仅支持 stage1 / stage2 / stage2_backfill')
      }
      const args = stage === 'stage1'
        ? ['stage1', '--root', workspaceRoot, '--date', date]
        : stage === 'stage2'
          ? ['stage2', '--root', workspaceRoot, '--date', date]
          : ['stage2', '--root', workspaceRoot, '--date', date, '--backfill']
      if (body.dryRun === true) args.push('--dryrun')
      const result = await runResearchHubCli(
        workspaceRoot, args, logger, 150000, publicConfig(settings.get()).tushareToken,
      )
      jsonResponse(res, 200, { ...result, workspaceRoot })
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubImportLegacyHandler(settings, logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const body = await readJsonBody(req)
      const workspaceRoot = resolveWorkspaceRoot(body.workspaceRoot)
      const args = ['import-legacy', '--root', workspaceRoot]
      if (typeof body.date === 'string' && body.date) args.push('--date', body.date)
      const result = await runResearchHubCli(
        workspaceRoot, args, logger, 30000, publicConfig(settings.get()).tushareToken,
      )
      jsonResponse(res, 200, { ...result, workspaceRoot })
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubProbeHandler() {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (req.method !== 'POST') {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    try {
      const body = await readJsonBody(req)
      const paths = Array.isArray(body.paths) ? body.paths.slice(0, 100) : []
      const items = paths
        .filter((value) => typeof value === 'string' && isAbsolute(value))
        .map((value) => {
          let exists = false
          let isDirectory = false
          try {
            const st = statSync(value)
            exists = true
            isDirectory = st.isDirectory()
          } catch {}
          const has = (rel) => {
            if (!isDirectory) return false
            try { return statSync(join(value, rel)).isDirectory() } catch { return false }
          }
          return {
            path: value,
            exists,
            isDirectory,
            hasOutput: has('output'),
            hasThemeCatalyst: has('output/theme-catalyst'),
            hasQuotesStore: has('output/quotes-store'),
            hasPortfolio: has('output/portfolio'),
            hasResearchHub: has('output/research-hub'),
            hasMomentum: has('output/momentum'),
            hasFutures: has('output/futures-signal'),
            hasWatchlist: has('output/watchlist'),
          }
        })
      jsonResponse(res, 200, { items })
    } catch (error) {
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

export function createResearchHubScheduledSessionHandler(settings, scheduler, logger = console) {
  return async (req, res) => {
    if (!localRequestAllowed(req, res)) return
    if (!['GET', 'POST'].includes(req.method)) {
      jsonResponse(res, 405, { error: 'method not allowed' })
      return
    }
    if (!scheduler) {
      jsonResponse(res, 503, { error: 'Research Hub 调度器未挂载' })
      return
    }
    try {
      if (req.method === 'GET') {
        const workspaceRoot = hubWorkspaceFromRequest(req, null, settings)
        const url = new URL(req.url || '/', 'http://localhost')
        const date = url.searchParams.get('date') || null
        jsonResponse(res, 200, {
          task: scheduler.getPendingSessionTask(workspaceRoot),
          dispatch: scheduler.getDispatchState(workspaceRoot, date),
          dryRunPolicy: 'scheduled_tasks_always_formal',
        })
        return
      }
      const body = await readJsonBody(req)
      const workspaceRoot = resolveWorkspaceRoot(body.workspaceRoot)
      if (body.action === 'claim') {
        const result = await scheduler.claimScheduledSession(workspaceRoot, {
          stage: body.stage || null,
          tradeDate: body.tradeDate || null,
        })
        jsonResponse(res, 200, { ...result, dryRunPolicy: 'scheduled_tasks_always_formal' })
        return
      }
      if (body.action === 'report') {
        if (!body.tradeDate || !body.stage || !body.sessionId) {
          throw new Error('report 需要 tradeDate / stage / sessionId')
        }
        const dispatch = await scheduler.reportScheduledSession(
          workspaceRoot, body.tradeDate, body.stage, body.sessionId,
        )
        jsonResponse(res, 200, { ok: true, dispatch })
        return
      }
      if (body.action === 'release') {
        if (typeof scheduler.releaseScheduledSession !== 'function') {
          throw new Error('调度器不支持 release')
        }
        const result = await scheduler.releaseScheduledSession(workspaceRoot, {
          stage: body.stage || null,
          tradeDate: body.tradeDate || null,
        })
        jsonResponse(res, 200, {
          ...result,
          ok: true,
          task: scheduler.getPendingSessionTask(workspaceRoot),
          dryRunPolicy: 'scheduled_tasks_always_formal',
        })
        return
      }
      throw new Error('scheduled-session action 仅支持 claim / report / release')
    } catch (error) {
      logger.warn?.(`[research-hub] scheduled-session: ${error instanceof Error ? error.message : error}`)
      jsonResponse(res, 400, { error: error instanceof Error ? error.message : String(error) })
    }
  }
}

function mount(ctx, config = {}) {
  const logger = ctx.logger ?? console
  const base = publicConfig(config)
  let hostSettings = null
  try {
    hostSettings = ctx.settings?.register?.('advisor-agent', Config, {
      base,
      applies: 'live',
    }) ?? null
  } catch {}
  const settings = createPersistentSettingsScope(base, hostSettings, {
    configPath: process.env.ADVISOR_AGENT_CONFIG_PATH || defaultAdvisorConfigPath(),
  })
  let hubScheduler = null
  try {
    hubScheduler = createResearchHubScheduler({
      logger,
      pluginRoot: PLUGIN_ROOT,
      python: RESEARCH_HUB_PYTHON,
      getWorkspaceRoot: () => publicConfig(settings.get()).researchHubWorkspace,
      getTushareToken: () => publicConfig(settings.get()).tushareToken,
    })
    hubScheduler.start()
  } catch (error) {
    logger.error?.(`advisor-agent: Research Hub 定时器启动失败：${error instanceof Error ? error.message : error}`)
  }

  if (typeof ctx.inject === 'function') {
    // 在 webServer 语境下挂本地 /config 端点（进回环校验）。
    ctx.inject(['webServer'], (httpCtx) => {
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: CONFIG_ENDPOINT,
          handler: createConfigHandler(settings),
        }),
        'advisor-agent: local config endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: ASSET_ENDPOINT,
          handler: makeAssetHandler(ASSET_PATH, 'workspace-init/init_workspace.py'),
        }),
        'advisor-agent: workspace-init asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: WB_SCREEN_ENDPOINT,
          handler: makeAssetHandler(WB_SCREEN_PATH, 'workspace-init/w_bottom_screen.py'),
        }),
        'advisor-agent: w-bottom-screener asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: MOMENTUM_ENDPOINT,
          handler: makeAssetHandler(MOMENTUM_PATH, 'workspace-init/momentum_strategy.py'),
        }),
        'advisor-agent: momentum-rotation asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: ETF_ROTATION_ENDPOINT,
          handler: makeAssetHandler(ETF_ROTATION_PATH, 'workspace-init/etf_rotation_strategy.py'),
        }),
        'advisor-agent: etf-rotation asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: FUTURES_SIGNAL_ENDPOINT,
          handler: makeAssetHandler(FUTURES_SIGNAL_PATH, 'workspace-init/futures_signal.py'),
        }),
        'advisor-agent: futures-signal asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: MACRO_REGIME_ENDPOINT,
          handler: makeAssetHandler(MACRO_REGIME_PATH, 'workspace-init/macro_regime.py'),
        }),
        'advisor-agent: macro-regime asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: ETF_MAP_ENDPOINT,
          handler: makeAssetHandler(ETF_MAP_PATH, 'etf-rotation/etf-map.yaml', 'text/yaml; charset=utf-8'),
        }),
        'advisor-agent: etf-rotation map asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: TRANSCRIBE_ENDPOINT,
          handler: makeAssetHandler(TRANSCRIBE_PATH, 'workspace-init/transcribe_video.py'),
        }),
        'advisor-agent: bili-video-summary transcript asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: SETUP_RUNTIME_ENDPOINT,
          handler: makeAssetHandler(SETUP_RUNTIME_PATH, 'workspace-init/setup_runtime.py'),
        }),
        'advisor-agent: setup-runtime asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: WATCHLIST_ENDPOINT,
          handler: makeAssetHandler(WATCHLIST_PATH, 'workspace-init/manage_watchlist.py'),
        }),
        'advisor-agent: watchlist-manager asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: PROSPERITY_STATE_ENDPOINT,
          handler: makeAssetHandler(PROSPERITY_STATE_PATH, 'workspace-init/prosperity_state.py'),
        }),
        'advisor-agent: prosperity-picking asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: FETCH_QUOTES_ENDPOINT,
          handler: makeAssetHandler(FETCH_QUOTES_PATH, 'workspace-init/fetch_quotes.py'),
        }),
        'advisor-agent: fetch-quotes asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: FETCH_FORECAST_ENDPOINT,
          handler: makeAssetHandler(FETCH_FORECAST_PATH, 'workspace-init/fetch_forecast.py'),
        }),
        'advisor-agent: fetch-forecast asset endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: REPORT_READER_ENDPOINT,
          handler: makeAssetHandler(REPORT_READER_PATH, 'workspace-init/report_reader.py'),
        }),
        'advisor-agent: report-reading asset endpoint',
      )
      for (const [path, filePath, label] of FEISHEN_ASSETS) {
        httpCtx.effect(
          () => httpCtx.webServer.register({
            kind: 'exact',
            path,
            handler: makeAssetHandler(filePath, label, 'text/markdown; charset=utf-8'),
          }),
          `advisor-agent: ${label} asset endpoint`,
        )
      }
      for (const [path, filePath, label, contentType] of STOCK_VAL_ASSETS) {
        httpCtx.effect(
          () => httpCtx.webServer.register({
            kind: 'exact',
            path,
            handler: makeAssetHandler(filePath, label, contentType),
          }),
          `advisor-agent: ${label} asset endpoint`,
        )
      }
      // 预置端点：面板投递指令前把所需资产直接写进目标工作区 scripts/（主分发通道）。
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: PROVISION_ENDPOINT,
          handler: createProvisionHandler(logger),
        }),
        'advisor-agent: provision endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_STATE_ENDPOINT,
          handler: createResearchHubStateHandler(settings, hubScheduler, logger),
        }),
        'advisor-agent: research hub state endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_REPLAY_ENDPOINT,
          handler: createResearchHubReplayHandler(settings, logger),
        }),
        'advisor-agent: research hub replay endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_SANDBOX_ENDPOINT,
          handler: createResearchHubSandboxHandler(settings, logger),
        }),
        'advisor-agent: research hub sandbox endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_REFRESH_ENDPOINT,
          handler: createResearchHubRefreshHandler(settings, logger),
        }),
        'advisor-agent: research hub refresh endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_LEDGER_ENDPOINT,
          handler: createResearchHubLedgerHandler(logger),
        }),
        'advisor-agent: research hub ledger endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_STAGE_ENDPOINT,
          handler: createResearchHubStageHandler(settings, logger),
        }),
        'advisor-agent: research hub stage endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_IMPORT_LEGACY_ENDPOINT,
          handler: createResearchHubImportLegacyHandler(settings, logger),
        }),
        'advisor-agent: research hub import legacy endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_PROBE_ENDPOINT,
          handler: createResearchHubProbeHandler(),
        }),
        'advisor-agent: research hub workspace probe endpoint',
      )
      httpCtx.effect(
        () => httpCtx.webServer.register({
          kind: 'exact',
          path: RESEARCH_HUB_SCHEDULED_SESSION_ENDPOINT,
          handler: createResearchHubScheduledSessionHandler(settings, hubScheduler, logger),
        }),
        'advisor-agent: research hub scheduled session endpoint',
      )
    })
  } else {
    logger.warn?.('advisor-agent: no ctx.inject, config endpoint not mounted')
  }

  ctx.effect(() => () => { hubScheduler?.stop() })
}

export function apply(ctx, config = {}) {
  if (typeof ctx.inject === 'function') {
    ctx.inject(['settings'], (settingsCtx) => mount(settingsCtx, config))
    return
  }
  mount(ctx, config)
}
