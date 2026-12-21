"""中期动量轮动策略：自包含单文件脚本（纯标准库，就位即跑，不依赖 quantify 包）。

这是「观察仓中期动量选股」的**唯一可执行真源**，随插件包分发，投研工具面板在投递
指令前经宿主 /provision 端点预置到目标工作区 scripts/ 供 agent 直接执行
（与 workspace-init/init_workspace.py、w_bottom_screen.py 同一分发模式）。

设计约束（与 w_bottom_screen.py 一致）：
- 纯标准库（dataclass / json / argparse / datetime / pathlib / re / statistics / os），零第三方依赖。
- 不依赖本仓库 quantify 包，可拷贝到任意工作区单独运行。
- 脚本本身**不取行情**：取数统一走 fetch_quotes.py（直连 tushare REST API，增量刷库）；
  本脚本只从本地 CSV 行情库读数计算。

────────────────────────────────────────────────────────────────────────────────
策略口径（长短期双榜 + 老仓粘性，详细见 .agents/skills/momentum-rotation/SKILL.md）
────────────────────────────────────────────────────────────────────────────────

动量：对每只股票算三档区间涨幅 mom = close[-1] / close[-1-N] - 1：
  mom20  = 20 交易日涨幅（短期强度，选股快榜）
  mom120 = 120 交易日涨幅（中期强度，选股慢榜）
  mom60  = 60 交易日涨幅（仅用于判断大盘状态，不参与选股排名）

复权口径（重要）：
  所有动量 / 均线 / 反追高指标一律基于**前复权收盘价**计算——除权除息（分红、
  送转、拆合股）造成的价格跳空不再扭曲 mom 与 MA。实现方式：行情库每行带
  pct_chg（tushare 日涨跌幅，除权日为除权口径），从最新一根往前复利连乘得到
  前复权序列：adj[i] = adj[i+1] / (1 + pct_chg[i+1] / 100)，锚定最新真实收盘价
  （adj[-1] = close[-1]，前复权价只用于算比值与均线，报告中的「现价」仍显示
  真实收盘价）。行情库缺 pct_chg 列或链路中断（任何一行缺值）→ 该标的
  fail-closed 剔除并提示先刷库，不拿不复权价凑合计算。

大盘状态（展示 + 可选的市场过滤器）：
  取池内全部股票 mom60 的「中位数」：
    中位数 ≥ +5%  → 上行    中位数 ≤ -5%  → 下行    之间 → 震荡
  默认关闭（--market-guard 默认 false）：下行状态下也照常选股出组合，
  大盘状态仍会照常计算并写进报告/状态，供人工判断风险；
  --market-guard true 开启冻结：下行时冻结新增、已有持仓原样保留。
  （默认值 2026-11-02 开→关：聚宽 v2.15 消融实测该关期望值 ≈ 0、
  方向微弱为负，见 docs/stock_momentum_joinquant.md 10.17）

选股顺序：
  第零步 票池硬清洗（对齐聚宽 v2.11/v2.15 build_universe，默认全开，CLI 可覆盖）：
     - 剔除北交所（.BJ/.BJSE 后缀，30cm 涨跌幅易污染动量极值）
     - 剔除 ST/*ST（观察仓名称含 ST）
     - 剔除停牌（末根成交量 ≤ 0 或末根日期落后于全池最新信号日）
     - 剔除次新（优先 _stock_basic.csv / _basic_all.csv 的真实 list_date；缺失才回退库内跨度 < 365 日）
     - 流动性下限（近 20 日日均估算成交额 close×vol×100 ≥ 3000 万元）
  第一步 过滤（清洗关 + 趋势关 + 反追高关 + 数据关全过才算「合格」）：
     - 趋势关：close ≥ MA120（收盘站在 120 日均线上方）
     - 反追高关：close 偏离 MA20 ≤ 28% 且 近 5 日涨幅 ≤ 24%
     - 数据关：过滤后无合格标的则按兜底规则处理
  第二步 双轨排名：对合格股票分别按 mom20 降序排快榜、按 mom120 降序排慢榜
     （同分按 ts_code 字典序，保证确定）。
  第三步 老仓优先（buffer24）：现有持仓只要在快榜或慢榜任一榜中仍居前 24，直接保留。
  第四步 补满 16 仓：老仓保留完未满 16 只，按「快榜前 8 → 慢榜前 8 → 快榜续扫 → 慢榜续扫」
     顺序补位，去重，直到凑满 max_positions=16 只（基准权重每只 1/16=6.25%）。
     （宽度 8→16 源自聚宽同引擎消融 v2.11 实测归因，见 docs/stock_momentum_joinquant.md
     10.13：宽度 8→16 贡献了 2022-2024 的分散收益，与哑铃并列回撤控制主力）
  第五步 兜底：无合格标的时——有老仓则继续持有老仓（参数 hold_on_empty=True，
     可改 False 切「全部退现金」），无老仓则空仓退出（100% 现金）。

波动率目标仓位管理（对齐聚宽 v2.11/v2.15，Barroso & Santa-Clara 2015）：
  - 默认开启（--use-vol-target true，纯股票腿目标年化波动 25%、窗口 21 个交易日，上限 1.0
    只降不加杠杆；纯股票腿 25% 折算到 70%/30% 红利哑铃总组合约等价聚宽回测口径 18%）。
  - 基于本地行情库计算组合近 21 日等权日收益的年化实现波动率 σ（优先用本期目标组合，
    仅目标组合为空时回退当前老仓），股票腿敞口缩放系数 vol_scale = min(1.0, 0.25 / σ)。
  - 实际单票权重 = (1 / max_positions) × vol_scale，其余仓位留存现金/货币基金；
    若外层采用 70%/30% 哑铃结构，本系数作用于 70% 股票腿本身。

持仓约束：
  - 节奏与频率：**周频策略**（建议每周五 14:45–14:50 调仓一次，与聚宽 run_weekly 一致）。
    若距上次 state.json 调仓不足 5 个自然日，报告与标准输出会打印周频防误调提醒；
    周中仅查看排名请传 --dry-run（或设 STRATEGY_MOMENTUM_DECISION_MODE=decision_runs），
    避免高频换手洗掉老仓。
  - 等权 + 波动缩放：单一标的权重 = (1 / max_positions) × vol_scale。
  - 退出机制：**周频复核、纯规则滚动，无独立价格止损**。每周调仓时老仓同样受硬过滤：
    close < MA120、偏离 MA20 > 28%、近 5 日涨幅 > 24%，或跌出快/慢榜前 buffer_rank（24）
    名缓冲，均在当期移出目标组合并生成 zero_out 清仓单；过滤阈值对应 A 股短期强反转保护。
  - 流动性：单票下单量 ≤ 信号日成交量 × max_trade_vol_ratio（默认 10%）。
  - 成交口径：信号日（T）收盘算信号，按 T 日收盘价成交；回滚开关见 --dry-run /
    STRATEGY_MOMENTUM_DECISION_MODE。

fail-closed（数据安全）：
  - 池内历史数据覆盖率 < coverage_min（默认 95%）→ 不出信号（no_signal）。
  - 某只股票历史不足 121 交易日（需算 mom120/MA120）→ 该只剔除并在报告标注。
  - 若过滤后一只合格标的都没有 → 按兜底规则退出现金（不留半仓凑合）。

一键回滚开关（环境变量 STRATEGY_MOMENTUM_DECISION_MODE=decision_runs）：
  这是「一键降级」开关：当需要只产出决策、不落状态时（如链路故障或仅做研究核对），
  设置 STRATEGY_MOMENTUM_DECISION_MODE=decision_runs 后，脚本跳过「回写持仓状态 state.json」
  这一步，只打印决策快照（排名/过滤/目标持仓的确定性结果），避免在不确定状态下
  写入会被下一轮当作「老仓」依据的状态（降级时输出带 [降级] 提示）。
────────────────────────────────────────────────────────────────────────────────

本地 CSV 行情库（与 w_bottom_screen.py 共享 output/quotes-store/，由 fetch_quotes.py 刷库写回）：
- 每只标的一份 CSV：output/quotes-store/<ts_code>.csv，列
  trade_date,open,high,low,close,vol,pct_chg（pct_chg 为前复权计算原料）；
  fetch_quotes.py 另写第 8 列 rt（--realtime 盘中临时K线标记，本脚本按列名
  读取自动忽略，末根 rt=1 时报告会标注「近收盘价时点」）。
- 判定前做数据门禁：库内无数据 / 最后交易日距今超过 10 个自然日 / pct_chg
  断链（缺列或缺值）的标的视为缺口，fail-closed 列出缺口并提示先跑
  fetch_quotes.py；历史根数由覆盖率机制兜底（不足 121 根的标的剔除并计入
  覆盖率，低于下限不出信号）。

两层式工作流（取数与计算分离，取数统一走 fetch_quotes.py）：
 1) python fetch_quotes.py --watchlist output/watchlist/watchlist.yaml --min-bars 121 --full-days 420
        —— 刷库：对照库内最后交易日增量补到最新（新票/不足 121 根的全量重取近 420 自然日），
        幂等合并写回 output/quotes-store/。
 2) python momentum_strategy.py --watchlist output/watchlist/watchlist.yaml \
        --state output/momentum/state.json
        —— 直接读库跑选股排名/过滤/调仓，产出组合信号与持仓（T 日收盘价成交），
        并回写持仓状态 state.json；报告落在 output/momentum/plan_<时间戳>.md。
        标准输出只打印摘要（大盘状态/目标持仓/调仓变动——含老仓被剔除的标的及原因）——
        「逐只动量与过滤」全池明细仅写入报告文件、不打印到标准输出
        （观察池几十上百只时逐只长表会占满会话上下文）。
  （--plan 仅作诊断：打印库内每只的根数/最后交易日/待补区间，不取数。）

已有持仓通过 `--state` 传入（上一轮信号输出会自动回写 state.json；首次运行无 state 则视为空仓）。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median, pstdev

#: 数据门禁：库内最后交易日距今超过该自然日数视为数据过期（覆盖周末与长假，与 w_bottom_screen.py 一致）
MAX_STALE_DAYS = 10

# ─────────────────────────────────────────────────────────────────────────
# 领域结构（标准库 dataclass，等价于 quantify.data.schema 的 Bar / Series）
# ─────────────────────────────────────────────────────────────────────────


@dataclass
class Bar:
    date: date
    close: float
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    volume: float = 0.0
    pct_chg: float | None = None   # 日涨跌幅（%，除权日为除权口径）；None=缺失（fail-closed）
    adj_close: float = 0.0  # 前复权收盘价（由 pct_chg 复利连乘回推，锚定最新真实收盘价）


@dataclass
class Series:
    symbol: str
    bars: list[Bar] = field(default_factory=list)
    adj_ok: bool = False  # 前复权链路是否完好（pct_chg 全程无缺失、无脏值）

    @property
    def closes(self) -> list[float]:
        return [b.close for b in self.bars]

    @property
    def adj_closes(self) -> list[float]:
        return [b.adj_close for b in self.bars]


@dataclass
class StrategyParams:
    """策略全部可调参数（默认值对应「中期动量」口径）。"""

    win_short: int = 20            # mom20 窗口（短期强度，1 个月）
    win_mid: int = 120             # mom120 窗口（中期强度，半年）
    win_market: int = 60           # mom60 窗口（仅大盘状态，1 个季度）
    ma_trend: int = 120            # 趋势关均线（MA120）
    ma_short: int = 20             # 反追高关均线（MA20）
    ma_dev_max: float = 0.28       # 反追高：现价偏离 MA20 上限 28%
    rush_max: float = 0.24         # 反追高：近 5 日涨幅上限 24%
    rush_window: int = 5           # 反追高：近 N 日
    market_up: float = 0.05        # 大盘上行阈值（mom60 中位数 ≥ +5%）
    market_down: float = -0.05     # 大盘下行阈值（mom60 中位数 ≤ -5%）
    buffer_rank: int = 24          # 老仓粘性：快/慢任一榜前 24 保留（=1.5N 随宽度联动）
    max_positions: int = 16        # 最大持仓数（等权；2026-11-02 起 8→16，
                                   # 聚宽同引擎消融 v2.11 实测：宽度 16 贡献分散收益，
                                   # 回撤 65.54%→22.57% 的归因件之一，见
                                   # docs/stock_momentum_joinquant.md 10.13）
    fast_top: int = 8              # 补仓：快榜前 N（=max_positions/2）
    slow_top: int = 8              # 补仓：慢榜前 N（=max_positions/2）
    max_trade_vol_ratio: float = 0.10  # 流动性：单票下单量 ≤ 信号日成交量 × 10%
    coverage_min: float = 0.95     # 覆盖率下限（低于则 fail-closed 不出信号）
    history_min: int = 121         # 每只股票最低历史交易日（mom120+1 可用）
    hold_on_empty: bool = True     # 兜底：无合格标的时是否继续持有老仓（False=全退现金）
    market_guard: bool = False     # 大盘状态关开关：默认关（v2.15 实测期望值≈0、
                                   # 方向微弱为负）；True 时下行冻结新增、老仓原样保留
    # ── 票池硬清洗（对齐聚宽 v2.11/v2.15 build_universe） ────────────────
    exclude_bj: bool = True        # 剔除北交所（.BJ/.BJSE，30cm 涨跌幅污染动量极值）
    exclude_st: bool = True        # 剔除 ST/*ST（按观察仓名称含 ST 识别）
    exclude_paused: bool = True    # 剔除停牌（末根零成交或末根日期落后于信号日）
    min_list_days: int = 365       # 次新门槛：真实上市天数优先，缺失回退库内跨度（0=关闭）
    min_avg_amount: float = 3e7    # 流动性门槛：近 20 日均估算成交额下限（元，默认 3000 万；0=关闭）
    # ── 波动率目标仓位（对齐聚宽 v2.11/v2.15 SKILL_VOL_TARGET_DEF） ──────
    use_vol_target: bool = True    # 21 日实现波动率目标刹车（False 关闭）
    vol_target: float = 0.25       # 纯股票腿目标年化波动（默认 25%，≈70/30总仓18%；0 关闭）
    vol_win: int = 21              # 实现波动估计窗口（交易日，默认 21≈1 个月）
    vol_cap: float = 1.0           # 敞口缩放上限（1.0=只降不加杠杆）
    # ── 周频防误调提醒 ───────────────────────────────────────────────────
    rebalance_min_days: int = 5    # 距上次 state.json 调仓少于该自然日数时提示（0=关闭）


@dataclass
class WatchItem:
    ts_code: str
    name: str = ""
    market: str = "A"
    note: str = ""
    added_at: str = ""
    source: str = ""
    extras: dict[str, str] = field(default_factory=dict)

    def watch_meta(self) -> dict:
        meta = {
            "note": self.note,
            "market": self.market,
            "name": self.name,
            "added_at": self.added_at,
            "source": self.source,
        }
        meta.update(self.extras)
        return meta


@dataclass
class Decision:
    """单只股票的动量决策中间结构。"""

    ts_code: str
    name: str = ""
    mom20: float = 0.0
    mom120: float = 0.0
    mom60: float = 0.0
    ma20: float = 0.0
    ma60: float = 0.0
    ma120: float = 0.0
    close: float = 0.0
    dev_ma20: float = 0.0      # 现价 / MA20 - 1
    rush5: float = 0.0         # 近 5 日涨幅
    volume: float = 0.0        # 信号日成交量（流动性约束用，单位：手）
    avg_amount20: float = 0.0  # 近 20 日均估算成交额（元，close × vol × 100）
    list_span_days: int = 0    # 真实上市天数优先；无基础表时回退库内首末根自然日跨度
    is_paused: bool = False    # 末根零成交或末根交易日落后于全池最新信号日
    has_history: bool = False  # 历史是否达标（≥ history_min）
    qualified: bool = False    # 清洗关 + 三道过滤关是否合格
    filter_reasons: list[str] = field(default_factory=list)
    rank_fast: int = 0         # 快榜排名（0 表示未上榜/不合格）
    rank_slow: int = 0         # 慢榜排名

    def to_dict(self) -> dict:
        return {
            "ts_code": self.ts_code,
            "name": self.name,
            "mom20": round(self.mom20, 4),
            "mom120": round(self.mom120, 4),
            "mom60": round(self.mom60, 4),
            "ma120": round(self.ma120, 2),
            "close": round(self.close, 2),
            "dev_ma20": round(self.dev_ma20, 4),
            "rush5": round(self.rush5, 4),
            "volume": round(self.volume, 0),
            "avg_amount20": round(self.avg_amount20, 0),
            "list_span_days": self.list_span_days,
            "is_paused": self.is_paused,
            "has_history": self.has_history,
            "qualified": self.qualified,
            "filter_reasons": self.filter_reasons,
            "rank_fast": self.rank_fast,
            "rank_slow": self.rank_slow,
        }


# ═══════════════════════════════════════════════════════════════════════════
# 观察仓清单读取（极简 YAML 子集解析，与 w_bottom_screen.py 一致）
# ═══════════════════════════════════════════════════════════════════════════

_ITEM_KEY = re.compile(r"^\s*-\s+ts_code:\s*(.+?)\s*$")
# 子键行：任意缩进（≥1 空格）都收——标准格式为 2 空格（与 PyYAML safe_dump 同风格，
# 量化核心 save_watchlist 写出的清单可直接读），也宽容兼容旧 4 空格手编格式。
_KEY = re.compile(r"^\s+(\w+):\s*(.*)$")
_WATCH_FIXED_KEYS = {"ts_code", "name", "market", "note", "added_at", "source"}


def _watch_from_cur(cur: dict[str, str]) -> WatchItem:
    extras = {
        key: value
        for key, value in cur.items()
        if key not in _WATCH_FIXED_KEYS and value != ""
    }
    return WatchItem(
        ts_code=cur.get("ts_code", "").strip(),
        name=cur.get("name", "").strip(),
        market=cur.get("market", "A").strip() or "A",
        note=cur.get("note", "").strip(),
        added_at=cur.get("added_at", "").strip(),
        source=cur.get("source", "").strip(),
        extras=extras,
    )


def load_watchlist(path: Path | None = None) -> list[WatchItem]:
    p = path or Path("output/watchlist/watchlist.yaml")
    if not p.exists():
        raise FileNotFoundError(
            f"观察仓清单不存在：{p}。请先运行 workspace-init 技能初始化工作区"
            f"（`python src/workspace-init/init_workspace.py`），或在投研工具设置里检查默认工作区。"
        )
    lines = p.read_text(encoding="utf-8").splitlines()
    items: list[WatchItem] = []
    cur: dict[str, str] | None = None
    for ln in lines:
        m = _ITEM_KEY.match(ln)
        if m:
            if cur is not None:
                items.append(_watch_from_cur(cur))
            cur = {"ts_code": m.group(1).strip().strip('"').strip("'")}
            continue
        km = _KEY.match(ln)
        if km and cur is not None:
            cur[km.group(1)] = km.group(2).strip().strip('"').strip("'")
    if cur is not None:
        items.append(_watch_from_cur(cur))
    return [it for it in items if it.ts_code]


# ═══════════════════════════════════════════════════════════════════════════
# tushare 日线行 → Series（清洗 + 排序）
# ═══════════════════════════════════════════════════════════════════════════


def _to_date(v) -> date | None:
    if isinstance(v, date):
        return v
    s = str(v).strip()
    if not s:
        return None
    try:
        if len(s) >= 8 and s[:8].isdigit():
            return datetime.strptime(s[:8], "%Y%m%d").date()
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _to_float(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # 过滤 NaN


def rows_to_series(symbol: str, rows: list[dict]) -> Series:
    bars: list[Bar] = []
    for row in rows:
        c = _to_float(row.get("close"))
        d = _to_date(row.get("trade_date"))
        if c is None or d is None:
            continue  # 缺收盘价或日期为脏行
        vol = _to_float(row.get("vol")) or 0.0
        bars.append(Bar(
            date=d,
            close=c,
            open=_to_float(row.get("open")) or 0.0,
            high=_to_float(row.get("high")) or 0.0,
            low=_to_float(row.get("low")) or 0.0,
            volume=vol,
            pct_chg=_to_float(row.get("pct_chg")),  # 缺失保持 None，不冒充平盘 0.0
        ))
    bars.sort(key=lambda b: b.date)
    series = Series(symbol=symbol, bars=bars)
    series.adj_ok = apply_forward_adjust(series)
    return series


def apply_forward_adjust(series: Series) -> bool:
    """就地给 series.bars 计算前复权收盘价 adj_close（按日期升序）。

    算法：从最后一根（最新）往前复利连乘——adj[-1] = close[-1]（锚定真实价），
    adj[i] = adj[i+1] / (1 + pct_chg[i+1] / 100)。pct_chg 是 tushare 日涨跌幅
    （除权日基于除权昨收），连乘后除权跳空被还原为「持股不动口径」的连续收益，
    等价于前复权价序列（同比例缩放，mom/MA 等比值类指标不受锚点影响）。

    返回 False 的情况（前复权链路不可信，调用方须 fail-closed）：
    - 任何一根 pct_chg 缺失（None）——旧版六列库或增量行未带涨跌幅；
    - 任何一根 pct_chg ≤ -100（脏数据）。
    平盘日的 pct_chg=0.0 是有效值，与缺失严格区分。
    """
    bars = series.bars
    if not bars:
        return False
    if any(b.pct_chg is None for b in bars):
        return False
    bars[-1].adj_close = bars[-1].close
    for i in range(len(bars) - 2, -1, -1):
        pc = bars[i + 1].pct_chg
        if pc is None:  # 上方 any() 已拦截，双保险
            return False
        r = 1.0 + pc / 100.0
        if r <= 0:
            return False
        bars[i].adj_close = bars[i + 1].adj_close / r
    return True


# ═══════════════════════════════════════════════════════════════════════════
# 动量 / 均线 / 状态纯函数（可独立单测）
# ═══════════════════════════════════════════════════════════════════════════


def mom(closes: list[float], window: int) -> float | None:
    """区间涨幅：close[-1] / close[-1-window] - 1。数据不足返回 None。"""
    if len(closes) < window + 1:
        return None
    base = closes[-1 - window]
    if not base:
        return None
    return closes[-1] / base - 1.0


def ma(closes: list[float], window: int) -> float | None:
    """简单移动平均。数据不足返回 None。"""
    if len(closes) < window or window <= 0:
        return None
    seg = closes[-window:]
    return sum(seg) / len(seg)


def _is_bj(ts_code: str) -> bool:
    """是否为北交所标的（.BJ / .BJSE 后缀）。"""
    return ts_code.strip().upper().endswith((".BJ", ".BJSE"))


def _is_st(name: str) -> bool:
    """按观察仓名称识别 ST / *ST 标的（不区分大小写）。"""
    return "ST" in (name or "").upper()


def load_list_dates(store_dir: Path) -> dict[str, date]:
    """读取股票真实上市日期；主表优先，兼容工作区已有 _basic_all.csv。"""
    result: dict[str, date] = {}
    for fp in (store_dir / "_stock_basic.csv", store_dir.parent / "_basic_all.csv"):
        try:
            with fp.open("r", encoding="utf-8-sig", newline="") as fh:
                for row in csv.DictReader(fh):
                    code = (row.get("ts_code") or "").strip().upper()
                    listed = _to_date((row.get("list_date") or "").strip())
                    if code and listed is not None:
                        result.setdefault(code, listed)
        except OSError:
            continue
    return result


def compute_metrics(series: Series, p: StrategyParams,
                    ref_date: date | None = None,
                    list_date: date | None = None) -> Decision:
    """对单只股票计算全部动量/均线与清洗指标。数据不足时 has_history=False。

    全部指标基于前复权收盘价（series.adj_closes）计算；Decision.close 仍记录
    真实收盘价（报告与流动性约束用），mom/MA/偏离/近5日均为前复权口径。
    pct_chg 断链（adj_ok=False）→ has_history=False + filter_reasons 标注，
    与主流程门禁构成双保险。
    """
    d = Decision(ts_code=series.symbol)
    if series.bars:
        d.close = series.bars[-1].close
        d.volume = series.bars[-1].volume
        d.list_span_days = (
            ((ref_date or series.bars[-1].date) - list_date).days
            if list_date is not None
            else (series.bars[-1].date - series.bars[0].date).days
        )
        d.is_paused = (d.volume <= 0) or (
            ref_date is not None and series.bars[-1].date < ref_date
        )
        amt_bars = series.bars[-p.ma_short:] if p.ma_short > 0 else series.bars[-20:]
        if amt_bars:
            # tushare daily 的 vol 单位为手（100 股），close × vol × 100 估算日成交额（元）
            d.avg_amount20 = sum(b.close * b.volume * 100.0 for b in amt_bars) / len(amt_bars)

    closes = series.adj_closes
    if not series.adj_ok:
        d.filter_reasons.append("pct_chg 缺失或断链，无法前复权计算")
        return d
    if len(closes) < p.history_min:
        d.filter_reasons.append(f"历史仅 {len(closes)} 日，不足 {p.history_min}")
        return d
    d.has_history = True

    m20, m120, m60 = mom(closes, p.win_short), mom(closes, p.win_mid), mom(closes, p.win_market)
    a20, a120 = ma(closes, p.ma_short), ma(closes, p.ma_trend)
    d.mom20 = m20 if m20 is not None else 0.0
    d.mom120 = m120 if m120 is not None else 0.0
    d.mom60 = m60 if m60 is not None else 0.0
    d.ma20 = a20 if a20 is not None else 0.0
    d.ma120 = a120 if a120 is not None else 0.0
    if a20:
        d.dev_ma20 = d.close / a20 - 1.0
    if len(closes) >= p.rush_window + 1 and closes[-1 - p.rush_window]:
        d.rush5 = d.close / closes[-1 - p.rush_window] - 1.0
    return d


def _filter(d: Decision, p: StrategyParams) -> None:
    """票池硬清洗 + 三道过滤关（趋势关 / 反追高关 / 数据关）。结果写回 d.qualified。"""
    reasons: list[str] = []
    if p.exclude_bj and _is_bj(d.ts_code):
        reasons.append("北交所标的（默认剔除）")
    if p.exclude_st and _is_st(d.name):
        reasons.append("ST/*ST 标的（默认剔除）")
    if p.exclude_paused and d.is_paused:
        reasons.append("停牌或最新交易日无成交")
    if not d.has_history:
        reasons.append("历史数据不足")
    else:
        if p.min_list_days > 0 and d.list_span_days < p.min_list_days:
            reasons.append(
                f"上市时长/可用历史跨度仅 {d.list_span_days} 自然日，不足次新门槛 {p.min_list_days} 日"
            )
        if p.min_avg_amount > 0 and d.avg_amount20 < p.min_avg_amount:
            reasons.append(
                f"近 {p.ma_short} 日均成交额 {d.avg_amount20 / 1e4:.0f} 万，"
                f"低于 {p.min_avg_amount / 1e4:.0f} 万"
            )
    if d.ma120 and d.close < d.ma120:
        reasons.append(f"收盘 {d.close:.2f} 在 MA120({d.ma120:.2f}) 下方")
    if d.dev_ma20 > p.ma_dev_max:
        reasons.append(f"偏离 MA20 {d.dev_ma20:.2%} 超上限 {p.ma_dev_max:.2%}")
    if d.rush5 > p.rush_max:
        reasons.append(f"近 {p.rush_window} 日涨幅 {d.rush5:.2%} 超上限 {p.rush_max:.2%}")
    d.filter_reasons = reasons
    d.qualified = not reasons


def compute_vol_target(
    series_map: dict[str, Series],
    basket: list[str],
    p: StrategyParams,
) -> tuple[float, float | None, int]:
    """计算 21 日组合实现年化波动率与敞口缩放系数（Barroso & Santa-Clara 2015）。

    口径与聚宽 v2.11/v2.15（SKILL_VOL_TARGET_DEF）一致：
    - 取 basket 内标的近 vol_win 个交易日的等权日涨跌幅；
    - 总体标准差 × sqrt(250) 得年化实现波动率 σ；
    - vol_scale = min(vol_cap, vol_target / σ)（只降不加杠杆）；
    - 关闭、标的无数据、有效交易日不足 max(10, vol_win - 3) 或 σ≤1e-6 时回退 1.0。

    返回 (vol_scale, realized_vol, used_days)。
    """
    if not p.use_vol_target or p.vol_target <= 0 or p.vol_win <= 0 or not basket:
        return 1.0, None, 0
    by_date: dict[date, list[float]] = {}
    for code in basket:
        s = series_map.get(code)
        if s is None or not s.bars:
            continue
        for b in s.bars:
            if b.pct_chg is not None:
                by_date.setdefault(b.date, []).append(b.pct_chg / 100.0)
    if not by_date:
        return 1.0, None, 0
    recent_dates = sorted(by_date)[-p.vol_win:]
    min_days = max(10, p.vol_win - 3)
    if len(recent_dates) < min_days:
        return 1.0, None, len(recent_dates)
    rets = [sum(by_date[dt]) / len(by_date[dt]) for dt in recent_dates]
    vol = pstdev(rets) * math.sqrt(250.0)
    if vol <= 1e-6:
        return 1.0, vol, len(rets)
    scale = min(p.vol_cap, p.vol_target / vol)
    return scale, vol, len(rets)


def market_regime(decisions: list[Decision], p: StrategyParams) -> str:
    """大盘状态：池内全部股票 mom60 中位数（仅考虑 has_history 的标的）。"""
    valid = [d.mom60 for d in decisions if d.has_history]
    if not valid:
        return "unknown"
    m = median(valid)
    if m >= p.market_up:
        return "up"
    if m <= p.market_down:
        return "down"
    return "range"


def rank_fast_slow(decisions: list[Decision]) -> tuple[dict[str, int], dict[str, int]]:
    """分别给快榜（mom20 降序）、慢榜（mom120 降序）编号，同分按 ts_code 字典序。

    返回两个 dict：ts_code → 排名（1-based）。只给合格标的排名，其他置 0。
    """
    qd = [d for d in decisions if d.qualified]
    fast_sorted = sorted(qd, key=lambda d: (-d.mom20, d.ts_code))
    slow_sorted = sorted(qd, key=lambda d: (-d.mom120, d.ts_code))
    rank_fast = {d.ts_code: i + 1 for i, d in enumerate(fast_sorted)}
    rank_slow = {d.ts_code: i + 1 for i, d in enumerate(slow_sorted)}
    for d in decisions:
        d.rank_fast = rank_fast.get(d.ts_code, 0)
        d.rank_slow = rank_slow.get(d.ts_code, 0)
    return rank_fast, rank_slow


def build_target(decisions: list[Decision], current: set[str], p: StrategyParams) -> list[str]:
    """按策略四步法产出目标持仓（ts_code 列表，等权无顺序要求返回稳定顺序）。"""
    rank_fast, rank_slow = rank_fast_slow(decisions)

    fast_top = sorted(
        [d.ts_code for d in decisions if 0 < d.rank_fast],
        key=lambda s: (rank_fast[s], s),
    )
    slow_top = sorted(
        [d.ts_code for d in decisions if 0 < d.rank_slow],
        key=lambda s: (rank_slow[s], s),
    )

    target: list[str] = []
    seen: set[str] = set()

    # 第三步：老仓在快/慢任一榜 ≤ buffer_rank 直接保留（按 ts_code 字典序遍历，保证结果确定）
    for code in sorted(current):
        keep_fast = code in rank_fast and rank_fast[code] <= p.buffer_rank
        keep_slow = code in rank_slow and rank_slow[code] <= p.buffer_rank
        if keep_fast or keep_slow:
            target.append(code)
            seen.add(code)

    # 第四步：快榜前 fast_top → 慢榜前 slow_top → 快榜续扫 → 慢榜续扫
    def _fill(seq: list[str]) -> bool:
        for code in seq:
            if len(target) >= p.max_positions:
                return True
            if code in seen:
                continue
            target.append(code)
            seen.add(code)
        return len(target) >= p.max_positions

    if _fill(fast_top[: p.fast_top]):
        return target
    if _fill(slow_top[: p.slow_top]):
        return target
    if _fill(fast_top):
        return target
    _fill(slow_top)
    return target


def _target_slot_sources(
    decisions: list[Decision], current: set[str], p: StrategyParams, target: list[str]
) -> dict[str, str]:
    """按 build_target 的同一顺序回填入选通道，仅用于结构化快照展示。"""
    rank_fast, rank_slow = rank_fast_slow(decisions)
    fast_top = sorted(
        [d.ts_code for d in decisions if 0 < d.rank_fast],
        key=lambda s: (rank_fast[s], s),
    )
    slow_top = sorted(
        [d.ts_code for d in decisions if 0 < d.rank_slow],
        key=lambda s: (rank_slow[s], s),
    )
    target_set = set(target)
    labels: dict[str, str] = {}
    for code in sorted(current):
        if code in target_set and (
            (code in rank_fast and rank_fast[code] <= p.buffer_rank)
            or (code in rank_slow and rank_slow[code] <= p.buffer_rank)
        ):
            labels[code] = "老仓Buffer24"

    def assign(seq: list[str], label: str) -> None:
        for code in seq:
            if len(labels) >= p.max_positions:
                break
            if code in labels or code not in target_set:
                continue
            labels[code] = label

    assign(fast_top[: p.fast_top], "快榜Top8")
    if len(labels) < p.max_positions:
        assign(slow_top[: p.slow_top], "慢榜Top8")
    if len(labels) < p.max_positions:
        assign(fast_top, "快榜续扫")
    if len(labels) < p.max_positions:
        assign(slow_top, "慢榜续扫")
    for code in target:
        labels.setdefault(code, "续扫")
    return labels


# ═══════════════════════════════════════════════════════════════════════════
# 持仓状态读写（output/momentum/state.json）
# ═══════════════════════════════════════════════════════════════════════════


def load_state(path: Path) -> dict:
    """读取持仓状态；无文件返回空结构。"""
    if not path or not path.exists():
        return {"positions": [], "as_of": "", "cash_pct": 1.0}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"positions": [], "as_of": "", "cash_pct": 1.0}


def save_state(path: Path, state: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


# ═══════════════════════════════════════════════════════════════════════════
# 本地 CSV 行情库（每标的一份，增量合并，幂等）
# ═══════════════════════════════════════════════════════════════════════════

#: CSV 列固定：与 fetch_quotes.py 写库结构一致（pct_chg 为前复权计算原料），
#: w_bottom_screen.py 共用同一库（其读取不受多出的列影响）
CSV_FIELDS = ["trade_date", "open", "high", "low", "close", "vol", "pct_chg"]


def store_csv_path(store_dir: Path, ts_code: str) -> Path:
    """库内某标的的 CSV 路径（文件名即 ts_code）。"""
    return store_dir / f"{ts_code}.csv"


def _read_store_rows(fp: Path) -> list[dict]:
    """读一份 CSV 为 dict 行（只保留 CSV_FIELDS 中存在的非空字段）。"""
    rows: list[dict] = []
    with fp.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            td = (r.get("trade_date") or "").strip()
            if not td:
                continue
            row = {"trade_date": td}
            for k in CSV_FIELDS[1:]:
                v = (r.get(k) or "").strip()
                if v:
                    row[k] = v
            rows.append(row)
    return rows


def store_status(store_dir: Path, ts_code: str) -> tuple[int, str | None]:
    """库内该标的的 (行数, 最后交易日)；无文件或空文件返回 (0, None)。"""
    fp = store_csv_path(store_dir, ts_code)
    if not fp.exists():
        return 0, None
    rows = _read_store_rows(fp)
    if not rows:
        return 0, None
    return len(rows), max(r["trade_date"] for r in rows)


def _next_date_str(trade_date: str) -> str:
    """'20250201'/'2025-02-01' → 次日 '20250202'（解析失败则原样返回）。"""
    d = _to_date(trade_date)
    if d is None:
        return trade_date
    return (d + timedelta(days=1)).strftime("%Y%m%d")


def read_store(store_dir: Path, ts_code: str) -> list[dict]:
    """读库内某标的全部行（按日期升序）；无文件返回空表。"""
    fp = store_csv_path(store_dir, ts_code)
    if not fp.exists():
        return []
    rows = _read_store_rows(fp)
    return sorted(rows, key=lambda r: r["trade_date"])


def store_last_bar_rt(store_dir: Path, ts_code: str) -> bool:
    """库内末根是否为 fetch_quotes --realtime 写入的盘中临时K线（rt=1）。

    直接读 CSV 原始行（本脚本 CSV_FIELDS 不含 rt 列，DictReader 按文件表头
    读取即可拿到 rt；旧版七列库无该列自然返回 False）。
    """
    fp = store_csv_path(store_dir, ts_code)
    if not fp.exists():
        return False
    with fp.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return bool(rows) and (rows[-1].get("rt") or "").strip() == "1"


# ═══════════════════════════════════════════════════════════════════════════
# 主流程（--plan 仅诊断 / 默认直接读库计算）
# ═══════════════════════════════════════════════════════════════════════════


def _plan(watchlist_path: Path, store_dir: Path, history_min: int = 121) -> int:
    try:
        items = load_watchlist(watchlist_path)
    except FileNotFoundError as e:
        print(f"[warning] {e}")
        return 1
    if not items:
        print("观察仓清单为空，请先编辑 output/watchlist/watchlist.yaml。")
        return 1
    print("观察仓标的池（%d 只）：" % len(items))
    for it in items:
        print(f"  - {it.ts_code}\t{it.name}\t{it.market}\t{it.note}")
    print()

    # 依据本地行情库给每只标注状态（与 fetch_quotes.py 的刷库口径一致）
    today = date.today().strftime("%Y%m%d")
    print(f"本地行情库：{store_dir}（每只一份 CSV，由 fetch_quotes.py 刷库写回）")
    for it in items:
        n, last = store_status(store_dir, it.ts_code)
        if n >= history_min and last:
            start = _next_date_str(last)
            if start > today:
                print(f"  {it.ts_code}  免取（库内已到 {last}，共 {n} 根）")
            else:
                print(f"  {it.ts_code}  待增量 {start} → {today}（库内 {n} 根，最新 {last}）")
        elif last:
            print(f"  {it.ts_code}  待全量（库内仅 {n} 根 < {history_min}，最新 {last}）")
        else:
            print(f"  {it.ts_code}  待全量（库内无数据）")
    print()
    print("刷库命令（增量自动补到最新交易日，新票/不足历史自动全量）：")
    print(f"  python fetch_quotes.py --watchlist {watchlist_path}"
          f" --min-bars {history_min} --full-days 420")
    print("刷库完成后直接计算（无需 --data，直接读库）：")
    print(f"  python momentum_strategy.py --watchlist {watchlist_path}"
          f" --state output/momentum/state.json")
    return 0


def early_rt_rebalance_warning(
    write_plan: bool,
    rt_codes: list[str],
    now_bj: datetime | None = None,
) -> str:
    """早盘至 14:40 的 rt=1 正式调仓提醒；只提示，不阻断正常状态回写。"""
    if not write_plan or not rt_codes:
        return ""
    now_bj = now_bj or (datetime.now(UTC) + timedelta(hours=8))
    minute = now_bj.hour * 60 + now_bj.minute
    if not 9 * 60 + 30 <= minute <= 14 * 60 + 40:
        return ""
    return (
        "> ⚠️ 盘中过早调仓提醒：当前早于 14:45 且含 rt=1 盘中临时K线，已回写 state.json；"
        "若非正式尾盘调仓，请使用 --dry-run，并于 14:45–14:50 或收盘后复核重跑。"
    )


def _run(watchlist_path: Path, state_path: Path | None, p: StrategyParams,
         out_dir: Path, write_plan: bool = True,
         store_dir: Path = Path("output/quotes-store"),
         json_path: Path | None = None) -> int:
    try:
        items = load_watchlist(watchlist_path)
    except FileNotFoundError as e:
        print(f"[error] {e}")
        return 1
    if not items:
        print("[error] 观察仓清单为空，请先编辑 output/watchlist/watchlist.yaml。")
        return 1
    pool_codes = [it.ts_code for it in items]

    # 数据门禁：读库 + 新鲜度校验 + 前复权链路校验（缺口/断链均 fail-closed；
    # 历史根数交给覆盖率机制兜底）
    today = date.today()
    raw: dict[str, list] = {}
    gaps: list[str] = []
    for code in pool_codes:
        rows = read_store(store_dir, code)
        if not rows:
            gaps.append(f"{code}（库内无数据）")
            continue
        last = _to_date(rows[-1]["trade_date"])
        if last is None or (today - last).days > MAX_STALE_DAYS:
            gaps.append(f"{code}（库内最新 {rows[-1]['trade_date']}，"
                        f"距今超过 {MAX_STALE_DAYS} 自然日）")
            continue
        raw[code] = rows
    if gaps:
        print("[error] 以下标的行情库数据缺失或过期，本次 fail-closed 不出信号：")
        for g in gaps:
            print(f"  - {g}")
        print(f"请先刷库：python fetch_quotes.py --watchlist {watchlist_path}"
              f" --min-bars {p.history_min} --full-days 420")
        return 1

    # 盘中临时K线感知：fetch_quotes --realtime 写入的 rt=1 末根 → 信号基于近收盘价
    # 时点而非正式收盘价，标准输出与报告都如实标注（收盘后刷库自动覆盖为正式K线）
    rt_codes = [c for c in sorted(raw) if store_last_bar_rt(store_dir, c)]
    early_rt_warning = early_rt_rebalance_warning(write_plan, rt_codes)
    if rt_codes:
        print(f"[notice] {len(rt_codes)}/{len(raw)} 只库内末根为盘中临时K线（rt=1，"
              f"fetch_quotes --realtime 写入）：本信号基于近收盘价时点，收盘后重新"
              f"刷库将覆盖为正式K线，建议收盘后复核。")

    name_map: dict[str, str] = {it.ts_code: it.name for it in items}

    # 覆盖池 = 观察仓全部标的（读库模式，缺口已被数据门禁挡掉）
    universe = sorted(set(raw) | set(pool_codes))
    series_list: list[Series] = []
    adj_broken: list[str] = []
    for ts, rows in raw.items():
        s = rows_to_series(ts, rows)
        if not s.adj_ok:
            adj_broken.append(ts)   # pct_chg 缺列/缺值 → 前复权链路断，不拿不复权价凑合
            continue
        series_list.append(s)
    if adj_broken:
        print("[error] 以下标的行情库缺 pct_chg 列或存在断链（旧版六列库/增量行未带涨跌幅），"
              "无法前复权计算，本次 fail-closed 不出信号：")
        for c in adj_broken:
            print(f"  - {c}")
        print("请先刷库回补（fetch_quotes.py 会自动检测缺口并重取对应区间）：")
        print(f"  python fetch_quotes.py --watchlist {watchlist_path}"
              f" --min-bars {p.history_min} --full-days 420")
        return 1

    # 覆盖率 fail-closed
    total = len(universe)
    covered = sum(1 for s in series_list if len(s.bars) >= p.history_min)
    coverage = covered / total if total else 0.0
    no_signal = coverage < p.coverage_min

    # 信号日 = 数据中出现的最后一个交易日期（成交 = 该日收盘价）；先于指标计算，用于识别停牌
    last_dates = [s.bars[-1].date for s in series_list if s.bars]
    signal_date_obj = max(last_dates) if last_dates else None
    signal_date = signal_date_obj.isoformat() if signal_date_obj else ""

    list_dates = load_list_dates(store_dir)
    decisions = [
        compute_metrics(s, p, ref_date=signal_date_obj, list_date=list_dates.get(s.symbol))
        for s in series_list
    ]
    for d in decisions:
        d.name = name_map.get(d.ts_code, "")
        _filter(d, p)
    regime = market_regime(decisions, p)

    # 老仓读取（保留上次调仓日用于周频护栏检查）
    state = load_state(state_path) if state_path else {"positions": [], "cash_pct": 1.0}
    prev_as_of_str = str(state.get("as_of") or "").strip()
    prev_as_of = _to_date(prev_as_of_str)
    current = {h["ts_code"] for h in state.get("positions", [])}

    # ── 目标持仓决策（顺序严格，与策略五步法一致） ─────────────────────────
    # 优先级：fail-closed(数据关) > 大盘下行冻结 > 正常选股 > 兜底
    if no_signal:
        # 数据覆盖率不足：不出新信号，老仓按 hold_on_empty 决定去留
        target = sorted(current) if p.hold_on_empty else []
        signal = "no_signal"
    elif regime == "down" and p.market_guard:
        # 大盘明显下行（大盘状态关开启）：冻结新增，已有持仓原样保留（不清仓）
        target = sorted(current)
        signal = "frozen"
    else:
        # 上行/震荡：正常跑四步选股（老仓 buffer24 优先 → 快8慢8补满到 16）
        target = build_target(decisions, current, p)
        signal = "signal"
        # 第五步兜底：过滤完一只合格标的都没有时，有老仓则继续持有老仓，无则空仓
        if not target and current and p.hold_on_empty:
            target = sorted(current)

    # 21 日组合波动率目标：优先本期新目标篮子，消除高换手调仓周的一周滞后。
    series_map = {s.symbol: s for s in series_list}
    vol_basket = [c for c in target if c in series_map]
    if vol_basket:
        vol_source = f"本期目标组合（{len(vol_basket)} 只）"
    else:
        vol_basket = [c for c in sorted(current) if c in series_map]
        vol_source = f"当前老仓（{len(vol_basket)} 只）"
    vol_scale, realized_vol, vol_days = compute_vol_target(series_map, vol_basket, p)

    base_weight = 1.0 / p.max_positions if p.max_positions else 0.0
    weight = base_weight * vol_scale
    equity_pct = min(1.0, len(target) * weight)
    cash_pct = max(0.0, 1.0 - equity_pct)

    # 票池清洗统计（用于摘要展示）
    clean_parts: list[str] = []
    if p.exclude_bj:
        n_bj = sum(1 for d in decisions if _is_bj(d.ts_code))
        if n_bj:
            clean_parts.append(f"北交所 {n_bj}")
    if p.exclude_st:
        n_st = sum(1 for d in decisions if _is_st(d.name))
        if n_st:
            clean_parts.append(f"ST {n_st}")
    if p.exclude_paused:
        n_ps = sum(1 for d in decisions if d.is_paused)
        if n_ps:
            clean_parts.append(f"停牌 {n_ps}")
    if p.min_list_days > 0:
        n_sub = sum(
            1 for d in decisions if d.has_history and d.list_span_days < p.min_list_days
        )
        if n_sub:
            clean_parts.append(f"次新(<{p.min_list_days}日) {n_sub}")
    if p.min_avg_amount > 0:
        n_liq = sum(
            1 for d in decisions if d.has_history and d.avg_amount20 < p.min_avg_amount
        )
        if n_liq:
            clean_parts.append(f"低成交额(<{p.min_avg_amount / 1e4:.0f}万) {n_liq}")

    # 周频防误调检查：距上次调仓不足 rebalance_min_days 自然日时提示
    days_since_prev: int | None = None
    if prev_as_of is not None and signal_date_obj is not None:
        days_since_prev = (signal_date_obj - prev_as_of).days
    weekly_warn = (
        p.rebalance_min_days > 0
        and days_since_prev is not None
        and 0 <= days_since_prev < p.rebalance_min_days
    )

    # 组装报告：摘要（lines）随标准输出打印、进入会话上下文；
    # 「逐只动量与过滤」全池明细（detail_lines）只写入 md 报告，标准输出仅提示文件位置
    # ——观察池几十上百只时，逐只长表对会话是纯 token 损耗，决策只看摘要即可。
    lines: list[str] = []
    detail_lines: list[str] = []
    lines.append("# 中期动量轮动策略 · 组合信号")
    lines.append("")
    if early_rt_warning:
        lines.append(early_rt_warning)
        lines.append("")
    lines.append(f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- 信号日：{signal_date}（按 T 日收盘价成交）")
    lines.append("- 策略频率：周频（建议每周五 14:45–14:50 调仓一次，与聚宽回测口径一致）")
    if current:
        lines.append(
            f"- 老仓状态：已载入 {len(current)} 只"
            f"（上次调仓日：{prev_as_of_str or '未知'}）"
        )
    else:
        lines.append("- 老仓状态：无老仓记录（首次运行或 state.json 为空，本期全部按新增处理）")
    lines.append(f"- 观察池标的数：{total}")
    lines.append(f"- 数据覆盖率：{coverage:.1%}")
    if clean_parts:
        lines.append(f"- 票池硬清洗剔除：{'、'.join(clean_parts)}（按规则去重后计入过滤）")
    else:
        lines.append("- 票池硬清洗：已启用（北交所/ST/停牌/次新/3000万成交额），本期无触发")
    lines.append("- 复权口径：前复权（pct_chg 复利连乘；mom/MA 均为前复权价计算，"
                 "现价为真实收盘价）")
    if rt_codes:
        lines.append(f"- 数据口径：{len(rt_codes)} 只末根为盘中临时K线（rt=1，"
                     "fetch_quotes --realtime）——信号基于近收盘价时点，"
                     "收盘后刷库覆盖为正式K线，建议复核")
    regime_note = ""
    if regime == "down":
        regime_note = "（冻结新增）" if p.market_guard else "（大盘状态关已关闭，照常选股）"
    lines.append(f"- 大盘状态（mom60 中位数）：{regime}{regime_note}")
    if p.use_vol_target and p.vol_target > 0:
        if realized_vol is not None:
            lines.append(
                f"- 波动率目标（{p.vol_target:.0%}/{p.vol_win}日）："
                f"实现年化波动 {realized_vol:.1%}（{vol_source}，近 {vol_days} 日）→ "
                f"股票腿敞口缩放 {vol_scale:.1%}"
            )
        else:
            lines.append(
                f"- 波动率目标（{p.vol_target:.0%}/{p.vol_win}日）："
                f"样本不足（{vol_days} 日），敞口维持 100.0%"
            )
    else:
        lines.append("- 波动率目标：已关闭（股票腿敞口 100.0%）")
    lines.append(f"- 信号：{signal}")
    lines.append(
        f"- 目标持仓：{len(target)} / {p.max_positions}"
        f"（单票权重 {weight:.2%}，基准 {base_weight:.2%} × 敞口 {vol_scale:.1%}；"
        f"股票腿实投 {equity_pct:.2%}，腿内现金 {cash_pct:.2%}）"
    )
    lines.append("")

    if weekly_warn:
        lines.append(
            f"> ⚠️ 周频提醒：距上次调仓（{prev_as_of_str}）仅 {days_since_prev} 自然日"
            f"（不足 {p.rebalance_min_days} 日）。本策略为周频调仓，周中仅查看排名"
            "请加 `--dry-run`（不回写 state.json），避免高频换手洗掉老仓。"
        )
    if no_signal:
        lines.append("> ⚠️ 数据覆盖率低于下限，策略 fail-closed，本日不出新信号。")
        if target:
            lines.append("> 按兜底规则继续保留老仓原样；不新增、不清仓。")
        else:
            lines.append("> 无老仓可保留，空仓等待。")
    elif regime == "down" and not p.market_guard:
        lines.append("> ⚠️ 大盘状态为下行，但大盘状态关已按 --market-guard false 关闭："
                     "本日照常开新仓，大盘风险敞口请人工把控。")

    # 目标持仓表
    dm = {d.ts_code: d for d in decisions}
    if target:
        lines.append("")
        lines.append("## 本次目标持仓（T 日收盘价成交）")
        lines.append("")
        lines.append("| 代码 | 名称 | 快榜 | 慢榜 | mom20 | mom120 | 现价 | 备注 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for code in target:
            d = dm.get(code)
            if d is None:
                continue
            tag = "老仓" if code in current else "新增"
            lines.append(
                f"| {code} | {d.name} | {d.rank_fast} | {d.rank_slow} | {d.mom20:.1%} | "
                f"{d.mom120:.1%} | {d.close:.2f} | {tag} |"
            )
        lines.append("")
        lines.append("> 持仓期间无独立价格止损；周频复核触发 MA120、28%/24% 反追高或前 24 名缓冲规则时移出（zero_out）。")
        lines.append("")
    else:
        lines.append("")
        lines.append("> 本次无目标持仓，空仓现金。")
        lines.append("")

    # 调仓变动说明（摘要的一部分）：老仓被剔除的标的是核心决策信息，必须显式列出及原因；
    # 新增标的一行汇总即可（目标持仓表内已逐只标注「新增/老仓」）。
    removed = sorted(current - set(target))
    added = sorted(set(target) - current)
    if removed or added:
        lines.append("## 本次调仓变动")
        lines.append("")
        if removed:
            lines.append(f"**剔除（老仓移出目标组合，zero_out 清仓）：** {len(removed)} 只")
            lines.append("")
            lines.append("| 代码 | 名称 | 快榜 | 慢榜 | 剔除说明 |")
            lines.append("|---|---|---|---|---|")
            for code in removed:
                d = dm.get(code)
                nm = d.name if d else "-"
                rf = (d.rank_fast or "-") if d else "-"
                rs = (d.rank_slow or "-") if d else "-"
                if no_signal:
                    why = "数据覆盖率不足 fail-closed，按兜底规则全退现金"
                elif d is None:
                    why = "不在本期观察池（已移出清单或库内无数据）"
                elif not d.qualified:
                    why = "过滤不合格：" + "；".join(d.filter_reasons)
                else:
                    why = (
                        f"快榜第 {d.rank_fast} / 慢榜第 {d.rank_slow}，"
                        f"均跌出前 {p.buffer_rank} 名缓冲"
                    )
                lines.append(f"| {code} | {nm} | {rf} | {rs} | {why} |")
            lines.append("")
        if added:
            names = "、".join(
                f"{c}（{dm[c].name}）" if c in dm and dm[c].name else c for c in added
            )
            lines.append(f"**新增（开仓）：** {len(added)} 只——{names}。")
            lines.append("")
    else:
        lines.append("> 与上期目标持仓一致，本次无调仓。")
        lines.append("")

    # 现金流/流动性提示（信号日成交量 10% 约束）
    lines.append(f"> 流动性约束：单票下单量 ≤ 信号日成交量 × {p.max_trade_vol_ratio:.0%}。")
    lines.append("")

    # 逐只动量与过滤明细（全池过滤表）：只写入 md 报告，不打印到标准输出——
    # 标准输出仅在末尾提示该章节的文件位置（见下方 print）。
    detail_lines.append("## 逐只动量与过滤")
    detail_lines.append("")
    detail_lines.append(
        "| 代码 | 名称 | mom20 | mom120 | mom60 | MA120 | 现价 | 偏离MA20 | 近5日 "
        "| 合格 | 快榜 | 慢榜 | 过滤原因 |"
    )
    detail_lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for d in sorted(decisions, key=lambda x: x.ts_code):
        if not d.has_history:
            detail_lines.append(
                f"| {d.ts_code} | {d.name} | - | - | - | - | - | - | - | 否 | - | - "
                f"| {'；'.join(d.filter_reasons)} |"
            )
            continue
        detail_lines.append(
            f"| {d.ts_code} | {d.name} | {d.mom20:.1%} | {d.mom120:.1%} | {d.mom60:.1%} "
            f"| {d.ma120:.2f} | {d.close:.2f} | {d.dev_ma20:.1%} | {d.rush5:.1%} "
            f"| {'是' if d.qualified else '否'} | {d.rank_fast or '-'} | {d.rank_slow or '-'} "
            f"| {'；'.join(d.filter_reasons) or '-'} |"
        )

    out_path = out_dir / f"plan_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # md 报告 = 摘要 + 逐只明细（全量落盘，供人工查阅）
    out_path.write_text("\n".join(lines + detail_lines), encoding="utf-8")

    # 回写 state.json（含新目标持仓、波动率目标缩放与有效权重）
    new_positions: list[dict] = []
    for code in target:
        new_positions.append({
            "ts_code": code,
            "weight": round(weight, 6),
        })
    new_state = {
        "as_of": signal_date,
        "cash_pct": round(cash_pct, 4),
        "equity_pct": round(equity_pct, 4),
        "vol_target_enabled": bool(p.use_vol_target and p.vol_target > 0),
        "realized_vol": round(realized_vol, 4) if realized_vol is not None else None,
        "vol_scale": round(vol_scale, 4),
        "vol_source": vol_source,
        "vol_basket": vol_basket,
        "signal": signal,
        "regime": regime,
        "target": target,
        "positions": new_positions,
    }

    # 结构化只读快照：全池明细 + 老仓保留/剔除原因，供 Research Hub 直接消费；
    # 原有 stdout / Markdown 报告 / state 回写语义保持不变。
    removed_details: list[dict] = []
    for code in removed:
        d = dm.get(code)
        if no_signal:
            why = "数据覆盖率不足 fail-closed，按兜底规则全退现金"
        elif d is None:
            why = "不在本期观察池（已移出清单或库内无数据）"
        elif not d.qualified:
            why = "过滤不合格：" + "；".join(d.filter_reasons)
        else:
            why = (
                f"快榜第 {d.rank_fast} / 慢榜第 {d.rank_slow}，"
                f"均跌出前 {p.buffer_rank} 名缓冲"
            )
        removed_details.append({
            "ts_code": code,
            "name": d.name if d else "",
            "rank_fast": d.rank_fast if d else 0,
            "rank_slow": d.rank_slow if d else 0,
            "reason": why,
        })
    slot_sources = _target_slot_sources(decisions, current, p, target)
    watch_meta_map = {it.ts_code: it.watch_meta() for it in items}
    snapshot_decisions: list[dict] = []
    for d in decisions:
        row = d.to_dict()
        in_current = d.ts_code in current
        in_target = d.ts_code in set(target)
        if in_current and not in_target:
            action_tag = "zero_out"
        elif in_target and not in_current:
            action_tag = "NEW_ENTRY"
        elif in_target:
            action_tag = "KEEP"
        elif d.qualified:
            action_tag = "WATCH"
        else:
            action_tag = "FILTERED"
        remove_reason = ""
        if in_current and not in_target:
            matched = next(
                (item["reason"] for item in removed_details if item["ts_code"] == d.ts_code),
                "",
            )
            remove_reason = matched
        row.update({
            "ma20": round(d.ma20, 2),
            "ma60": round(d.ma60, 2),
            "in_current_holding": in_current,
            "in_current": in_current,
            "in_target": in_target,
            "action_tag": action_tag,
            "remove_reason": remove_reason,
            "slot_source": slot_sources.get(d.ts_code, ""),
            "watch_meta": watch_meta_map.get(d.ts_code, {}),
        })
        snapshot_decisions.append(row)
    snapshot = {
        "schema_version": 1,
        "strategy": "stock_momentum",
        "as_of": signal_date,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "signal": signal,
        "coverage": round(coverage, 4),
        "rt_bar_count": len(rt_codes),
        "rt_codes": rt_codes,
        "pool_size": total,
        "regime": regime,
        "regime_median_mom60": round(
            median([d.mom60 for d in decisions if d.has_history]), 4
        ) if any(d.has_history for d in decisions) else None,
        "market_guard_enabled": bool(p.market_guard),
        "prev_rebalance_date": prev_as_of_str,
        "days_since_prev_rebalance": days_since_prev,
        "weekly_guard_triggered": bool(weekly_warn),
        "clean_summary": {
            "bj": sum(1 for d in decisions if _is_bj(d.ts_code)),
            "st": sum(1 for d in decisions if _is_st(d.name)),
            "paused": sum(1 for d in decisions if d.is_paused),
            "sub_new": sum(
                1 for d in decisions
                if d.has_history and p.min_list_days > 0
                and d.list_span_days < p.min_list_days
            ),
            "low_liquidity": sum(
                1 for d in decisions
                if d.has_history and p.min_avg_amount > 0
                and d.avg_amount20 < p.min_avg_amount
            ),
        },
        "vol_target": {
            "enabled": bool(p.use_vol_target and p.vol_target > 0),
            "target_vol": p.vol_target,
            "realized_vol": round(realized_vol, 4) if realized_vol is not None else None,
            "vol_scale": round(vol_scale, 4),
            "vol_source": vol_source,
            "vol_days": vol_days,
            "vol_basket": vol_basket,
            "base_single_weight": round(base_weight, 6),
            "effective_single_weight": round(weight, 6),
            "equity_pct": round(equity_pct, 4),
            "cash_pct": round(cash_pct, 4),
        },
        "params": asdict(p),
        "diff": {
            "kept": sorted(current & set(target)),
            "added": added,
            "removed": removed_details,
        },
        "decisions": snapshot_decisions,
    }
    if json_path is not None:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_json = str(json_path) + ".tmp"
        with open(tmp_json, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_json, json_path)
    if state_path and write_plan:
        save_state(state_path, new_state)

    # 标准输出只打摘要；「逐只动量与过滤」仅提示报告文件位置，不进会话上下文
    print("\n".join(lines))
    print(f"\n「逐只动量与过滤」明细（全池 {len(decisions)} 只）只写入报告文件、未打印到标准输出"
          f"（避免长表占满会话上下文）。")
    print(f"报告已保存：{out_path}")
    if not write_plan:
        print("[只读快照] 已启用 --dry-run 或 STRATEGY_MOMENTUM_DECISION_MODE=decision_runs："
              "仅产出决策快照，未回写持仓状态。")
    elif state_path:
        print(f"持仓状态已回写：{state_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="momentum_strategy")
    ap.add_argument("--watchlist", default="output/watchlist/watchlist.yaml",
                    help="观察仓标的池 YAML 路径")
    ap.add_argument("--plan", action="store_true",
                    help="仅诊断：打印观察仓清单与库内每只状态（不取数、不计算）")
    ap.add_argument("--dry-run", action="store_true",
                    help="只读快照模式：正常产出报告，但不回写 state.json（周中查看排名用）")
    ap.add_argument("--json", default=None,
                    help="将全池结构化只读快照原子写入指定 JSON 路径")
    ap.add_argument("--out-dir", default="output/momentum",
                    help="信号报告输出目录（默认 output/momentum）")
    ap.add_argument("--store", default="output/quotes-store",
                    help="本地 CSV 行情库目录（默认 output/quotes-store，"
                         "由 fetch_quotes.py 刷库写回，本脚本只读）")
    ap.add_argument("--state", default=None, help="持仓状态 JSON 路径（默认同名 .state.json）")
    ap.add_argument("--max-positions", type=int, default=16)
    ap.add_argument("--win-short", type=int, default=20)
    ap.add_argument("--win-mid", type=int, default=120)
    ap.add_argument("--win-market", type=int, default=60)
    ap.add_argument("--ma-dev-max", type=float, default=0.28)
    ap.add_argument("--rush-max", type=float, default=0.24)
    ap.add_argument("--market-up", type=float, default=0.05)
    ap.add_argument("--market-down", type=float, default=-0.05)
    ap.add_argument("--buffer-rank", type=int, default=24)
    ap.add_argument("--fast-top", type=int, default=8)
    ap.add_argument("--slow-top", type=int, default=8)
    ap.add_argument("--max-trade-vol-ratio", type=float, default=0.10)
    ap.add_argument("--coverage-min", type=float, default=0.95)
    ap.add_argument("--history-min", type=int, default=121)
    ap.add_argument("--hold-on-empty", choices=["true", "false"], default="true")
    ap.add_argument("--market-guard", choices=["true", "false"], default="false",
                    help="大盘状态关开关：默认 false 关闭（下行也照常选股，状态照常计算展示）；"
                         "true 时下行冻结新增、老仓原样保留（v2.15 实测该关期望值≈0）")
    ap.add_argument("--exclude-bj", choices=["true", "false"], default="true",
                    help="票池清洗：剔除北交所（.BJ/.BJSE，默认 true）")
    ap.add_argument("--exclude-st", choices=["true", "false"], default="true",
                    help="票池清洗：剔除 ST/*ST 标的（默认 true）")
    ap.add_argument("--exclude-paused", choices=["true", "false"], default="true",
                    help="票池清洗：剔除停牌或最新交易日零成交标的（默认 true）")
    ap.add_argument("--min-list-days", type=int, default=365,
                    help="票池清洗：次新门槛，真实 list_date 优先、缺失回退库内跨度（默认 365 日，0 关闭）")
    ap.add_argument("--min-avg-amount", type=float, default=3e7,
                    help="票池清洗：近 20 日均估算成交额下限（元，默认 3e7=3000万，0 关闭）")
    ap.add_argument("--use-vol-target", choices=["true", "false"], default="true",
                    help="波动率目标仓位刹车（对齐聚宽 v2.11/v2.15，默认 true）")
    ap.add_argument("--vol-target", type=float, default=0.25,
                    help="纯股票腿目标年化波动率（默认 0.25=25%%，约等价 70/30 哑铃总组合 18%%；"
                         "设为 0 等效关闭）")
    ap.add_argument("--vol-win", type=int, default=21,
                    help="实现波动率估计窗口（交易日，默认 21）")
    ap.add_argument("--min-rebalance-days", type=int, default=5,
                    help="周频提醒阈值：距上次调仓少于该自然日数时提示（默认 5，0 关闭）")
    args = ap.parse_args(argv)

    # 一键回滚/只读快照开关（--dry-run 或环境变量 STRATEGY_MOMENTUM_DECISION_MODE=decision_runs）：
    # 启用时脚本只产出决策快照，不回写持仓状态 state.json，避免周中看盘或故障时误洗老仓。
    write_plan = (
        (not args.dry_run)
        and os.getenv("STRATEGY_MOMENTUM_DECISION_MODE", "").strip() != "decision_runs"
    )

    if args.plan:
        return _plan(Path(args.watchlist), Path(args.store), history_min=args.history_min)

    p = StrategyParams(
        win_short=args.win_short,
        win_mid=args.win_mid,
        win_market=args.win_market,
        ma_dev_max=args.ma_dev_max,
        rush_max=args.rush_max,
        market_up=args.market_up,
        market_down=args.market_down,
        buffer_rank=args.buffer_rank,
        max_positions=args.max_positions,
        fast_top=args.fast_top,
        slow_top=args.slow_top,
        max_trade_vol_ratio=args.max_trade_vol_ratio,
        coverage_min=args.coverage_min,
        history_min=args.history_min,
        hold_on_empty=args.hold_on_empty == "true",
        market_guard=args.market_guard == "true",
        exclude_bj=args.exclude_bj == "true",
        exclude_st=args.exclude_st == "true",
        exclude_paused=args.exclude_paused == "true",
        min_list_days=args.min_list_days,
        min_avg_amount=args.min_avg_amount,
        use_vol_target=args.use_vol_target == "true",
        vol_target=args.vol_target,
        vol_win=args.vol_win,
        rebalance_min_days=args.min_rebalance_days,
    )
    state_path = Path(args.state) if args.state else Path("output/momentum/state.json")
    return _run(Path(args.watchlist), state_path, p, Path(args.out_dir),
                write_plan=write_plan, store_dir=Path(args.store),
                json_path=Path(args.json) if args.json else None)


if __name__ == "__main__":
    raise SystemExit(main())
