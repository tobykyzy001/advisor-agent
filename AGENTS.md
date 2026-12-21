# AGENTS.md

> 本文档面向 **agent / AI 编码助手**：说明仓库定位、目录组织和不可违反的约定。给人看的完整说明见 [README.md](./README.md)；各技能的详细流程以对应 `SKILL.md` 为准。

## 仓库定位

面向 **A股/港股** 的投资顾问式智能体：投顾知识库 + 估值研究 + 选股信号 + 组合风控，另含情绪择时的研究型评估（不作为实盘策略）。

一个仓库、两重身份：

1. **Python 研究/估值量化核心**（`src/quantify`）：数据层 → 估值 → 选股信号 → 组合风控 → LLM 研报生成，可 CLI / 编程调用。
2. **DeepSeek Harness（DSH）第三方插件**（`src/index.js` + `lib/client.js` + `src/workspace-init/`）：把 `.agents/skills` 的投顾技能表单化，通过侧边栏「投研工具」运行「拉数据 → 分析 → 生成结论」流水线。

代码、配置、注释和提交信息均用**中文**。所有输出仅供研究参考，不构成投资建议。

## 快速上手

```bash
.venv/Scripts/python.exe -m quantify.cli research 600519 000333   # 跑一次研究
.venv/bin/python -m quantify.cli sentiment --start 2013-01-01     # 情绪择时研究（需 tushare token）
pytest                                                            # 单元测试
```

- 安装：`pip install -e ".[dev]"`；Python ≥ 3.11（仓库在 3.12 验证），虚拟环境为 `.venv`。
- 编程入口：`from quantify.agent.orchestrator import InvestAdvisor; InvestAdvisor().research([...])`。

## 目录结构

```text
config/settings.yaml        # 主配置
src/quantify/
  ├── config.py             # 配置加载
  ├── data/                 # schema / fetcher(akshare) / cache / tushare_client / sentiment_data
  ├── valuation/            # metrics / dcf / relative / core
  ├── knowledge/            # 投顾知识库：rules/*.yaml + 检索
  ├── analysis/             # 选股评分 / 信号 / 市场概览 / 情绪指标研究
  ├── portfolio/            # 配仓 / 风控
  ├── agent/                # LLM 抽象 / 编排 / 研报生成
  └── cli.py                # 命令行入口
src/workspace-init/         # 随插件分发的独立脚本真源
.agents/skills/             # 随仓库提交的方法、知识与技能说明
tests/                      # 单元测试
docs/                       # 研究结论与回测文档
output/                     # 全部运行时产物（gitignored，不提交）
```

`output/` 的主要归属：`reports` 研报、`sectors` 景气快照、`skill-state` 更新状态、`portfolio` 持仓、`videos` 视频转录、`copy-trade` 抄作业、`watchlist` 观察仓、`quotes-store` 共享行情、`w-bottom`/`momentum`/`etf-rotation`/`futures-signal` 各策略报告与状态、`macro-regime` 宏观风格诊断与状态、`prosperity` 景气跟踪、`research` 研报阅读、`futures-contracts`/`futures-index` 期货缓存、`sentiment` 情绪研究。特殊写入口见下文。

## 配置约定

- 优先级：环境变量 `QUANTIFY_*`（嵌套用 `__`）> `config/settings.yaml` > pydantic 默认值。
- 第三方密钥（无前缀）从 `.env` / 进程环境读取：`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`、`TUSHARE_TOKEN`，见 `.env.example`。
- 未配置 `LLM_API_KEY` 时，研报退回离线规则模式，仍可端到端运行。

## 数据源与研究入口

- **基础数据层**：默认 `provider: akshare`；网络不可用或未安装时回退内置示例数据的 `LocalProvider`，`provider: local` 强制离线。港股/财务字段扩展在 `data/fetcher.py` 的 `AkshareProvider`。
- **统一行情 CLI**：`src/workspace-init/fetch_quotes.py` 直连 tushare REST。刷库模式对 `output/quotes-store/` 增量幂等补数，按代码分流个股 `daily`、ETF/LOF `fund_daily`、指数 `index_daily`、港股 `hk_daily`；指数须带完整后缀。`--snapshot` 输出收盘、PE/PB、市值等估值字段。行情数据全程不经过 LLM 上下文。token 优先级：面板 `--token` > 环境变量 `TUSHARE_TOKEN` > 工作区 `.env`，均不入库。
- **实时叠加**：`--realtime auto/on/off` 默认 `auto`，免 token；北京时间 09:30–15:30 用腾讯（新浪兜底）为缺今日正式 K 线的标的补 `rt=1` 临时 K 线，快照同步叠加实时价并线性外推估值。裸写 `--realtime` 等效 `on`。休市、未开盘、停牌零成交不造数据，港股暂无实时源须如实列出；正式日线发布后下次刷库自动覆盖。策略检测到 `rt` 末根须标注「近收盘价时点，建议收盘后复核」。
- **机构一致预期 CLI**：`src/workspace-init/fetch_forecast.py` 直连同花顺 F10「盈利预测」，无需 token，输出净利润/EPS 年度汇总、机构明细及历史实际值与预测均值；`--mcap <总市值亿元>` 可追加前瞻 PE。表格按 caption/表头识别，解析不到如实报缺口；仅支持 A 股，港股明确报错。供 stock-valuation 及景气选股后的估值复用。
- **情绪择时研究**：`quantify sentiment` 以 510300 和 511880 为投资/现金腿，只用非 HS300 自身的全市场情绪做主信号，做 5 年滚动分位、事件研究和仓位回测，结果写 `output/sentiment/`。阈值是预注册观察值：未通过即记为「该口径无增量」，不得换区间或阈值重试；数据与权限缺口如实标注。
- **商品期货 CTA 回测**：`src/workspace-init/futures_backtest.py --fetch/--run/--sweep` 分别取数、回测、扫参。不得直接用「主力连续」计算收益：换月跳空是合约价差而非行情，必须通过 `fut_mapping` + 单合约 `fut_daily`，换月日取**新主力自身当日涨跌**并复权连乘。缓存写 `output/futures-contracts/`；新信号按 `SIGNAL_FUNCS` 注册表和 `(prices,highs,lows,rets,params)->list[int]` 签名接入。
- 联网取得的宏观/行业数据必须标注数据时点。

### 已验证的期货研究结论

详细数据、参数和来源见 `docs/futures_signals_single.md`、`docs/futures_signals_combo.md`、`docs/futures_carry_factor.md`、`docs/futures_universe_expansion.md`、`docs/futures_cta_kama.md`、`docs/futures_kama_deviation.md`、`docs/futures_commodity_index.md`，此处只保留避免重复踩坑的结论：

- **期限结构 Carry 因子**：零前视主力 vs 远月年化展期收益率 `clip(EMA20(Carry)/10%, -1, +1)` 单腿 2010–2026 夏普 1.01（IS 0.92 → OOS 1.09 零衰减，换手仅 5.7x，2011–2026 连续 16 年正收益），与短期趋势腿相关性仅 0.11–0.13；按实盘净额抵消口径，**两腿等风险**（`35% KAMA双线 + 65% Carry`）夏普达 **1.37**（OOS 1.26、换手 8.1x、17/17 全正年），两腿等权（50/50）夏普 1.32（OOS 1.19、Calmar 0.99），精简三腿 1.18，四维三周期 1.11；叠加 **20% 换手缓冲带**可在几乎不损夏普下砍掉 25%–30% 换手（周频每周五运行两腿仍有夏普 1.20 / OOS 1.03）。详见 `docs/futures_carry_factor.md`。

- **扩展品种池与短历史门禁**：阶段一严格零前视、真实主力换月复权、动态 60 根入池、3bps/边且换月双腿计费口径下，`standard/core2_rp` 2018–2026 夏普 1.216（core20 1.190）、最大回撤 5.02%，2023–2026 夏普 0.979（core20 0.600）；**阶段一 all_active58 实测**降至 0.877/0.491；正式 emerging16=实测15+LI、all_active59=实测58+AD，新增后不填回历史数字、只作前向观察。正式默认保留**预注册 standard 38 品种**，不得按单品种回测事后换成 34/32 池。`--min-bars` 默认 60，60–252 根剔除 Goulding/Baltas 权重并重归一，远期标 `新上市`；当日原始 Carry 缺失禁用陈旧 EMA，EC 等高波动品种必须严格波动率缩放。阶段二 34/32 品种敏感性只作前向观察，详见 `docs/futures_universe_expansion.md`。
- **KAMA 偏离度**：`(C−KAMA)/KAMA` 的收敛主要来自 KAMA 追上价格，而非价格回摆，因此是动量确认器而非反转信号。纯偏离反转、超偏平仓、等回踩再进均跑输基线；唯一略有增益的是趋势翻转日若新方向偏离 `z>1.5` 则暂持旧方向，但网格稳健性一般、提升很小。
- **指数编制**：文华商品是算术平均而非加权；南华是消费金额 2/3 + 成交金额 1/3，而非持仓量加权；BCOM 是流动性 2/3 + 产量 1/3；GSCI 没有「单商品 35% 上限」。未找到「同花顺商品指数」产品，其公开指数是股票行业指数。
- **归因与择时**：成分池和换月规则远比权重公式重要；板块归属须声明口径，产业分析用文华，风险归因可用价格联动。股票板块与商品板块总体弱联动，贵金属例外。中短周期趋势择时对商品指数本身有效，但用作多品种组合门控会降低分散度并损害收益；不要混用总品种数和同向品种数作权重分母。
- **表述边界**：长期收益必须绑定回测起点；价格指数不等于含展期收益的可投资全收益指数。南华、中证及其他数据源的覆盖范围与可用性见商品指数专项文档。

## 技能与运行边界

### 通用约定

- `.agents/skills/` 提交方法/知识；`output/` 保存易过期或含个人信息的运行时数据。除特别说明，`src/workspace-init/*.py` 是自包含纯标准库脚本真源，随插件分发，并由投研工具预置到目标工作区 `scripts/` 直接执行，不要求目标存在 `.agents/skills`。
- `output/watchlist/` 只能由 watchlist-manager 写；`output/quotes-store/` 只能由 fetch_quotes.py 刷库写，W 底/动量/ETF 轮动只读共用。其他工具需要观察仓留痕时，委托 `watchlist-manager set`，不得直接改清单。
- 读库策略默认直接计算，`--plan` 仅诊断；库内无数据或最后交易日距今超过 10 自然天时 fail-closed，提示先刷库。动量/ETF 前复权按行情库 `pct_chg` 复利连乘，旧六列库刷库自动回补，断链 fail-closed。
- 新增/调整技能时，同步梳理本文件清单、提交边界及相关 `SKILL.md` 的分工，避免职责重叠或漏记。

### 技能清单

| 技能 | 职责与特有约束 |
| --- | --- |
| `prosperity-analysis` | 行业景气度方法论；每次运行重写 `output/sectors/current-sectors.md`。 |
| `daily-update` | 按资产登记周期检查更新：运行 `python .agents/skills/daily-update/scripts/check_updates.py`，更新后 `--mark <id>` 回写；景气快照按季度。修改该技能用系统 Python，勿用需联网依赖。持仓复核由 portfolio-tracker 按各持仓 `cadence` 管理，不挂入知识资产清单。 |
| `stock-valuation` | 单一个股估值方法论，含 `fetch_snapshot.py` 与 `fetch_forecast.py`；前瞻 PE/PEG 使用机构一致预期。面板通过 `/provision` 预置方法到 `scripts/stock-valuation/`、脚本到 `scripts/`，属于工具调用、**不调用 skill**。 |
| `report-reading` | 本地文本或 http(s) 研报 → claims → 证据核查 → 采信账本 → 估值桥。算术矛盾或已披露实际值冲突属于证伪：能替代则 `overridden`，否则 `rejected`，作废主张不得进入估值；报告偏旧、一致预期偏离、增速异常只记 caveat，**不改数字，一致预期也不是证伪证据**。只基于采信预测估值，前瞻 PE 用总市值口径；默认 8–25 倍仅为显式观察假设，可用 `--pe-band` 覆盖。脚本为 `report_reader.py`；PDF 不解析、退出码 2。行情/一致预期必须经 `--snapshot-file`/`--consensus-file` 读取原样输出，抽取缺口用 `--claims`，产物写 `output/research/`。 |
| `portfolio-tracker` | 管理 `output/portfolio/` 持仓，按每条 `cadence` 复核投资类型、估值方式和估值价格；清单首次运行 `manage_holdings.py` 时从模板生成。 |
| `bili-video-summary` | B站音频下载与离线转录，真源 `transcribe_video.py`，产物和模型缓存放 `output/videos/`。依赖 yt-dlp + faster-whisper，提供 `--selfcheck`、`--models` 和幂等跳过；环境统一由 setup_runtime.py 准备。`.agents/skills/bili-video-summary/` 仅留方法及历史脚本，供无面板时备选。 |
| `copy-trade` | 抓取群作业 → 结构化消息 → 还原持仓路线 → 可选回测 → 结合行情判断是否值得跟。别名到标的的映射须人工确认后固化到 `output/copy-trade/alias-map.override.yaml`。 |
| `watchlist-manager` | `output/watchlist/` 唯一写入口：`list/add/set/rm/check`。支持搜索、`--where` 筛选和任意 `--param` 透传；add 自动规范代码、幂等并保留首加日期，set 供其他工具写英文参数（如 `PS`、`BS`、`MR`）。 |
| `workspace-init` | `init_workspace.py` 幂等生成工作区目录与模板；`setup_runtime.py` 建持久 `.venv`、安装第三方依赖。后者**只装依赖、不装 Python**：缺解释器时 `python_missing`/退出码 2，提示用户安装 CPython 3.11+；权限拒绝时退出码 3，只能用会话提权重跑原命令，禁止 `--target`、monkeypatch、换路径等绕过；半成品 `.venv` 下次自动补装。 |
| `feishen-trading-logic` | 非脚本型决策框架，按「市场环境 → 板块阶段 → 个股角色 → 量价触发 → 交易周期 → 成本仓位 → 条件动作」分析。面板预置规则卡到 `scripts/feishen-trading-logic/`，不调用 skill；证据优先取 `fetch_quotes.py --snapshot`，不足时只给候选观察。默认不写观察仓，留痕只能委托 watchlist-manager set。 |
| `macro-regime` | 宏观风格、流动性与估值分析仪表盘（自包含纯标准库真源 `macro_regime.py`）。整合全球风险与流动性（美债曲线/外盘波动趋势/DXY）、国内流动性与信用（SHIBOR/LPR/M1-M2/社融/PMI/PPI）、A股 5 年估值分位与真实 ERP（叠加东财中债 10Y）及跨资产风险偏好，输出四维透明打分与三档哑铃配比建议（进攻/均衡/防御），产物写 `output/macro-regime/`（`report_*.md` + `state.json`）。只负责大类攻防档位，不选行业与个股；无 `TUSHARE_TOKEN` 退出码 2，非核心源异常优雅降级并如实列缺口。 |
| `theme-catalyst` | A股题材记忆与 9:25 集合竞价联动引擎（核心 `src/quantify/theme_catalyst/` 零第三方依赖，基础注册表真源 `.agents/skills/theme-catalyst/themes_registry.json`，仓库根 `skills/theme-catalyst/` 为兼容软链）。只按 T-1 及以前数据计算记忆分、筹码冷却与时点黑名单；发布时间晚于当日 09:15 拦截，10cm 涨停锚点只作共识信号、不进入可买推荐；B 级催化仅观察。新热点可由工作区持久化 overlay `output/theme-catalyst/themes_registry.overlay.json` 动态入池，CLI `--overlay` 与基础注册表合并。已接入投研工具面板与 Research Hub（`output/research-hub/` 多策略只读聚合/账本/`_dryrun` 演练）；动量、ETF、期货预览恒 `--dry-run`，严禁写正式 `state.json`；实盘账本流水只追加与冲正不删行。 |

### 策略技能

- **w-bottom-screener**：读观察仓，刷库参数 `--min-bars 30 --full-days 90`，识别两相近低点的双底（允许横盘变体）+ 第二底后放量阳线，输出命中报告；真源 `w_bottom_screen.py`。
- **momentum-rotation**：**周频策略**（建议每周五 14:45–14:50 调仓，周中查看传 `--dry-run` 不写 `state.json`）；刷库参数 `--min-bars 121 --full-days 420`，同步维护 `_stock_basic.csv` 真实 `list_date`（缺失才回退库内跨度）；先做票池硬清洗（默认剔北交所 `.BJ`、ST、停牌、次新 <365 日、20 日均成交额 <3000 万），再算 mom20/mom120/mom60，经过 MA120 趋势、反追高、大盘状态过滤（大盘关默认 off，仅 `--market-guard true` 临时开启），按快慢双榜、老仓 buffer24、快8慢8补满16仓，并叠加 21 日组合波动率目标（默认纯股票腿 25%，**优先按本期新目标篮子估算**，约等价 70/30 总组合 18%，`min(1, 0.25/σ)` 连续缩放股票腿敞口）与流动性约束；周频复核老仓触发 MA120、28%/24% 反追高或 buffer24 规则均在当期移出，无独立价格止损；距上次调仓不足 5 自然日自动打印周频提醒，09:30–14:40 含 `rt=1` 的正式运行另打印盘中过早调仓提醒。真源 `momentum_strategy.py`，状态写 `output/momentum/state.json`；宽度与波控依据见 `docs/stock_momentum_joinquant.md`。
- **etf-rotation**：①pool-build 按 `references/etf-map.yaml` 和 `output/prosperity/state.yaml` 生成 `output/etf-rotation/pool.yaml`；无跟踪板块只生成常驻最小池并提示先 screen，pool 不存在时不得自建名单。面板经 `/provision` 预置两脚本，目录 `output/etf-rotation/etf-map.yaml` 缺失才初始化、不覆盖已有补录；聚宽 `.XSHG/.XSHE` 后缀在取数与读库时统一转为 tushare `.SH/.SZ`。②run 用 `--min-bars 45 --full-days 120`，计算 24 日加权对数回归斜率年化 × R²，过滤 R²<0.4、近3日单日跌幅>3.5%、得分不在 `(0,5)` 的品种，取前 K 等权（默认 K=4），老仓 buffer=`ceil(1.5K)`，空槽切 511880；退出只靠排名，QDII 入选须提示核溢价。真源 `etf_rotation_strategy.py`，状态写 `output/etf-rotation/state.json`；聚宽复现见 `docs/etf_rotation_joinquant.md` 与 v7 脚本。
- **prosperity-picking**：①screen 以 `output/prosperity/state.yaml` 为跟踪状态，`prosperity_state.py` 是唯一写入口；无板块则研究初始化 2–5 个，有则复核并支持 all/new/only 范围，剔除板块前须询问是否同步删除其 `PS=<板块id>` 观察仓标的。②pick 在无跟踪板块时拒绝请求；按板块清点相关 A 股（上限100、禁止全市场扫描，默认排除 688/689，可分板块并行 subagent、并发上限3，无工具则串行）。入池只看可核验的收入/支出/产业链证据，须写具体金额、数量或产能及传导关系；空泛合作、无区分力行业词、仅参股收益或纯贸易不算，盈利和机构覆盖不影响判定。快照仅核验 ST/停牌/流动性，**不做估值或估值排名**。用户确认后委托 watchlist-manager 写入全池并设置 `PS/PS_DATE`；既有标的转弱相关须询问、不自动删。报告写 `output/prosperity/report_*.md`。
- **futures-signal**：商品期货近/中/远期多空信号与混合投研工具（自包含纯标准库真源 `futures_signal.py`，面板经 `/provision` 预置到 `scripts/futures_signal.py`）。①客观量化底座：直连 tushare 用 `fut_mapping` + 单合约 `fut_daily` 增量刷库（缓存写 `output/futures-signal/cache/`，不覆盖 `output/futures-contracts/`），以 `--universe standard` 默认扫描**预注册 38 品种、七大板块**，另支持 `core20`（20）、`emerging`（16，含 LI）和 `all_active`（59）预设，显式 `--codes` 优先；`--min-bars 60` 起短史优雅降级，60–252 根剔除 Goulding/Baltas 权重并重归一、远期标 `新上市`，不足 60 根进缺口栏，当日原始 Carry 缺失禁止沿用陈旧 EMA。三周期展示（近期 `Donchian+KAMA` / 中期 `Goulding+Carry_EMA20` / 远期 `Baltas+3年分位`）与仓位引擎（默认 `core2_rp`，可选 `core2_eq/core3/full`）解耦；叠加单品种 15% 波动率目标、默认 10% 的 60 日零前视基础组合二阶波控（`--portfolio-vol-target`，0 关闭，上限 4x）与同步缩放的 20% Carver 换手缓冲带；`--seasonal-carry-filter` 默认 true，仅对 LH/C/JD/AP/PK/A/RM 禁用 Carry 入仓并保留展示，少量自定义品种未显式传组合目标时自动关闭二阶放大。另含 30 天交割换月预警、注册仓单快照与高波动风控提示。状态写 `output/futures-signal/state.json`（`--dry-run` 只读不写），无 token 或缓存过期默认 fail-closed（退出码 2）。②混合型复核：对重点共振或指定品种核查产能成本、库存基差、仓单催化与证伪条件；短史价格分位仅作上市以来赔率提示，所有分位绝不作为逆势抄底依据。

## 工程约定

- ruff：line-length=100、py311；`src` 布局 + setuptools 自动发现。
- 新增/修改代码、配置、注释、提交信息一律用中文；代码标识符、日志字段名和外部术语除外。
- 只改任务要求的文件，不夹带无关格式化或修复。
- 改完 Python 先跑 `.venv/Scripts/python.exe -m pytest`，全绿再交付。
- `output/`、`.venv/`、`.env`、`__pycache__/`、`.tmp/` 等运行时/本地产物不得 `git add` 或写入提交；tushare token、LLM key 等密钥绝不入库。
- 新增知识规则放 `src/quantify/knowledge/rules/*.yaml`；改动估值/风控/选股逻辑前，先读 `docs/prosperity_investing.md` 和对应知识规则。
