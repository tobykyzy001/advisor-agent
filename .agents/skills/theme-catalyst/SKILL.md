---
name: theme-catalyst
description: A股题材记忆股池维护、突发催化分级与早盘9:25集合竞价“10cm锚定-20cm/中军跟随”右侧信号引擎。当用户询问热点题材龙头映射、突发利好早盘上车筛选或题材事件驱动回测时触发。
---

# Theme Catalyst (题材记忆与竞价联动技能)

## 职责边界（严禁越界）
1. **Agent 职责（非结构化归因）**：
   - 解析新闻/公告的精确发布时间 `pub_time`（精确到分钟）、匹配对应题材 ID `theme_id`、评估催化等级 `catalyst_level`（`S` 底层范式/实测突破、`A` 大额集采/订单落地、`B` 常规会议预热），并提取公告排雷信号。
   - **禁止直接凭主观印象推荐买入刚爆炒退潮的老妖股**，所有标的选择必须交由 Python 引擎执行筹码冷却与竞价量价校验。
2. **Python 底座职责（确定性计算）**：
   - 调用 `python3 -m src.quantify.theme_catalyst.cli` 计算 Point-in-Time 妖股记忆分（指数衰减）、筹码冷却状态（`CooldownState`）以及 9:25 集合竞价截面联动打分。

## 时间戳防前视红线（Point-in-Time Rules）
- `T-1 15:00` 至 `T 09:15` 发布的催化 -> 绑定 `T 09:25` 集合竞价截面。
- `T 09:15` 之后发布的盘中/盘后催化 -> 严禁用于 `T 09:25` 竞价回测或信号生成，顺延至盘中异动或 `T+1 09:25`。
- 命中 `blacklist` 且 `invalidated_at <= decision_date` 的标的（如重组终止），引擎自动一票否决。

## 标准调用命令
```bash
python3 -m src.quantify.theme_catalyst.cli \
  --registry skills/theme-catalyst/themes_registry.json \
  --input-json /tmp/auction_payload.json
```

## 投研工具面板
- 在 DSH 侧边栏打开「投研工具」，选择「题材催化 · 竞价联动」。
- 可直接填写事件与 `histories_json` / `auctions_json`，也可在「已有 payload JSON 文件」中填写工作区内的快照文件路径（填写后优先直读该文件）。
- 面板会在投递前把纯标准库引擎包与注册表预置到目标工作区 `scripts/theme_catalyst/`，再按确定性指令调用 `python -m scripts.theme_catalyst.cli`，不依赖目标工作区存在本仓库源码。
