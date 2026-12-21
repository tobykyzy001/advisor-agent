# Research Hub Phase 2 实现与验收

Phase 2 在 Phase 1 窗口上接通「动量」「期货CTA」「实盘账本」三个一级 Tab，并追加全局 Dry-Run 演练、工作区选择、手动 Stage 1/2、旧面板产物适配与冷却峰值口径修正。运行时仍为 100% Python 标准库。

## 1. 写入口与只读保护

| 资产 | Research Hub 行为 |
| --- | --- |
| `output/watchlist/watchlist.yaml` | 只读；不创建第二份观察仓 |
| `output/quotes-store/*.csv` | 仅用户关闭 Dry-Run 并点击「刷库并预览」时由 fetch_quotes.py 刷库；Dry-Run 不触碰 |
| `output/momentum/state.json` | 只作老仓基线只读；所有预览/沙盒 `--dry-run` |
| `output/etf-rotation/state.json` | 只作老仓基线只读；新增 `--dry-run`，恒不回写 |
| `output/futures-signal/state.json` | 只作上期缓冲基线只读；恒 `--dry-run` |
| `output/portfolio/holdings.yaml` | 只读；纯标准库解析，不改写 |
| `output/research-hub/**` | 唯一可写聚合区：`momentum/`、`futures/`、`ledger/`、`_dryrun/` |

策略脚本仅做向后兼容扩展：
- `momentum_strategy.py`：`WatchItem` 透传 `added_at/source/extras`（PS、BS 等），`--json` 输出全池 `decisions`（含 `watch_meta`、`ma20/ma60`、`in_current_holding/in_target`、`action_tag`、`slot_source`、`remove_reason`）、`vol_target`、`diff`。
- `etf_rotation_strategy.py`：新增 `--dry-run` / `--json`，输出全池 24 日加权斜率×R²、`defensive`（`511880.SH` 槽位/权重）、`held_qdii_warnings`、`removed` 原因与全池 `action_tag`。
- `futures_signal.py`：JSON/state 超集增加 `skipped`、`changes`、`sector_summary`（七大板块多空计数、均值综合分、均值 Carry_EMA20），策略算法不动。

## 2. 聚合运行时（`src/quantify/research_hub/`）

- `common.py`：纯标准库子进程运行器、原子写、token 只注环境变量。
- `momentum_adapter.py`：调用官方脚本 `--dry-run --json`，聚合 `momentum.latest.json` / `history/<as_of>.json`。个股参数 `--store`，ETF 参数 `--store-dir` 分别正确传递。ETF 池缺失只提示先跑 `pool-build`，不自造名单。
- `futures_adapter.py`：`--no-fetch --no-wsr --dry-run --json` 离线重算/沙盒；板块温度、敞口、缓冲计数、换月与高波动预警从真实 items 派生。沙盒可调 `profile`、`universe`、`vol_target`、`portfolio_vol_target`、`rebalance_buffer`、`seasonal_carry_filter`。
- `ledger_store.py`：内置 holdings YAML 标量解析器；PyYAML 被禁用时读中文键、`holdings:` 列表、`cadence`/`last_update` 并计算 `DUE(该复核)`。`fills.jsonl` 每条含唯一 `fill_id`、`prev_hash`、`record_hash`；冲正只追加 `void_of` 记录。移动平均成本计算股票多头与带 `multiplier` 的期货空头已实现/未实现盈亏、手续费与相对信号价滑点 bps。
- `state.py`：Phase 1 返回字段完全保留，新增 `momentum`、`futures`、`ledger`、`builtin_replay` 标记。

## 3. 宿主调度与接口

`src/research-hub/scheduler.js` 按 `Asia/Shanghai` 工作日独立调度四个任务，各自互斥、独立超时、错过不补跑：

| jobKey | 时间 | 动作 |
| --- | --- | --- |
| `stage1` | 08:00:00 | `hub_cli stage1` 冻结 |
| `stage2` | 09:25:02 | `hub_cli stage2` 抓实时腾讯竞价 |
| `momentum_intraday` | 14:45:00 | `hub_cli momentum-sync --mode preview --fetch-remote`，恒 `--dry-run` |
| `daily_close_sync` | 17:35:00 | `hub_cli close-sync --fetch-remote`：正式日线刷库、动量收盘快照、期货日终只读快照 |

插件配置非空的 `tushareToken` 只注入子进程 `TUSHARE_TOKEN`，不写日志与快照。

回环接口（127.0.0.1/::1 + 同源，8KB 上限）：
- `GET /research-hub/state`：Phase 1 兼容字段 + 三策略聚合 + scheduler；支持 `replay=1`（显式内置夹具）、`dryRun=1`（隔离账本/只读缓存）。
- `POST /research-hub/refresh`：`target=momentum|futures|ledger`；`fetchRemote` 仅在非 Dry-Run 生效。
- `POST /research-hub/sandbox`：`tab=theme|momentum|futures`，恒不写基线；`tab=momentum` 用 `track=stock|etf` 区分两条泳道。
- `POST /research-hub/ledger`：`record_fill / void_fill / update_meta / clear_dryrun`。
- `POST /research-hub/stage`：`stage1 / stage2 / stage2_backfill`，支持 `dryRun`。
- `POST /research-hub/import-legacy`：旧面板 payload + overlay 导入为基线。
- `POST /research-hub/probe-workspaces`：探测候选工作区是否有 `output/`、`output/theme-catalyst`、`quotes-store`、`portfolio`。

## 4. 交互闭环升级

### 4.1 全局 Dry-Run（默认首次开启，localStorage 持久化）

- 顶栏右侧琥珀色「🧪 Dry-Run：开」按钮；全站提示条：**演练模式：不改动任何正式基线、老仓 state.json、行情缓存与正式账本**。
- 手动 Stage 1/2：`hub_cli ... --dryrun`，计划优先 `_dryrun/plans`，运行产物写 `output/research-hub/_dryrun/stage_runtime/`，不覆盖正式 `runs/<date>/` 或 overlay；Agent 搜热点指令在演练下只读现有 overlay，计划写 `_dryrun/plans`，严禁写正式 overlay/state。
- 动量/期货手动刷新强制不调远端、只读本地缓存，隔离快照写 `_dryrun/momentum|futures/latest.json`，不写正式 latest。
- 账本读写 `_dryrun/ledger/fills.jsonl`、`_dryrun/ledger/ledger_meta.json`；「清空演练数据」只删除 `_dryrun/ledger`。
- 无论开关状态，五份历史真源（三份 state、holdings、watchlist）只读；`test_dryrun_isolates_all_writes_and_clears_ledger` 断言字节哈希零变化。

### 4.2 工作区选择与首次绑定

- 顶栏「目标工作区」下拉来自 `runtime.workspaces.list.getSnapshot().items`，显示名称与绝对路径；切换立即 `writeConfig({researchHubWorkspace:path})` 并重拉 `/state`。
- 首次无配置时：有活跃会话按其所属工作区；无活跃会话则调用 probe，优先有 `output/theme-catalyst`、`quotes-store`、`portfolio` 的工作区（如 `advisor` 或 `advisor-agent`），不再盲选列表第一个。

### 4.3 Stage 1 / Stage 2 手动双通道

- 「▶ 盘前准备 (Stage 1)」：直接对已有 `plans/<date>.json` 运行 `hub_cli stage1`。
- 「搜热点生成今日计划」：复用现有 `submitInstruction` 向绑定工作区投递题材催化检索指令，要求核验 09:15 前公开催化、更新/只读 overlay（由 Dry-Run 决定）、写 plan 并自动执行 `hub_cli stage1`（演练时带 `--dryrun --plan _dryrun/plans/...`）。
- 「⚡ 抓竞价 / 复盘回补 (Stage 2)」：实时腾讯窗口放宽为交易日 `09:25:00–09:29:59`；09:30 后或选择历史日自动改走 `stage2 --backfill`，调用 `fetch_eastmoney_history_first_sample()` 取东财分时首条 09:30 竞价承载行，结果状态 `mode="post_open_backfill"`，`bid_lock_ratio` 缺口语义固化 0.0 并写入来源说明。

### 4.4 旧面板产物与夹具对齐

- `output/research-hub/runs/<date>/result.json` 不存在但存在同日 `output/theme-catalyst/panel_payload.json` 时，`get_state` 合并基础注册表 + `themes_registry.overlay.json`，只读适配出 `mode="legacy_panel"`、`importable=true`，UI 显示提示条与「导入为当日基线」按钮；导入写正式 runs 后状态变 `legacy_import`。
- Phase 1 内置夹具已重建为真实 `post_quantum_security` 四只：吉大正元 `003029.SZ`（leader_10cm）、格尔软件 `603232.SH`（leader_10cm）、三未信安 `688489.SH`（elastic_20cm）、电科网安 `002268.SZ`（capacity_core）。盘前事件/竞价沿用真实工作区 payload；历史按新峰值口径重算。结果仍为 `NO_ANCHOR_CONSENSUS`，格尔软件与吉大正元同时被“见顶仅 5 日、累计换手不足 1.8x”的冷却门槛拦截。

### 4.5 冷却阶段顶口径

`build_memory_input()`：若 `limit_up_days_ago` 中存在 `<=60` 的涨停，按最近涨停向前合并（相邻间隔 ≤10 交易日）得到最近一轮涨停波段起点，只在该起点至 T-1 的最高价中取 `spike_peak`；近 60 日无涨停才回退 250 日窗口最高价。返回 `peak_scope=recent_60d_limit_up_wave|250d_fallback` 与 `wave_start_days_ago`。新增单测覆盖近期 4 连板 vs 年初旧高点、以及 250 日回退。

## 5. 验收截图

![动量双轨](./assets/research_hub_phase2_momentum.png)

![期货CTA](./assets/research_hub_phase2_futures.png)

![实盘账本](./assets/research_hub_phase2_ledger.png)

截图使用内置回放夹具与 Dry-Run 开启状态渲染；夹具为合成演示数据，顶栏有「内置回放夹具」徽章，与真实工作区数据区分。

## 6. 自动化验收

```bash
.venv/bin/python -m pytest
node --check src/index.js
node --check src/research-hub/scheduler.js
node --check lib/research-hub-ui.js
node scripts/build_research_hub_client.mjs --check
```

`tests/test_research_hub_phase2.py` 覆盖：老仓缓存的字节/ mtime 零篡改与 buffer24 原因；ETF 防御槽/QDII 警告；38 品种期货离线快照及 `core2_rp→full`、缓冲 20%→0%、季节性禁 Carry 切换且基线哈希不变；禁用 PyYAML 的账本解析/DUE、股票多头与期货空头乘数盈亏/滑点、冲正审计；Dry-Run 全写入隔离与清空；Phase 1/2 回环路由、14:45/17:35 上海时区；旧面板只读适配/导入/盘后回补；以及冷却峰值新口径。
