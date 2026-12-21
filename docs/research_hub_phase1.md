# Research Hub Phase 1 实现说明

## 1. 目标与边界

Phase 1 把现有 `theme-catalyst` 从「09:25 收到日期后由 agent 从零检索、拼 payload、跑完整流程」升级为宿主内的可视化窗口，并把 08:00 与 09:25 的职责拆开：

- **09:00:00**：冻结盘前计划（题材、成员角色、事件时间戳、催化等级、参数）与 T-1 及以前的涨停记忆、换手、回撤、T-1 收盘/成交额。写不可变内容哈希。
- **09:25:02**：不再检索新闻、不再问 LLM、不再拼池，只读取冻结 Stage 1 的成员代码，用纯 Python 抓竞价截面并调用同一个确定性引擎。
- 盘后打开 Research Hub，读取运行目录即可复盘：阶段状态、锚点、`picks`、全池候选排序、每道阈值和原始竞价快照都在同一窗口里。

Phase 1 接通「题材催化」Tab；「动量」「期货CTA」「实盘账本」保留一级 Tab 与 Phase 2 接入位，不伪造曲线或账本数据。

## 2. 宿主挂载与时序

### 2.1 UI 槽位

`lib/client.js` 向 DSH 注册：

- `sidebar.panellist`：`id/key = research-hub`，标签 `Research Hub`，排在现有「投研工具」之前（`order: 99` 对 `100`）。
- `main`：`key = research-hub`，渲染 `ResearchHubPanel`。
- 原 `advisor-agent` 侧栏入口、技能表单与 `settings.plugin.item` 全部保留，互不替换。

DSH 的 `/plugins/advisor-agent/` 只伺服 `lib/client.js`，因此 UI 真源放在 `lib/research-hub-ui.js`，由无依赖构建脚本 `scripts/build_research_hub_client.mjs` 内嵌到 client bundle 的标记块：

```bash
node scripts/build_research_hub_client.mjs
node scripts/build_research_hub_client.mjs --check
```

### 2.2 定时器

`src/research-hub/scheduler.js` 在插件 `mount()` 时启动两个宿主进程内定时器，全部按 `Asia/Shanghai`（固定 UTC+8）换算；只在周一至周五设置触发点：

| 阶段 | 触发 | 宿主动作 | Python 动作 |
|---|---|---|---|
| Stage 1 | 交易日 09:00:00 | `spawn(python3, ['-m','quantify.theme_catalyst.hub_cli','stage1',...])` | 校验交易日；拉 T-1 及以前历史；写 `stage1.json`、`status.json` |
| Stage 2 | 交易日 09:25:02 | 同上，子命令 `stage2` | 校验 Stage 1 哈希与防穿越；抓腾讯实时盘口竞价；计算并写 `auction_snapshot.json`、`result.json`、`status.json` |

- 调度器只做时间与进程拉起，**选股和打分 100% 在纯 Python 内**；不依赖浏览器页面保持打开，也不依赖 LLM 服务在线。
- 单阶段互斥：上一轮未结束不会重复拉起；子进程超时终止并记入宿主 `lastRuns`。
- 宿主休眠或卡顿错过触发点超过 90 秒时跳过，不迟到补跑；Stage 2 的 Python 命令行另硬性限制只能在交易日 `09:25:02–09:26:57` 实时运行（`--ignore-time-guard` 仅用于真实请求盘口的联调）。
- 节假日：周末由 Node 排除；工作日节假日由 Stage 1 的 Tushare `trade_cal` 拒绝。
- 首次打开 Research Hub 自动把当前会话工作区写入 `researchHubWorkspace`；设置卡片可手动改。未绑定工作区时任务不写当前仓库目录，状态显示未执行。
- 可用环境变量 `RESEARCH_HUB_PYTHON` 指定解释器，默认 `python3`。运行时只依赖标准库，不需要 `pip install`。

## 3. 目录与接口

### 3.1 运行目录

```text
<workspace>/output/research-hub/
├── plans/YYYY-MM-DD.json          # 盘前计划：event/theme_meta/macro_sentiment_quantile/config
└── runs/YYYY-MM-DD/
    ├── stage1.json                # 冻结信封：payload + payload_sha256 + frozen_at
    ├── auction_snapshot.json      # 全部有效成员竞价截面 + 绑定 Stage 1 哈希 + 来源
    ├── result.json                # evaluate_auction_dispatch 原始结果
    ├── stage2.json                # 竞价/结果哈希清单
    └── status.json                # 两阶段状态灯、错误与基线哈希
```

`output/` 是运行时产物，不随仓库提交。仓库只保留真实回放夹具 `src/research-hub/replays/2026-12-21.json`。

### 3.2 本地 HTTP 接口

全部要求回环地址、同源；POST 体上限沿用 8KB。

- `GET /plugins/advisor-agent/research-hub/state?workspaceRoot=...&date=YYYY-MM-DD`
  读运行状态；有运行目录优先读文件，没有则只读计算内置夹具作为 `builtin_replay`。返回 `scheduler.next/lastRuns/workspaceBound` 与两阶段状态。
- `POST /plugins/advisor-agent/research-hub/replay` `{workspaceRoot,date}`
  只允许日期对应的内置夹具，调用 `hub_cli replay` 写回放基线；同日已有 `live` 基线时拒绝覆盖。
- `POST /plugins/advisor-agent/research-hub/sandbox` `{workspaceRoot,date,config}`
  调用 `hub_cli sandbox`，在冻结快照上覆盖 `EngineConfig` 重算，返回 `{sandbox:true,result}`，不写基线文件。

### 3.3 CLI

```bash
PYTHONPATH=src .venv/bin/python -m quantify.theme_catalyst.hub_cli stage1 --root . --date 2026-12-21
PYTHONPATH=src .venv/bin/python -m quantify.theme_catalyst.hub_cli stage2 --root . --date 2026-12-21
PYTHONPATH=src .venv/bin/python -m quantify.theme_catalyst.hub_cli replay --root . --fixture src/research-hub/replays/2026-12-21.json
PYTHONPATH=src .venv/bin/python -m quantify.theme_catalyst.hub_cli sandbox --root . --date 2026-12-21 --config-json '{"anchor_high_open_min":4.0,"anchor_auc_prev_ratio_min":0.01,"min_entry_auc_prev_ratio":0.01}'
PYTHONPATH=src .venv/bin/python -m quantify.theme_catalyst.hub_cli state --root .
```

## 4. 引擎输出结构：`candidate_diagnostics`

`evaluate_auction_dispatch()` 在 NO_ANCHOR_CONSENSUS 和锚点确认后的路由分支都返回全池诊断：

```json
{
  "candidate_diagnostics": [
    {
      "rank": 1,
      "ts_code": "002268.SZ",
      "name": "电科网安",
      "tier": "capacity_core",
      "board_limit": 10.0,
      "composite_score": 0.6554,
      "memory_score": 0.9937,
      "open_pct": 1.1244,
      "auc_to_prev_ratio": 0.0337,
      "score_components": {
        "memory_contribution": 0.4969,
        "liquidity_contribution": 0.0785,
        "purity_bonus": 0.08,
        "auction_volume_normalized": 0.2244
      },
      "checks": {
        "anchor_confirmed": {"label": "10cm 锚点共识", "passed": false, "actual": false, "threshold": "..."},
        "auction_data": {"label": "竞价截面", "passed": true, "actual": "已取得", "threshold": "..."},
        "buyable": {"label": "未近涨停可买", "passed": true, "actual": 1.1244, "threshold": "< 9.60%"},
        "cooled": {"label": "筹码冷却", "passed": true, "actual": "COOLED", "threshold": "..."},
        "auction_volume": {"label": "竞价量能", "passed": false, "actual": 0.0337, "threshold": ">= 0.05"},
        "open_in_comfort_range": {"label": "竞价舒适区", "passed": false, "actual": 1.1244, "threshold": "[1.80%, 6.20%]"}
      },
      "blocking_reasons": ["ANCHOR_CONFIRMED", "AUCTION_VOLUME", "OPEN_IN_COMFORT_RANGE"],
      "eligible_for_pick": false,
      "stock_filters_passed": false
    }
  ],
  "diagnostic_summary": {
    "pool_size": 4,
    "diagnosed": 4,
    "eligible_for_pick": 0,
    "stock_filters_passed": 0,
    "anchor_confirmed": false
  },
  "picks": []
}
```

关键点：

- 诊断覆盖全部非黑名单成员；缺竞价的成员也保留，`composite_score=null`、`auction_data.passed=false`，不会静默消失。
- 排序分仍按原角色权重（20cm：0.45 记忆 + 0.40 竞价量能归一 + purity；10cm：0.50 + 0.35 + purity），不引入新因子。它是「接近门槛程度」的统一解释分，不是买入概率。
- 每股六道检查全部保留实际值、门槛、通过/未通过/未评估；`blocking_reasons` 只列明确失败的检查，缺竞价另在 `auction_data` 体现。
- `picks` 仍只从「锚点确认 + 全部股票门槛通过」的候选中取前 3；NO_ANCHOR_CONSENSUS 仍 `picks=[]`、`anchors=[]`。原 `tests/test_theme_catalyst.py` 六个场景全部保持通过。

## 5. 2026-12-21 后量子密码真实回放

### 5.1 题材与盘前输入

- `theme_id=post_quantum_security`，题材名「后量子密码与抗量子迁移」，与真实工作区 `themes_registry.overlay.json` 对齐。
- 事件：沿用旧面板真实 payload：`pub_time=2026-12-19T01:04:06`、`decision_time=2026-12-21T09:25:00`、`catalyst_level=A`，早于 09:15 截止线。
- 四只成员：
  - 吉大正元 `003029.SZ`，`leader_10cm`，10cm 情绪龙头；
  - 格尔软件 `603232.SH`，`leader_10cm`，10cm 龙头；
  - 三未信安 `688489.SH`，`elastic_20cm`，20cm 弹性；
  - 电科网安 `002268.SZ`，`capacity_core`，容量中军。
- `macro_sentiment_quantile=0.55` 是冻结的研究情景输入（中性偏好），不是插件计算出的市场分位；A 级催化因此不触发 0.20 的冰点门控。`config` 留空表示使用 `EngineConfig` 默认值。
- 公开来源（也写入夹具 `provenance.sources`）：证券时报 2026-12-09《“抗量子密码”炒得火热 业绩兑现却还没“上桌”》、中国经营报 2026-12-21《三未信安20cm涨停！》、华西证券 2026-12-06/12-12 计算机行业周报、证券日报 2026-12-04《多只量子技术概念股大涨》。

### 5.2 数据口径

- **T-1 及以前历史**：Tushare `trade_cal`、`daily`、`daily_basic`，窗口截止 2026-12-18。涨停按 `pct_chg >= board_limit - 0.5`；窗口取最近 250 个交易日；若近 60 个交易日内有涨停，阶段顶只取最近一轮涨停波段（相邻涨停间隔 ≤10 交易日）起点以来的最高价；近 60 日无涨停才回退 250 日窗口最高价。回撤用 T-1 收盘/峰值；累计换手自峰值日起累加 `daily_basic.turnover_rate`（百分数）/100，换手缺失直接报错。
- **09:25 竞价历史回放**：收盘后请求东财 `trends2/get?ndays=1`，取目标日第一条 `09:30` 分时。实证 603232：首条成交量 12,913 手，09:31 单分钟增量 43,587 手，而 09:31 的 1 分钟 K 线成交量为 56,500 手（12,913+43,587），说明首条是单列的 09:25 竞价成交，后续分钟不重复包含。因此首条只作竞价价量额：`open_pct=(open/prev_close-1)*100`，`auction_amt=amount元/10000`（万元），`prev_day_amt=T-1 daily.amount千元/10`（万元）。
- **实时 09:25:02 Stage 2**：不请求历史分时，改读腾讯 `qt.gtimg.cn` 实时盘口字段 4/5/6/37/9/10/44；只有报价时间戳进入目标日 09:25 后才接受，昨收必须与冻结 T-1 昨收一致，否则重试/失败。`bid_lock_ratio` 用买一价×买一量×100/流通市值×100 计算。
- **bid lock 缺口**：历史分时不提供买一队列，四只候选也均非一字涨停锚点，夹具把 `bid_lock_ratio` 固化为 `0.0` 并在 `auction_snapshot.source` 明示来源缺口，没有补造。

### 5.3 真实回放结果

```text
action = ANCHOR_OK_NO_COMFORT_TARGET
anchors = 3（三未信安 elastic_20cm_leader；吉大正元/格尔软件 tier_resonance）
picks = []
池内 4 只全部诊断，eligible_for_pick = 0；电科网安量能门槛已通过
```

| 排名 | 标的 | 角色 | 综合分 | 记忆分 | 09:25 高开 | 竞价额/昨额 | 结论性阻塞 |
|---|---|---|---|---:|---:|---:|---|
| 1 | 电科网安 `002268.SZ` | 容量中军 | 0.7092 | 0.9937 | +1.12% | 稳健5.67% / 原始3.37% | 仅低于右侧舒适区 |
| 2 | 格尔软件 `603232.SH` | 10cm 龙头 | 0.6603 | 0.9948 | +4.59% | 稳健3.55% / 原始2.47% | 见顶仅5日筹码未冷却 / 自身稳健量能不足 |
| 3 | 三未信安 `688489.SH` | 20cm 弹性 | 0.6027 | 0.6960 | +14.47% | 稳健5.23% / 原始5.23% | 高开过热超出舒适区 |
| 4 | 吉大正元 `003029.SZ` | 10cm 龙头 | 0.5604 | 0.9859 | +5.20% | 稳健2.89% / 原始2.89% | 见顶仅5日筹码未冷却 / 自身稳健量能不足 |

三未信安 +14.47% 且稳健量比 5.23%，按 20cm 先锋独立领涨锚确认；吉大正元与格尔软件通过梯队协同共振锚确认。电科网安 17,930 万元竞价额相对稳健参考成交额 31.61 亿元（20 日中位数 17.56 亿元的 1.8 倍封顶）量比 5.67%，不再被 T-1 的 53.28 亿元天量错杀。但三未信安高开过热、格尔软件与吉大正元处套牢冷却区、电科网安高开 1.12% 未达中军右侧阈值，因此 `picks=[]`，仅确认共识、不追高。

沙盒示例：把 `anchor_high_open_min` 调到 4.0、`anchor_auc_prev_ratio_min` 与 `min_entry_auc_prev_ratio` 调到 0.01，并放宽 `min_cooldown_days` 与 10cm 舒适区后，格尔软件可成为锚点并进入跟随候选，基线文件哈希不变；该结论只用于参数敏感性观察。

## 6. 前端窗口

- **顶栏**：Research Hub 标识、回放日期选择、载入回放按钮、Stage 1 / Stage 2 状态灯（done/error/missed/pending + 时间）、亮/暗切换、沙盒调参按钮。
- **亮/暗主题**：两套完整调色板，状态存 `localStorage`；不依赖宿主配色切换。
- **四个一级 Tab**：题材催化、动量、期货CTA、实盘账本。后三者 Phase 2 占位并列出接入项。
- **题材催化**：动作横幅（如「无锚点共识 · 空仓观察」）、锚点/picks 双卡、全池诊断表、盘后复盘时间线、原始 JSON 折叠。
- **零折行通栏诊断表**：`table { white-space: nowrap }` + 外层横向滚动，14 列一次展开；单元格悬停显示阈值与实际值。
- **沙盒调参抽屉**：右侧覆盖式抽屉，9 个标量滑杆 + 2 个高开区间编辑器；「沙盒重算」只调 sandbox 接口，顶部明确「不改基线」，可「恢复基线」「退出沙盒」。
- **无数据状态**：明确显示尚无回放；首次打开只读读取内置 2026-12-21 夹具，点击「载入回放」后写入工作区运行目录并绑定后台工作区。

验收渲染（同一份 `lib/research-hub-ui.js` 真源，配合 2026-12-21 回放状态）：

![Research Hub 暗色主题](./assets/research_hub_phase1_dark.png)

![Research Hub 亮色主题](./assets/research_hub_phase1_light.png)

![Research Hub 沙盒调参抽屉](./assets/research_hub_phase1_drawer.png)

## 7. 测试与验收

```bash
.venv/bin/python -m pytest tests/test_theme_catalyst.py tests/test_research_hub.py -q
node --check src/index.js
node --check lib/research-hub-ui.js
node scripts/build_research_hub_client.mjs --check
```

新增覆盖：

- `tests/test_theme_catalyst.py`：NO_ANCHOR 下四股完整排序与六道阈值诊断、缺竞价成员保留；原六个场景不改断言继续通过。
- `tests/test_research_hub.py`：真实夹具回放四股、`NO_ANCHOR_CONSENSUS`/空 picks、Stage 1 篡改拒绝、竞价快照哈希错配拒绝、沙盒不改基线、未落盘时只读夹具状态。
- 宿主联调脚本验证 `/state`、`/replay`、`/sandbox` 三个路由与 09:00/09:25:02 上海时区换算。

## 8. Phase 1 未覆盖

- 动量、期货CTA、实盘账本真实数据接入和交互。
- 多交易日批量回放、节假日自动跳过后的补录 UI、历史 Stage 1 盘前计划自动生成（Phase 1 需研究/agent 在前一晚写好 `plans/YYYY-MM-DD.json`）。
- Windows 任务计划/launchd 级系统守护：当前定时器只在 DSH 宿主进程存活时有效，宿主未运行则状态灯标为 missed。
