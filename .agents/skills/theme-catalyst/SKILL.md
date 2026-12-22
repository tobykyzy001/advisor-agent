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

## 动态题材记忆库（唯一活跃真源）
- 运行时不再读取或合并插件包内静态 `themes_registry.json`；工作区 `output/theme-catalyst/themes_registry.overlay.json` 是唯一活跃题材记忆真源。
- 结构：`{"version": "workspace-dynamic", "themes": { "<theme_id>": {"name": "...", "keywords": [...], "updated_at": "YYYY-MM-DD", "summary": "...", "members": [...], "blacklist": []}}}`。成员逐只含 `ts_code`、`name`、`tier`、`board_limit`、`purity`、`note`、`last_verified_at`、`active`（默认 true；`active:false` 的退潮老票不进入 `_active_members` 与竞价池）。
- 盘前检索窗口：T-1 15:00 至 T 09:15，覆盖隔夜新闻、公告与 08:00–09:00 卖方晨报/早间电报，`pub_time` 必须 <= T 09:15:00。新热点核验 3–8 只核心 A 股写入；命中已有题材必须复核成员近期辨识度与相关性，补入新晋龙头/20cm 先锋，将明显掉队旧成员标 `active:false` 并在 note 写明原因与日期。
- 09:00 盘前建池可从隔夜与晨报中并列筛选 1～3 个最强 S/A 级可核验题材写入 `plans/<date>.json` 的 `themes: [{event, theme_meta}, ...]`（每题材 3–6 只核心票，总池 6–15 只），同时兼容单题材 `{event, theme_meta}`。09:25:02 对每个题材独立判锚，绝不跨题材串用锚点，再按 `theme_summaries` 竞价赛马择强；同一股票跨题材时仅保留赛马更高题材的主归属并记 `also_in_themes`。
- 晚间排雷必须结构化：逐只核查公告，成员写 `risk_flag`（`clarification_deny`=明确澄清无相关业务/订单，引擎等同黑名单剔除；`cooling_warning`=T-1 晚风险提示/异动降温；正常 `null`），事件写 `cooling_notice_count`。当 `cooling_warning` 且集中降温数 >=3，高位老 10cm 龙头不进入右侧 picks。
- 买点四道防退潮关卡：`max_drawdown_since_peak` 保留见顶后最大过程回撤（避免 T-1 反抽掩盖套牢区）；见顶不足 22 日、换手未消化且阶段深跌后反抽至前高下方 0.92–1.01 的左肩区会被 `RESISTANCE_TRAP` 拦截。10cm 锁板/强高开锚点要求纯度 high/medium，弱封单或回补一字板稳健竞价量比 >30% 视为爆量漏单不确认。容量中军全部绿盘且大额竞价构成 Core Veto，前排不追高。Stage 2 同时产出 `holding_exits`（在途账本多头/投机持仓/昨日 picks 的 EXIT_NOW、WATCH_SEAL_OR_TRIM、HOLD_STRONG 体检）与 `intraday_discipline`，只预警不自动交易。
- 不得编造成员、业务关系或角色；能核验的热点先入池，证据不够的再列“证据不足暂未入池”。入池只是研究台账维护，不产生买点，最终路由仍只由 Python 引擎决定。

## 标准调用命令
```bash
python3 -m src.quantify.theme_catalyst.cli \
  --overlay output/theme-catalyst/themes_registry.overlay.json \
  --input-json /tmp/auction_payload.json
```

## 投研工具面板
- 在 DSH 侧边栏打开「投研工具」，选择「题材催化 · 竞价联动」。
- 普通使用只需确认交易日（默认北京时间今天，改成历史日期即可回测），可选填写关注/排除方向、新闻/公告/研报原文或链接。
- 面板不会要求用户先指定题材 ID 或手写历史/竞价 JSON：助手检索隔夜至盘前热点后，直接维护/换血唯一动态题材记忆库 overlay 或写入隔离 Dry-Run 计划，再确认题材与催化等级，收集可核验历史记忆和 9:25 竞价数据组装 payload。
- 「高级：已有完整竞价快照 JSON」仅用于已准备好 CLI payload 的场景；填写后直接运行该文件，忽略日期与检索字段。
- 面板会在投递前把纯标准库引擎包与注册表预置到目标工作区 `scripts/theme_catalyst/`，再按确定性指令调用 `python -m scripts.theme_catalyst.cli`，不依赖目标工作区存在本仓库源码。

## Research Hub 窗口与两阶段运行（Phase 1）
- 侧边栏 **Research Hub** 是独立主面板；题材催化 Tab 直接消费宿主输出的运行快照，不再等 09:25 后才让 agent 从零跑完整链路。
- 宿主定时：工作日 `09:00:00` 自动发起正式早盘盘前建池会话（恒非 Dry-Run）：Agent 检索隔夜至 09:00 晨报、换血动态题材库、写正式 `plans/TRADE_DATE.json` 并运行正式 `hub_cli stage1` 冻结 T-1 历史。计划已存在时可直接运行脚本。
- 工作日 `09:25:02` 先由纯 Python 运行正式 `stage2` 秒抓腾讯竞价并写 `auction_snapshot.json/result.json`，随后自动派发同会话追发任务，把锚点、picks、全池阈值诊断与排雷提示回推 09:00 早盘会话。`runs/<date>/session_dispatch.json` 以原子 claim 锁记录两阶段 sessionId，防多标签页重复派发。UI 的 Dry-Run 仅影响手工按钮，不影响定时任务。
- 盘前计划至少包含 `trade_date`、`event`（`theme_id/catalyst_level/pub_time/decision_time/summary`）、`theme_meta`（`name/members/blacklist`）、`macro_sentiment_quantile` 与可选 `config`。`pub_time` 仍须早于当日 09:15；新热点按上一节标准写入 overlay 后再固化到计划，不得在 Stage 2 临时换池。
- 引擎在 `NO_ANCHOR_CONSENSUS` 等分支补充 `candidate_diagnostics`：对非黑名单全池成员按综合分排序，逐只给出 `checks`（锚点、竞价数据、可买性、冷却、量能、舒适区）的实际值/阈值/通过状态和 `blocking_reasons`。这些只是诊断，`picks=[]` 的空仓结论不变。
- 面板「沙盒调参」用 `hub_cli sandbox --date ... --config-json ...` 只重算冻结快照副本，不覆盖基线；2026-12-21 后量子密码真实回放口径见 `docs/research_hub_phase1.md`。
