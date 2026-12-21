# Research Hub Phase 2 技术实现规约

> **定位**：在 Phase 1（窗口容器 + 亮暗双主题 + 题材催化两阶段定时与回放）已落地并通过单测的基础上，将顶栏其余三个一级 Tab——**「动量」**（观察仓个股周频双榜 + ETF 截面轮动双泳道）、**「期货CTA」**（预注册 38 品种三周期多空 + `core2_rp` 波控与换手缓冲带）、**「实盘账本」**（衔接 `portfolio-tracker` 持仓底账 + 跨策略不可变成交流水与策略归因）——按本仓库真实源码与单一写入口约定完整接通。
> **通用红线**：零第三方运行时依赖（`RESEARCH_HUB_PYTHON` 纯标准库可跑）；严格遵守 `AGENTS.md` 各目录唯一写入口；所有定时预览与面板沙盒重算严禁污染正式老仓状态文件（`state.json`）；无数据时明确展示缺口与初始化指引，绝不伪造净值曲线、虚构持仓或填充静默默认值；所有输出仅供研究参考，不构成投资建议。

---

## 1. 架构原则与不可违反的数据写入口边界

Phase 2 **不重写**现有策略算法，而是复用 `src/workspace-init/` 经过聚宽/历史实证对齐的纯标准库脚本真源，在其上补充**结构化 JSON 快照输出**与 **Research Hub 只读聚合/沙盒层**。

### 1.1 单一写入口契约（对齐 `AGENTS.md`）

| 运行时资产路径 | 唯一合法写入口 | Research Hub Phase 2 读写权限 | 硬性护栏 |
| :--- | :--- | :--- | :--- |
| `output/watchlist/watchlist.yaml` | `src/workspace-init/manage_watchlist.py` | **只读**（若 UI 提供「移入观察仓」快捷按钮，后端必须 `spawn` 调用 `manage_watchlist.py add` 委托写入） | 严禁另建 `stock_watchlist.json` 或直接改写 YAML |
| `output/quotes-store/*.csv` | `src/workspace-init/fetch_quotes.py` | 仅在用户点击「刷新行情并重算」或定时预览任务中调用 `fetch_quotes.py` 幂等刷库；计算层**只读** | 前复权链 `pct_chg` 缺失或过期超 10 自然日一律 `fail-closed` |
| `output/momentum/state.json` | `momentum_strategy.py`（正式周频调仓运行） | **只读作为「老仓基线（`current`）」** | Research Hub 后台定时与面板刷新**恒加 `--dry-run`**，快照另存至 `output/research-hub/momentum/`，绝不洗掉周频老仓粘性 |
| `output/etf-rotation/pool.yaml` | `etf-rotation` 技能 `pool-build` | **只读**（池缺失时 UI 明确提示先跑 `pool-build`，不得自造名单） | 聚宽 `.XSHG/.XSHE` 统一归一为 `.SH/.SZ` |
| `output/etf-rotation/state.json` | `etf_rotation_strategy.py`（正式调仓运行） | **只读作为「老仓基线（`current`）」** | Research Hub 刷新恒走 `--dry-run`，不覆写正式 `state.json` |
| `output/futures-signal/cache/*.json` | `src/workspace-init/futures_signal.py` | 定时/手动刷新调用 `futures_signal.py` 增量维护；沙盒调参恒传 `--no-fetch --dry-run` | 收益拼接严格走 `fut_mapping` + 单合约 `fut_daily`，禁用主力连续直算 |
| `output/futures-signal/state.json` | `futures_signal.py`（正式运行） | **只读作为「上期仓位缓冲基线（`prev_state`）」** | Research Hub 定时/手动预览恒传 `--dry-run --json <hub_snapshot>` |
| `output/portfolio/holdings.yaml` | `.agents/skills/portfolio-tracker/scripts/manage_holdings.py` | **只读导入**权益持仓底账、估值价格、`投资/投机` 类型与 `cadence` 到期状态 | Research Hub 纯标准库解析该 YAML（不强依赖 `PyYAML`），不直接篡改原文件 |
| `output/research-hub/**` | `quantify.theme_catalyst.hub_cli`（Phase 2 扩展为多模块 Hub CLI） | **读写**（存放各 Tab 每日只读快照、成交流水 `fills.jsonl` 与运行状态） | 全部通过 `atomic_write_json` 或追加写落盘，纳入 `output/` gitignore |

---

## 2. 现有策略脚本的最小向后兼容扩展

为避免前端或 Hub 解析 Markdown 报告（脆弱且易丢精度），对 `src/workspace-init/` 下两个脚本做**纯增量、100% 向后兼容**的 JSON 快照扩展（不改任何选股公式、排序优先级或原有 CLI 默认行为）：

### 2.1 `src/workspace-init/momentum_strategy.py`（观察仓个股周频双榜）

1. **扩展 `WatchItem` 元数据透传**：
   - `load_watchlist()` 在保留现有 `ts_code / name / market / note` 基础上，额外将条目中的 `added_at`、`source` 以及非固定工具透传参数（`extras: dict[str, str]`，如 `PS`、`PS_DATE`、`BS`、`BS_DATE`、`MR`）读入 `WatchItem`，不影响原有极简正则兼容性。
2. **新增 `--json <path>` 可选参数**：
   - 当传入 `--json` 时，在 `_run()` 完成计算后将完整结构化快照原子写入指定路径（不影响原有 stdout 摘要、`plan_*.md` 报告及 `--dry-run` 语义）。
   - JSON 快照须完整包含全池 `decisions`（调用现有 `Decision.to_dict()` 并补充 `ma20`、`ma60`、`in_current_holding`、`in_target`、`action_tag`、`remove_reason`、`watch_meta`），解决原先全池明细只进 Markdown 报告、不进 JSON 的缺口。

### 2.2 `src/workspace-init/etf_rotation_strategy.py`（ETF 截面动量轮动）

1. **新增 `--dry-run` 与 `--json <path>` 参数**：
   - `--dry-run` 与环境变量 `STRATEGY_ETF_ROTATION_DECISION_MODE=decision_runs` 等效（`write_state=False`），只读 `output/etf-rotation/state.json` 计算老仓 `buffer=ceil(1.5K)` 保留与调仓差额，不回写 `state.json`。
   - `--json <path>` 输出完整结构化快照：包含 `as_of`、`signal`、`coverage`、`rt_bar_count`、`params`（`k=4, buffer=6, win_slope=24, r2_min=0.4, loss_limit=0.965, defensive_code`）、`defensive`（`511880` 槽位数与权重）、`current_holdings`、`target_holdings`、`added`、`removed`（含具体剔除原因）、`held_qdii_warnings` 以及全池按得分排序的 `decisions`（每只含 `Decision.to_dict()` + `note` + `in_current` + `in_target` + `action_tag`）。

### 2.3 `src/workspace-init/futures_signal.py`（商品期货三周期多空）

- 该脚本**已原生具备** `--dry-run`、`--no-fetch`、`--json <path>`、`--universe`、`--profile`、`--rebalance-buffer`、`--portfolio-vol-target`、`--seasonal-carry-filter`。
- 仅需确认 `--json` 输出中额外附带 `skipped`（`[{"code": c, "reason": why}]`）与 `changes`（`diff_states` 文本数组）以及 `sector_summary`（七大板块多空计数、均值综合分、均值 `Carry_EMA20`），方便前端直接渲染板块概览条与缺口提示（保持原有 `state.json` 字段超集兼容）。

---

## 3. Research Hub 目录拓扑、错峰调度与后端接口

### 3.1 运行目录扩展（`<workspace>/output/research-hub/`）

```text
<workspace>/output/research-hub/
├── plans/YYYY-MM-DD.json                  # Phase 1 题材催化盘前计划
├── runs/YYYY-MM-DD/                       # Phase 1 题材催化两阶段产物（保持不变）
├── momentum/
│   ├── latest.json                        # 最新一次双轨动量聚合快照（含 stock_pool + etf_pool）
│   └── history/YYYY-MM-DD.json            # 按信号日归档的每日收盘快照
├── futures/
│   ├── latest.json                        # 最新一次期货三周期快照（含 38 品种 items + 板块汇总）
│   └── history/YYYY-MM-DD.json            # 按信号日归档的每日快照
└── ledger/
    ├── fills.jsonl                        # 追加写不可变成交流水（每行一条成交事件，带 sha256 链或唯一 fill_id）
    └── ledger_meta.json                   # 账户基准本金配置（如 equity_capital / futures_capital，仅用于仓位与净值桥折算）
```

内置离线回放夹具目录 `src/research-hub/replays/` 保持不变，新增多策略演示/测试夹具 `src/research-hub/replays/phase2_2026-12-21.json`（仅用于单测与工作区尚无 `output/` 运行产物时的显式 `builtin_replay` 预览，UI 顶栏必须醒目标注 `内置回放夹具` 徽章，与真实工作区数据严格区分）。

### 3.2 宿主错峰定时调度（`src/research-hub/scheduler.js` 扩展）

全部按 `Asia/Shanghai`（固定 `UTC+8`）工作日调度，各阶段独立互斥、独立超时、错过窗口不补跑，**绝不阻塞 `09:25:02` 竞价冲刺**：

| 任务键 (`jobKey`) | 触发时间（工作日） | 执行动作（纯 Python 子进程） | 状态保护与防前视说明 |
| :--- | :--- | :--- | :--- |
| `stage1` *(已有)* | `08:00:00` | `hub_cli stage1` | 冻结题材盘前计划与 `T-1` 历史 |
| `stage2` *(已有)* | `09:25:02` | `hub_cli stage2` | 纯 Python 抓腾讯竞价并跑确定性路由 |
| `momentum_intraday` *(新增)* | `14:45:00` | `hub_cli momentum-sync --mode preview` | 调 `fetch_quotes.py --realtime auto` 刷 `watchlist.yaml` 与 `pool.yaml`（若存在），再以 **`--dry-run`** 跑 `momentum_strategy.py` 与 `etf_rotation_strategy.py` 生成尾盘预览快照（标注 `rt=1` 临时 K 线与周五调仓窗口提示），**不改正式 `state.json`** |
| `daily_close_sync` *(新增)* | `17:35:00` | `hub_cli close-sync` | 收盘正式日线发布后：① `fetch_quotes.py --realtime off` 将 `rt=1` 升级为 Tushare 正式日线并重算动量收盘归档快照；② `futures_signal.py --dry-run --json` 增量刷新 38 品种单合约缓存与仓单日报并生成期货日终快照 |

> **Token 透传增强**：`src/index.js` 在拉起 `hub_cli`（含定时与 HTTP 路由）时，若插件设置 `publicConfig(settings.get()).tushareToken` 非空，将其注入子进程环境变量 `TUSHARE_TOKEN`（脚本侧仍保留 `CLI --token > env TUSHARE_TOKEN > 工作区 .env` 优先级，且严禁把 token 写入任何日志或快照 JSON）。

### 3.3 本地 HTTP 接口契约（`src/index.js`）

全部沿用 `localRequestAllowed(req, res)`（仅 `127.0.0.1 / ::1` 回环 + 同源校验）与 8KB 请求体上限：

1. `GET /plugins/advisor-agent/research-hub/state?workspaceRoot=...&date=YYYY-MM-DD`
   - 保持 Phase 1 返回字段完全兼容（`selected_date`、`available_dates`、`active`、`scheduler`），新增顶层聚合字段：
     - `momentum`: 双轨动量视图状态（优先读 `output/research-hub/momentum/`，若尚未生成但工作区已有 `output/momentum/state.json` 或 `output/etf-rotation/state.json` + `output/quotes-store/`，则只读离线现算一份快照返回，不写正式 `state.json`；若工作区均无数据，返回明确 `status: "empty"` 及缺口引导，并附 `replay_available: true`）。
     - `futures`: 期货 CTA 视图状态（优先读 `output/research-hub/futures/`，次选直接读取工作区已有的 `output/futures-signal/state.json` 装饰板块汇总返回；无数据时返回 `status: "empty"` 及刷库指引）。
     - `ledger`: 实盘账本聚合状态（只读合并 `output/portfolio/holdings.yaml` + `output/research-hub/ledger/fills.jsonl` + 本地行情库最新收盘价计算浮盈与策略归因）。
2. `POST /plugins/advisor-agent/research-hub/refresh`
   - 请求体：`{"workspaceRoot": "...", "target": "momentum" | "futures" | "ledger", "fetchRemote": true | false}`
   - `fetchRemote=false` 时仅基于本地已有 `quotes-store` / `futures-signal/cache` 重算只读快照（秒级离线）；`fetchRemote=true` 时先调增量刷库再以 `--dry-run` 生成最新 `latest.json`（子进程超时上限 120s）。
3. `POST /plugins/advisor-agent/research-hub/sandbox`
   - 扩展支持 `tab` 字段（默认 `"theme"` 保持 Phase 1 完全兼容）：
     - `tab: "theme"` → 原有 `EngineConfig` 沙盒重算；
     - `tab: "momentum"` → 在本地 `quotes-store` 上对 `stock`（可调 `max_positions`, `fast_top`, `slow_top`, `buffer_rank`, `ma_dev_max`, `rush_max`, `use_vol_target`, `vol_target`, `market_guard`）或 `etf`（可调 `k`, `buffer_ratio`, `r2_min`, `loss_limit`）做内存/临时只读重算，返回 `{sandbox: true, tab: "momentum", result}`，不落盘；
     - `tab: "futures"` → 调用 `futures_signal.py` 核心纯函数（`--no-fetch --dry-run`）对可调参数（`profile`: `core2_rp|core2_eq|core3|full`, `universe`, `vol_target`, `portfolio_vol_target`, `rebalance_buffer`, `seasonal_carry_filter`）即时重算，返回 `{sandbox: true, tab: "futures", result}`，不改基线。
4. `POST /plugins/advisor-agent/research-hub/ledger`
   - 请求体支持两类动作：
     - `action: "record_fill"`：人工确认录入一笔真实成交（校验必填字段：`trade_date`, `strategy_source`, `symbol`, `name`, `direction`, `action`, `price`, `quantity`, `multiplier`, `fee`, `signal_ref`, `note`），生成唯一 `fill_id` 与 `recorded_at` 追加写入 `output/research-hub/ledger/fills.jsonl`；
     - `action: "void_fill"`：不可变冲正（不物理删除历史行，追加一条 `void_of: <fill_id>` 冲正记录并注明原因，保证审计留痕不可篡改）；
     - `action: "update_meta"`：更新 `ledger_meta.json` 策略参考本金（用于权重与净值桥折算）。

---

## 4. 各策略 Tab 数据 Schema 与前端 UI 详细规范

前端继续以 `lib/research-hub-ui.js` 为**唯一真源**，复用现有 `PALETTES.dark / PALETTES.light`、顶栏亮暗切换、零折行通栏表格（`white-space: nowrap` + 外层 `overflow-x: auto`）与右侧覆盖式 `SandboxDrawer`，修改后通过 `node scripts/build_research_hub_client.mjs` 同步内嵌至 `lib/client.js`。

### 4.1 Tab 2：「动量」（观察仓个股周频双榜 + ETF 截面轮动双泳道）

#### 4.1.1 标准化聚合 JSON 结构（`momentum.active`）

```json
{
  "schema_version": 1,
  "as_of": "2026-12-21",
  "generated_at": "2026-12-21T14:45:08+08:00",
  "is_friday_window": false,
  "stock_momentum": {
    "status": "ok",
    "signal": "signal",
    "frequency_note": "周频策略（建议周五 14:45–14:50 调仓；当前为周中只读预览，未改写 state.json）",
    "prev_rebalance_date": "2026-12-18",
    "days_since_prev_rebalance": 3,
    "weekly_guard_triggered": true,
    "rt_bar_count": 42,
    "pool_size": 45,
    "coverage": 0.9778,
    "regime": "up",
    "regime_median_mom60": 0.0684,
    "market_guard_enabled": false,
    "vol_target": {
      "enabled": true,
      "target_vol": 0.25,
      "realized_vol": 0.278,
      "vol_scale": 0.8993,
      "vol_source": "本期目标组合（16 只）",
      "base_single_weight": 0.0625,
      "effective_single_weight": 0.0562,
      "equity_pct": 0.8993,
      "cash_pct": 0.1007
    },
    "clean_summary": {"bj": 0, "st": 0, "paused": 1, "sub_new": 1, "low_liquidity": 2},
    "diff": {
      "kept": ["002371.SZ"],
      "added": ["300308.SZ"],
      "removed": [
        {"ts_code": "600150.SH", "name": "中国船舶", "rank_fast": 31, "rank_slow": 27, "reason": "快榜第 31 / 慢榜第 27，均跌出前 24 名缓冲"}
      ]
    },
    "decisions": [
      {
        "ts_code": "300308.SZ",
        "name": "中际旭创",
        "watch_meta": {"added_at": "2026-10-18", "source": "prosperity-picking", "PS": "ai-compute", "BS": ""},
        "close": 156.40,
        "ma120": 128.50,
        "mom20": 0.1842,
        "mom120": 0.4620,
        "mom60": 0.2150,
        "dev_ma20": 0.1120,
        "rush5": 0.0840,
        "avg_amount20": 4850000000,
        "qualified": true,
        "rank_fast": 2,
        "rank_slow": 4,
        "in_current": false,
        "in_target": true,
        "target_weight": 0.0562,
        "action_tag": "NEW_ENTRY",
        "slot_source": "FAST_TOP8",
        "filter_reasons": []
      }
    ]
  },
  "etf_rotation": {
    "status": "ok",
    "signal": "signal",
    "prev_rebalance_date": "2026-11-10",
    "rt_bar_count": 18,
    "pool_size": 22,
    "coverage": 1.0,
    "k": 4,
    "buffer": 6,
    "equity_pct": 0.75,
    "defensive": {"ts_code": "511880.SH", "name": "银华日利货币ETF", "slots": 1, "weight": 0.25},
    "qdii_warnings": ["513100.SH（纳指ETF）实盘溢价需人工核验，>2% 建议暂缓"],
    "diff": {
      "kept": ["511090.SH"],
      "added": ["512480.SH", "159915.SZ"],
      "removed": []
    },
    "decisions": [
      {
        "ts_code": "512480.SH",
        "name": "半导体ETF",
        "rank": 1,
        "score": 1.482,
        "slope_ann": 1.723,
        "r2": 0.86,
        "min_day3": 0.986,
        "close": 1.184,
        "qdii": false,
        "qualified": true,
        "in_current": false,
        "in_target": true,
        "target_weight": 0.25,
        "action_tag": "NEW_ENTRY",
        "filter_reasons": []
      }
    ]
  }
}
```

#### 4.1.2 前端交互与零折行通栏布局

1. **子视图分段切换器（Sub-bar）**：
   - 左上角提供三个紧凑胶囊切换：`[ 双轨总览 ]` · `[ 观察仓个股 (周频 16 仓) ]` · `[ ETF 截面轮动 (K=4) ]`，右侧提供 `[ 本地重算 ]`、`[ 刷库并预览 (--dry-run) ]` 与顶栏联动的 `[ 沙盒调参 ]`。
   - 若快照包含 `rt_bar_count > 0`，展示琥珀色徽章 `盘中临时K线 (rt=1) · 建议收盘后复核`；若个股轨 `weekly_guard_triggered === true`，展示提示徽章 `距上次调仓 N 日 · 周中只读预览（不洗老仓）`。
2. **顶部指标卡（双卡并排）**：
   - **个股动量卡**：显示市场状态（池内 `mom60` 中位数上行/震荡/下行 + `market_guard` 开关状态）、目标仓位 `N / 16`、21 日实现年化波动率 `σ` 与 `vol_scale` 敞口缩放系数（单票有效权重 vs 基准 `6.25%`）、本期调仓摘要（保留老仓 / 新增 / 剔除只数）。
   - **ETF 轮动卡**：显示目标权益槽 `M / 4` + 防御货币槽 `511880` 份数与权重、老仓缓冲线 `前 6 名`、以及醒目的 `QDII 人工核溢价` 提示条（若有）。
3. **观察仓个股零折行诊断表（15 列）**：
   - 列顺序：`状态动作`（新增开仓 / 老仓保留 / 老仓剔除 / 候选观察 / 过滤拦截）| `代码` | `名称` | `观察仓来源/景气标签`（显示 `PS` 或 `source` + `added_at`）| `入选通道`（老仓Buffer24 / 快榜Top8 / 慢榜Top8 / 续扫 / —）| `快榜(mom20)` | `慢榜(mom120)` | `现价` | `MA120趋势关` | `偏离MA20(≤28%)` | `近5日(≤24%)` | `20日均额(≥3000万)` | `目标权重` | `过滤/剔除原因`。
   - 排序默认置顶 `老仓剔除(zero_out)`、`新增开仓`、`老仓保留`，随后按快慢榜综合名次排列，确保一眼扫清调仓动作与被反追高/破 `MA120` 拦截的原因。
4. **ETF 轮动零折行排位表（12 列）**：
   - 列顺序：`状态动作` | `排名` | `代码` | `名称` | `综合得分(0~5)` | `24日年化斜率` | `拟合度 R²(≥0.40)` | `近3日最弱单日(≥-3.5%)` | `现价` | `QDII标记` | `目标权重` | `过滤/轮出原因`。

---

### 4.2 Tab 3：「期货CTA」（38 品种三周期多空 + `core2_rp` 波控与缓冲带）

#### 4.2.1 数据直接对齐 `futures_signal.py` 输出

直接消费 `futures_signal.py` 的结构化 payload（无需发明新指标名），重点呈现**「三周期投研视角」与「实盘 `core2_rp` 仓位引擎」解耦**的核心设计：

1. **顶部三卡概览**：
   - **组合敞口与二阶波控卡**：显示仓位档位（默认 `core2_rp：35% KAMA双线 + 65% Carry_EMA20`）、60 日基础组合波动率与二阶缩放乘数（如 `目标 10.0% / 基础 7.8% → 1.28x`）、执行多头总敞口 `+X%` / 空头总敞口 `-Y%` / 净敞口。
   - **Carver 20% 换手缓冲带执行摘要卡**：用四色统计块展示今日 `需调仓（含转向）`、`换月移仓`、`缓冲带免动`、`首建/空仓观望` 品种数——交易员第一眼只看前两类即可完成当日盘后/盘前复核。
   - **风控预警卡**：集中展示 `30天临近交割/近5日已换月` 品种、`20日年化波动 ≥ 35%` 高波动风控品种（如集运欧线 `EC` 等）、以及生鲜跨作农副 `季节性禁 Carry` 生效状态。
2. **七大板块横截面温度条**：
   - 横向展示 `贵金属 / 有色 / 黑色 / 能化 / 新能源 / 农产品 / 航运` 各板块平均综合分、平均 `Carry(EMA20)` 及偏多/偏空品种计数，支持点击板块胶囊快速筛选下方总表。
3. **38 品种零折行三周期全景表（16 列）**：
   - 支持顶部快速筛选：`[ 全部 (38) ]` · `[ 今日需调仓/换月 ]` · `[ 三期共振强多/强空 ]` · `[ 趋势/Carry背离(*) ]`。
   - 列顺序：`调仓动作`（需调仓 / 换月移仓 / 缓冲带免动 / 空仓观望）| `品种代码` | `名称` | `板块` | `主力合约` | `现价(日涨跌)` | `近期(Donchian+KAMA)` | `中期(Goulding+Carry)`（背离标 `*`）| `远期(Baltas)` | `Carry_EMA20(期限结构)` | `近/远月配对` | `综合分` | `理论目标权%` | `缓冲后执行权%` | `3年价分位/20日波动` | `共振分桶与风控提醒`（含换月天数与注册仓单增减悬停提示）。

---

### 4.3 Tab 4：「实盘账本」（衔接 `portfolio-tracker` + 跨策略成交流水与归因）

遵循 Phase 1 占位说明中已确立的边界：**账本只承接已发生的真实持仓与人工确认成交，只读研究对账，不生成或发送任何券商/期货委托指令**。

1. **双源融合与零 PyYAML 依赖读取**：
   - **权益价值/投机底账（只读 `output/portfolio/holdings.yaml`）**：内置纯标准库轻量 YAML 解析器（兼容 `manage_holdings.py` 生成的 `holdings:` 列表与中文键名 `投资类型 / 估值方式 / 估值价格 / 现价 / 结论 / 更新时点 / cadence / last_update / 建仓价 / 数量 / 备注`；若环境装有 `PyYAML` 可优先调用，未装时纯标准库回退解析，绝不报错崩溃）。自动按 `current_period(cadence, today)` 计算 `DUE(该复核)` 状态，并叠加 `output/quotes-store/` 最新收盘价估算持仓市值、浮动盈亏与「现价 vs 估值价格」偏离度（当 `投资` 类持仓现价显著超越估值上限时高亮提示复核是否滑向 `投机` 纪律）。
   - **跨策略实盘成交流水（读写 `output/research-hub/ledger/fills.jsonl`）**：每条记录结构如下：
     ```json
     {
       "fill_id": "fill_20261221_093105_a1b2",
       "recorded_at": "2026-12-21T15:12:30+08:00",
       "trade_date": "2026-12-21",
       "strategy_source": "theme_catalyst",
       "asset_class": "A_STOCK",
       "symbol": "688489.SH",
       "name": "三未信安",
       "direction": "LONG",
       "action": "OPEN",
       "price": 41.20,
       "quantity": 500,
       "multiplier": 1,
       "fee": 5.0,
       "signal_ref": "2026-12-21:post_quantum_cryptography",
       "signal_ref_price": 40.98,
       "note": "早盘分歧回踩试错",
       "void_of": null
     }
     ```
   - `strategy_source` 枚举：`"theme_catalyst"` | `"stock_momentum"` | `"etf_rotation"` | `"futures_cta"` | `"manual_value"`；`direction` 支持 `"LONG" | "SHORT"`，`multiplier` 默认股票/ETF 为 `1`、期货填合约乘数，按移动平均成本法聚合当前净持仓、已实现盈亏（`realized_pnl`）、未实现浮盈（`unrealized_pnl`，取本地 `quotes-store` 或 `futures-signal/cache` 最新 `raw_close`）及相对 `signal_ref_price` 的执行滑点（bps）。
2. **UI 界面布局**：
   - **顶部四卡摘要**：`持仓总览与净浮盈`、`分策略盈亏归因（题材 / 个股动量 / ETF / 期货CTA）`、`portfolio-tracker 到期复核提醒（DUE 计数）`、`快速记一笔成交` 按钮（弹出紧凑侧边抽屉录入，并支持对错录流水一键「冲正作废」留痕）。
   - **子切换视图**：`[ 跨策略实盘持仓 & 归因 ]` · `[ portfolio-tracker 估值复核清单 ]` · `[ 成交流水审计日志 (不可变) ]`，全部保持零折行通栏表规范。

---

## 5. 代码改动清单与模块组织建议

为保持 `src/quantify/theme_catalyst/` 职责纯粹，建议按以下清晰结构组织新增代码（同时保持旧 `quantify.theme_catalyst.hub_cli` 入口完全兼容）：

1. **策略真源轻量扩展（`src/workspace-init/`）**：
   - `src/workspace-init/momentum_strategy.py`：`WatchItem` 透传 `added_at/source/extras` + 新增 `--json <path>`。
   - `src/workspace-init/etf_rotation_strategy.py`：新增 `--dry-run` + `--json <path>`。
   - `src/workspace-init/futures_signal.py`：`--json` 输出补齐 `skipped`、`changes`、`sector_summary`。
2. **Research Hub 多策略聚合与账本运行时（纯标准库）**：
   - 新建 `src/quantify/research_hub/`（或在 `src/quantify/theme_catalyst/` 同级新建并在 `hub_cli.py` 统一挂载子命令）：
     - `momentum_adapter.py`：编排双轨只读快照生成、读取既有 `output/momentum/state.json` 与 `output/etf-rotation/state.json`、以及内存沙盒重算；
     - `futures_adapter.py`：读取/刷新 `futures_signal.py` 快照与本地缓存沙盒重算；
     - `ledger_store.py`：纯标准库解析 `output/portfolio/holdings.yaml`（计算 `cadence` `DUE` 状态）+ `fills.jsonl` 追加写/冲正/移动均价持仓与策略归因聚合；
   - 扩展 `src/quantify/theme_catalyst/hub_cli.py`：在保留原有 `stage1 / stage2 / replay / sandbox / state` 五个子命令签名与返回契约不破坏的前提下，扩展 `state` 聚合字段、`sandbox --tab`、`momentum-sync`、`futures-sync`、`close-sync`、`ledger` 子命令。
3. **Node 宿主层与前端（`src/` & `lib/`）**：
   - `src/research-hub/scheduler.js`：在 `08:00:00` / `09:25:02` 之外增量注册 `14:45:00`（`momentum_intraday`）与 `17:35:00`（`daily_close_sync`）工作日定时器，独立互斥锁与超时。
   - `src/index.js`：新增 `/research-hub/refresh` 与 `/research-hub/ledger` 回环路由，扩展 `/research-hub/sandbox` 支持 `tab` 参数，并在 `runResearchHubCli` / `scheduler` 中透传 `settings.tushareToken`。
   - `package.json`：`"files"` 数组中补入 `".agents/skills/portfolio-tracker/references/holdings-template.yaml"`（确保分发环境下模板可达）。
   - `lib/research-hub-ui.js` → 运行 `node scripts/build_research_hub_client.mjs` 重新生成 `lib/client.js`。
4. **文档同步**：
   - 更新 `docs/research_hub_phase2.md`（或在本规约基础上补充实测截图与验收记录）及 `README.md` / `AGENTS.md` 中的 Research Hub 章节描述。

---

## 6. 单元测试与验收标准（Definition of Done）

交付前必须 100% 通过以下自动化校验，且不得破坏任何既有测试：

1. **原有测试零退化**：
   - `.venv/bin/python -m pytest tests/test_theme_catalyst.py tests/test_research_hub.py -q` 原有 13 个用例全部保持通过。
2. **新增 `tests/test_research_hub_phase2.py` 必测场景**：
   - **个股动量老仓保护测试**：构造含老仓的 `output/momentum/state.json` 与 `output/watchlist/watchlist.yaml`（带 `PS=ai-compute`、`added_at`）及模拟 `quotes-store` CSV；验证 `hub_cli momentum-sync --mode preview` 产出的 JSON 含全池 `decisions`、`watch_meta`、`vol_scale`、`buffer24` 保留/剔除原因，且**原 `output/momentum/state.json` 字节与 mtime 完全未变**。
   - **ETF 轮动快照与防御槽测试**：验证 `--dry-run --json` 准确输出 `24日加权回归 × R²` 全池排名、`511880` 防御槽补位与 `QDII` 核溢价警告，不改写 `output/etf-rotation/state.json`。
   - **期货 38 品种离线快照与沙盒切换测试**：在模拟单合约缓存上验证 `core2_rp` → `full`、`rebalance_buffer`（20% → 0%）、`seasonal_carry_filter`（`LH.DCE`/`C.DCE` Carry 禁入仓但保留展示）在沙盒重算下即时生效且基线文件哈希不变。
   - **实盘账本与 `portfolio-tracker` 零依赖兼容测试**：在不导入 `PyYAML`（`monkeypatch.setitem(sys.modules, "yaml", None)`）条件下，准确解析 `holdings.yaml` 中文键与 `DUE` 周期状态；验证 `fills.jsonl` 股票多头与期货空头（含 `multiplier`）开平仓盈亏、滑点计算，以及 `void_fill` 冲正后净持仓归零且原始审计行保留。
   - **回环 API 与调度时区测试**：验证 `/state`、`/refresh`、`/sandbox`（三策略 `tab`）、`/ledger` 路由及 `14:45:00` / `17:35:00` 上海时区工作日换算。
3. **前端语法与内嵌一致性校验**：
   - `node --check src/index.js`
   - `node --check src/research-hub/scheduler.js`
   - `node --check lib/research-hub-ui.js`
   - `node scripts/build_research_hub_client.mjs --check`
