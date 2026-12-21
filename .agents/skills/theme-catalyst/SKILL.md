---
name: theme-catalyst
description: A股题材记忆股池维护、突发催化分级与早盘9:25集合竞价“10cm锚定-20cm/中军跟随”右侧信号引擎。当用户询问热点题材龙头映射、突发利好早盘上车筛选或题材事件驱动回测时触发。
---

# Theme Catalyst (题材记忆与竞价联动技能)

## 职责边界（严禁越界）
1. **Agent 职责（非结构化归因）**：
   - 搜集并确认当前热点，解析新闻/公告的精确发布时间 `pub_time`（精确到分钟）、匹配对应题材 ID `theme_id`、评估催化等级 `catalyst_level`（`S` 底层范式/实测突破、`A` 大额集采/订单落地、`B` 常规会议预热），并提取公告排雷信号。
   - **维护题材记忆池**：热点不在基础注册表时，不能只标记“缺失题材”；按“新题材入池”规则核验关键词、核心成员与角色后写入工作区动态扩展注册表，再交由引擎评估。证据不足的才列为“证据不足暂未入池”。
   - **禁止直接凭主观印象推荐买入刚爆炒退潮的老妖股**，所有标的选择必须交由 Python 引擎执行筹码冷却与竞价量价校验。
2. **Python 底座职责（确定性计算）**：
   - 调用 `python3 -m src.quantify.theme_catalyst.cli` 计算 Point-in-Time 妖股记忆分（指数衰减）、筹码冷却状态（`CooldownState`）以及 9:25 集合竞价截面联动打分。

## 时间戳防前视红线（Point-in-Time Rules）
- `T-1 15:00` 至 `T 09:15` 发布的催化 -> 绑定 `T 09:25` 集合竞价截面。
- `T 09:15` 之后发布的盘中/盘后催化 -> 严禁用于 `T 09:25` 竞价回测或信号生成，顺延至盘中异动或 `T+1 09:25`。
- 命中 `blacklist` 且 `invalidated_at <= decision_date` 的标的（如重组终止），引擎自动一票否决。

## 新题材入池（动态扩展注册表）
- 基础种子：`scripts/theme_catalyst/themes_registry.json`（面板每次投递会覆盖，保持只读）；动态记忆池：`output/theme-catalyst/themes_registry.overlay.json`（工作区持久化，跨次运行保留）。
- overlay 与基础注册表结构一致：`{"version": "workspace-dynamic", "themes": { "<theme_id>": {"name": "...", "keywords": [...], "members": [...], "blacklist": []}}}`。CLI 的 `--overlay` 会合并两边题材，同名 `theme_id` 以 overlay 的完整定义为准；overlay 不存在时自动忽略。
- 入池标准：有独立且可核验的盘面热度/催化证据；`theme_id` 使用稳定 snake_case；`keywords` 3–8 个；`members` 为 2–8 只可核验 A 股，逐只给出 `ts_code`、`name`、`tier`（`leader_10cm` / `elastic_20cm` / `capacity_core`）、`board_limit`（实际 10.0 / 20.0）、`purity`（high/medium/low，拿不准保守填 low）、`note`（业务/订单/客户证据）。无正式失效证据时 `blacklist` 留空。
- 不得编造成员、业务关系或角色；能核验的热点先入池，证据不够的再列“证据不足暂未入池”。入池只是研究台账维护，不产生买点，最终路由仍只由 Python 引擎决定。

## 标准调用命令
```bash
python3 -m src.quantify.theme_catalyst.cli \
  --registry skills/theme-catalyst/themes_registry.json \
  --overlay output/theme-catalyst/themes_registry.overlay.json \
  --input-json /tmp/auction_payload.json
```

## 投研工具面板
- 在 DSH 侧边栏打开「投研工具」，选择「题材催化 · 竞价联动」。
- 普通使用只需确认交易日（默认北京时间今天，改成历史日期即可回测），可选填写关注/排除方向、新闻/公告/研报原文或链接。
- 面板不会要求用户先指定题材 ID 或手写历史/竞价 JSON：助手先检索公开热点与催化、核对精确发布时间、匹配基础注册表与 overlay；不在池中的新热点先按上述标准入池到 overlay，再确认题材与催化等级，收集可核验的历史记忆和 9:25 竞价数据并组装 payload。
- 「高级：已有完整竞价快照 JSON」仅用于已准备好 CLI payload 的场景；填写后直接运行该文件，忽略日期与检索字段。
- 面板会在投递前把纯标准库引擎包与注册表预置到目标工作区 `scripts/theme_catalyst/`，再按确定性指令调用 `python -m scripts.theme_catalyst.cli`，不依赖目标工作区存在本仓库源码。

## Research Hub 窗口与两阶段运行（Phase 1）
- 侧边栏 **Research Hub** 是独立主面板；题材催化 Tab 直接消费宿主输出的运行快照，不再等 09:25 后才让 agent 从零跑完整链路。
- 宿主定时：工作日 `08:00:00` 调 `python -m quantify.theme_catalyst.hub_cli stage1 --root WORKSPACE --date TRADE_DATE`，冻结 `output/research-hub/plans/TRADE_DATE.json`、T-1 及以前的日线/换手记忆、题材事件与参数哈希到 `runs/TRADE_DATE/stage1.json`。
- 工作日 `09:25:02` 调 `... stage2`：只读并校验同一日 Stage 1，纯 Python 从腾讯实时盘口抓开盘价、集合竞价成交额与买一封单，写入 `auction_snapshot.json`、`result.json`、`status.json`。错过窗口不补跑，Stage 1 缺失/被改或竞价不完整时 fail-closed。
- 盘前计划至少包含 `trade_date`、`event`（`theme_id/catalyst_level/pub_time/decision_time/summary`）、`theme_meta`（`name/members/blacklist`）、`macro_sentiment_quantile` 与可选 `config`。`pub_time` 仍须早于当日 09:15；新热点按上一节标准写入 overlay 后再固化到计划，不得在 Stage 2 临时换池。
- 引擎在 `NO_ANCHOR_CONSENSUS` 等分支补充 `candidate_diagnostics`：对非黑名单全池成员按综合分排序，逐只给出 `checks`（锚点、竞价数据、可买性、冷却、量能、舒适区）的实际值/阈值/通过状态和 `blocking_reasons`。这些只是诊断，`picks=[]` 的空仓结论不变。
- 面板「沙盒调参」用 `hub_cli sandbox --date ... --config-json ...` 只重算冻结快照副本，不覆盖基线；2026-12-21 后量子密码真实回放口径见 `docs/research_hub_phase1.md`。
