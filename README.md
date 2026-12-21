# advisor-agent

面向 **A股/港股** 的投资顾问式智能体（投顾知识库 + 估值研究 + 选股信号 + 组合风控）。偏 **研究/估值** 类，不做回测。

> ⚠️ 本项目输出仅供研究参考，不构成任何投资建议。

本仓库同时也是一个可开源的 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)（DSH）第三方插件，在 DSH Web GUI **侧边栏**提供常驻「投研工具」入口，以**表单化**方式调用投顾 skill —— 点击即运行「拉数据 → 分析 → LLM 分析」流水线，把命令行式的 skill 变成可点击、可输参数的图形交互页。

同时提供独立的 **Research Hub** 主面板：双阶段状态灯（08:00:00 冻结 / 09:25:02 纯 Python 抓竞价）、亮/暗主题、题材催化 / 动量 / 期货CTA / 实盘账本四个一级 Tab、全池零折行阈值诊断表与沙盒调参抽屉。Phase 1 已接通题材催化的两阶段运行时和 2026-12-21 后量子密码真实截面回放；Phase 2 接通双轨动量、38 品种期货 CTA、实盘账本、工作区选择、手动 Stage 1/2、旧面板产物导入与全局 Dry-Run 演练。

---

## 一、作为 DSH 插件使用（投研工具）

### 它解决什么问题

`.agents/skills` 里的 skill（个股估值、行业景气、持仓复盘、视频总结等）本质都是：

```
输入参数 → 拉取数据 → 按方法论分析 → LLM 生成结论
```

但它们当前是「给 LLM 读的 Markdown 方法论 + 散落的 Python 脚本」，只能靠 agent 对话或 CLI 触发。本插件把它们统一成 **参数 schema + 图形表单**：

- 每个 skill 声明一份参数 schema（输入类型 / 默认值）。
- 侧边栏「投研工具」入口点开，**按 schema 自动渲染表单**（文本框 / 下拉框）。
- 用户点「运行」，面板把参数拼成一条指令，通过 `session.prompt` 提交给 **DSH agent** 执行。
- 可**新开会话**投递（默认，强制新建一个会话——不复用当前工作区里已有的空白会话），也可**发到当前会话**（表单内临时切换）。
- agent 收到后执行：普通 skill 匹配对应 skill 跑方法论；`stock-valuation`/`feishen-trading-logic` 这类方法论资产型工具按面板预置到工作区的方法论文档执行（个股估值还连带预置 fetch_quotes.py / fetch_forecast.py / fetch_snapshot.py 三个取数脚本），不调用同名 skill；`workspace-init`/`w-bottom-screener` 这类自包含脚本型 skill 直接 python 运行面板已预置到 scripts/ 的脚本，结果回显在会话流里。

**关键点：没有实现新的 agent** —— 执行者就是 DSH 自己的 agent，面板只是「表单 + 一次 prompt 转发」。

### 安装

完全退出 DSH host 后执行：

```powershell
# 从 GitHub 安装（本仓库本身就是插件包）
pnpm exec dsh plugin --profile web add github:tobykyzy001/advisor-agent

# 或发布后从 npm 安装
pnpm exec dsh plugin --profile web add advisor-agent
```

> `--profile web` 只在 `dsh plugin` 子命令里必需；日常启动仍是 `pnpm exec dsh web`。

装完重启 DSH WebUI。入口：

```
左侧栏底部 → 投研工具
左侧栏底部 → Research Hub（可视化题材催化窗口）
设置 → 插件 → 投研工具（技能开关 / 默认投递目标）
```

### Research Hub（Phase 1）

- 宿主在进程内按 `Asia/Shanghai` 定时：交易日 `08:00:00` 拉起 `stage1` 冻结盘前计划与 T-1 历史；`09:25:02` 拉起 `stage2`，纯 Python 抓竞价并运行确定性引擎。错过窗口不迟到补跑，失败由状态灯与详情显示。
- 运行产物全部写目标工作区 `output/research-hub/runs/YYYY-MM-DD/`（`stage1.json` / `auction_snapshot.json` / `result.json` / `status.json`）。Stage 2 校验 Stage 1 哈希，竞价缺失或冻结快照被改会直接拒绝。
- 首次打开 Research Hub 会自动把当前工作区绑定到 `researchHubWorkspace`，可在设置卡片修改；绑定后即使页面未打开，定时任务也会写该工作区。
- `NO_ANCHOR_CONSENSUS` 仍输出池内全部候选的 `candidate_diagnostics`（排名、综合分、分项贡献、六道门槛实际值/阈值/通过状态），但不产生买点，`picks` 保持 `[]`。
- 回放联调：内置真实截面夹具 `src/research-hub/replays/2026-12-21.json`；面板点「载入回放」会写入回放基线，点「沙盒调参」只重算副本，不改基线。实现与数据口径见 [docs/research_hub_phase1.md](./docs/research_hub_phase1.md)。
- Phase 2：四个工作日定时任务（08:00 / 09:25:02 / 14:45 / 17:35）；动量与期货恒 `--dry-run`，账本只追加不可变流水；顶栏可切换目标工作区，Dry-Run 默认开启并把手动测试写入 `output/research-hub/_dryrun/`。完整实现、写入口与验收见 [docs/research_hub_phase2.md](./docs/research_hub_phase2.md)。

### 已接入 skill

| skill id | 面板名 | 参数 | 状态 |
|---|---|---|---|
| `stock-valuation` | 个股估值 | `symbol`（股票名或代码）、`market`（A/HK） | ✅ 首期 |
| `feishen-trading-logic` | 飞神交易逻辑 | `question`、`mode`、`symbols`、`theme`、`horizon`、`position_context` | ✅ |
| `copy-trade` | 抄作业分析 | `url`（作业链接）、`html`（本地文件，可选） | ✅ |
| `workspace-init` | 初始化工作区 | `target`（目标目录） | ✅ |
| `w-bottom-screener` | 观察仓 W底筛选 | `lookback`、`trough_tol`（可选） | ✅ |
| `momentum-rotation` | 中期动量排名 | `max_positions`、`top_n`、`market_guard`（可选） | ✅ |
| `prosperity-picking` | 景气板块选股 | `action`（screen 筛选/复核景气板块、pick 选出景气标的）、`scope`（范围：all 全量 / new 仅扫当前新热点 / only 仅指定板块，可选，默认 all）、`sectors`（范围=only 时指定板块 id 或中文名）、`focus`（关注点，可选）、`count`（每板块目标支数，可选，默认 10） | ✅ |
| `watchlist-manager` | 观察仓管理 | `action`（add/list/set/rm/check）、`code`（add/set/rm/check 必填）、`name`/`note`/`set_params`（可选）、`search`（list 搜索：关键字或 `--where KEY=VALUE`，可选） | ✅ |
| `report-reading` | 研报阅读 | `entry`（研报入口：本地 .txt/.md/.html 路径或 http(s) 链接；PDF 需先转文本） | ✅ |
| `bili-video-summary` | B站视频总结 | `video`（链接/BV号） | ✅ |
| `theme-catalyst` | 题材催化 · 竞价联动 | `date`（交易日，默认今天）、`focus`（关注/排除方向，可选）、`news`（新闻/公告/研报原文或链接，可选）、`data_file`（高级：已有完整竞价快照 JSON，可选）；题材与催化等级由助手检索热点后确认，不在基础注册表的新热点按可核验证据入池到工作区 `output/theme-catalyst/themes_registry.overlay.json` 后再参与引擎 | ✅ |

### 配置项

宿主侧配置（`cordis.patch.yml` 提供默认值，设置页可改）：

| 字段 | 含义 | 默认 |
|---|---|---|
| `enabled` | 总开关：关闭后侧边栏不显示入口 | `true` |
| `enabledSkills` | 启用的 skill id 列表 | 默认包含个股估值、研报阅读、抄作业、工作区初始化、W底筛选、动量/ETF 轮动、期货信号、宏观档位、题材催化竞价等（完整列表见 `src/index.js` 的 `DEFAULT_ENABLED_SKILLS`） |
| `defaultTarget` | 点「运行」默认投递目标：`new`(新开会话) / `current`(当前会话) | `new` |
| `tushareToken` | tushare pro token：配置后随工具指令以 `--token` 参数传给 fetch_quotes.py；留空回退环境变量 `TUSHARE_TOKEN` / 工作区 `.env`（token 会出现在指令文本中） | `""` |
| `researchHubWorkspace` | Research Hub 后台定时任务写入的工作区绝对路径；首次打开窗口自动绑定当前工作区 | `""` |

### 新增一个 skill

1. 在 `lib/client.js` 顶部的 **`ADVISOR_SKILLS`（技能注册表）** 加一条对象：`{ id, label, description, params }`。
2. （可选）在 `cordis.patch.yml` 的 `enabledSkills` 默认列表里补上该 id，让它默认启用。
3. 决定该 skill 的**执行方式**，按资产来源三选一：
   - **普通 skill**：确保目标 agent 侧本身能识别该 skill 并执行（复用 `.agents/skills/<skill-id>/` 的方法论）。走 `buildInstruction` 的通用分支 `请调用 skill「…」`。
   - **方法论资产型 skill**（如 `stock-valuation`、`feishen-trading-logic`）：方法论文档随插件包分发，面板投递指令前经宿主 `/provision` 端点预置到当前工作区 `scripts/<skill-id>/`（个股估值还连带预置要用到的取数脚本）；在 `buildInstruction` 里要求目标会话直接按预置文档执行，**不调用 skill**，因此可直接用于空白工程目录。
   - **自包含脚本型 skill**（如 `workspace-init`、`w-bottom-screener`、`bili-video-summary`）：脚本随插件 `src/` 分发，面板投递指令前经宿主 `/provision` 端点预置到当前工作区 `scripts/`；在 `buildInstruction` 里为它写**确定性指令分支**（直接 python 跑已预置脚本 → 汇报），不依赖目标工作区里存在 `.agents/skills` 或 quantify 包，指令里不出现任何下载 URL。其中 `workspace-init`/`w-bottom-screener`/`momentum-rotation` 是**纯标准库**脚本；`bili-video-summary` 依赖 `yt-dlp + faster-whisper`（联网下音频 + 离线转录），脚本内置依赖自检（`--selfcheck`）、模型缓存收拢到 `output/videos/models/`（`--models`）与幂等（已有文字稿跳过转录），非纯标准库但同样自包含分发、无需 skill。

> 注意：DSH 的 `/plugins/<id>/` 只伺服 `client.js` 一个 bundle，插件的其它静态文件**不会自动被伺服**。技能注册表必须内联在 `lib/client.js`，不能走运行时 fetch；自包含脚本则要**同时**（a）放进 `src/` 随包分发、（b）在 `src/index.js` 的 `/provision` 白名单登记目标相对路径、（c）在 `lib/client.js` 的 `provisionAssetsFor` 登记该技能所需资产、（d）在 `buildInstruction` 写直接运行的确定性指令。ETF 目录另行白名单登记为 `output/etf-rotation/etf-map.yaml`，只在目标文件缺失时写入，保留用户补录。面板投递前经 `/plugins/advisor-agent/provision`（POST，本地回环 + 同源校验）把所需资产直接写进目标工作区——这是主分发通道，不依赖会话 shell 的网络权限（DSH NEXT 桌面原生外壳下会话 shell 拿不到插件静态端点：dsh-app:// 协议外部 shell 不支持、HTTP 又被宿主浏览器访问门禁拦截）；静态下载端点（`makeAssetHandler` 那批）保留，仅供可直连宿主 HTTP 服务的场景（纯 web 部署 / 手动调试）。增加/调整技能只是改这几处，渲染 / 校验 / 指令拼装全部自动跟进。

### 技术要点

- 客户端 bundle 用 `window.__ModuleLoader__.load({ id, factory })` 注册，返回 `{ name, inject, apply(ctx) }`。
- 两个槽位：`sidebar.footer.action`（侧边栏入口）+ `settings.plugin.item`（设置卡片）。配置走宿主 `/plugins/advisor-agent/config` 端点（GET/PATCH，本地回环校验）。
- 投递：
  - 新开会话（强制新建）：自己解析目标工作区 id（当前会话所属 → 最近 → 第一个，`resolveNewSessionWorkspaceId`）→ `sessions.create({ workspaceId })` 显式新建 → `uiWorkspace.openSession(id)` 把主视图切过去（内部 retain + 写 selection，新会话的 `binding` 才可用）→ `sessions.binding(id).session.prompt(...)`。
    - **不能**走 `uiWorkspace.startSession()`：它内部是 `reuseOrCreateBlank`——同工作区已有空白会话就直接复用（侧边栏那行还没说过话的「新会话」就是空白会话），点了「新开会话」却看不到新会话、指令落进旧会话。宿主缺 `create`/`openSession` 时降级回 `startSession`（复用优先）。
  - 当前会话：`uiWorkspace.selection`（回退 `sessions.list.getSnapshot().current`）→ `sessions.binding(id).session.prompt(...)`。
- `ADVISOR_SKILLS` 是 schema 驱动的通用表单**单一数据源**；渲染、必填校验、`buildInstruction` 都由它驱动。

### 插件目录结构

```
（仓库根）
├── package.json           # 插件 manifest：dsh.client（客户端依赖）+ dsh.bundle.patch
├── cordis.patch.yml       # 宿主侧 patch：注册插件行及其配置
├── src/index.js           # 宿主侧入口（node）：配置 schema + /config 端点 + /provision 预置端点 + 静态资产端点
├── src/research-hub/      # Research Hub 宿主调度与真实回放夹具
├── src/quantify/theme_catalyst/  # 纯标准库题材催化引擎、两阶段运行时与数据适配
├── src/workspace-init/    # 自包含 Python 脚本（纯标准库，随包分发，面板经 /provision 预置到工作区 scripts/）
│   ├── init_workspace.py  #   工作区初始化脚手架
│   └── w_bottom_screen.py #   W底放量筛选（--plan 列清单 / --data 判形态出报告）
├── .agents/skills/feishen-trading-logic/
│      # 飞神交易逻辑 Markdown 资产（SKILL / 规则卡 / 别名字典；随插件分发，面板不依赖目标工程拥有 skill）
├── lib/client.js          # 客户端 bundle：技能注册表 + 通用表单引擎 + 投递 + 内嵌 Research Hub
└── lib/research-hub-ui.js # Research Hub UI 真源（经 scripts/build_research_hub_client.mjs 内嵌）
```

---

## 二、Python 研究与估值（量化核心）

### 核心能力

| 能力 | 模块 | 说明 |
|------|------|------|
| 市场分析 / 研报生成 | `agent/` | 基于结构化结果生成中文研报（可接 LLM） |
| 选股 / 信号发现 | `analysis/screener.py` | 多因子估值评分与买入/观望/卖出信号 |
| 组合管理与风控 | `portfolio/` | 建议仓位、单标的上限、现金缓冲、风控告警 |
| 投顾知识库 | `knowledge/` | YAML 规则（估值/风控/策略），可检索引用 |
| 估值方法 | `valuation/` | PE/PB/ROE/PEG、DDM、目标 PE、相对估值 |

### 环境

- Python ≥ 3.11（本仓库在 3.12 验证）
- 可选的行情数据源：`akshare`（免费）；研报生成：任意 OpenAI 兼容接口

### 快速开始

```bash
# 1. 安装（建议先建虚拟环境）
pip install -e ".[dev]"

# 2. 配置（可选）
#    cp .env.example .env      # 填入 LLM_API_KEY 后研报会由大模型生成
#    未配置 key 时自动使用离线规则模式，功能仍可端到端跑通

# 3. 跑通一次研究（离线也会用内置示例数据演示）
python -m quantify.cli research 600519 000333

# 3.1 情绪指标择时研究（需 tushare token；先跑 fetch_quotes 落库 510300/000300/511880）
python -m quantify.cli sentiment --start 2013-01-01

# 4. 以编程方式调用
python - <<'PY'
from quantify.agent.orchestrator import InvestAdvisor
r = InvestAdvisor().research(["600519"])
print(r.screen[0].signal, r.report_text)
PY
```

### 目录结构

```
advisor-agent/
├── config/settings.yaml        # 主配置（估值/风控/数据源参数）
├── src/quantify/
│   ├── config.py               # 配置加载（env > yaml > 默认值）
│   ├── data/                   # 数据层：schema / fetcher / cache
│   ├── valuation/              # 估值：metrics / DCF / 相对估值 / core 汇总
│   ├── knowledge/              # 投顾知识库：YAML 规则 + 检索
│   ├── analysis/               # 选股评分 / 信号 / 市场概览
│   ├── portfolio/              # 配仓 / 风控
│   ├── agent/                  # LLM 抽象 / 编排 / 研报生成
│   └── cli.py                  # 命令行入口
├── src/index.js + lib/client.js  # DSH 插件源码（见「一、DSH 插件」）
├── .agents/skills/             # skill 方法论（随仓库提交，方法不提交动态数据）
├── tests/                      # 单元测试
└── output/reports/             # 生成的研报（已 gitignore）
```

### 数据源说明

- `provider: akshare`（默认）：联网拉取实时行情；网络不可用或未安装时自动回退 `LocalProvider`（内置示例数据），保证离线可演示。
- `provider: local`：强制使用示例数据。
- 港股/更多财务字段可在 `data/fetcher.py` 的 `AkshareProvider` 中扩展映射。

### 测试

```bash
pytest
```

### 后续扩展方向

- 接入真实财务数据（ROE 趋势、EPS 历史）完善 DCF 与 PEG 计算
- 增加历史 PE/PB 分位、行业对标
- 组合级回撤/波动率监控与实时再平衡信号
- Agent 多工具调用（检索、计算、复核）

---

## 许可

[MIT](./LICENSE)
