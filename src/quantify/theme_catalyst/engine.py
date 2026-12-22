from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class EngineConfig:
    """核心经验参数（可在离线消融与网格回测中覆写校准）"""
    memory_half_life_days: float = 90.0          # 妖股记忆半衰期（交易日）
    min_cooldown_days: int = 22                  # 连续爆炒见顶后的最短冷却交易日
    overheated_drawdown_min: float = 0.15        # 触发高位套牢保护的最小回撤阈值
    min_turnover_digestion: float = 1.80         # 见顶后累计换手率要求（如 1.8 = 180% 累计换手消化套牢盘）
    macro_freeze_quantile: float = 0.20          # 市场情绪冰点门控阈值（配合 sentiment.py）
    anchor_lock_ratio_min: float = 1.50          # 10cm一字板锚点最低封单占流通市值比 (%)
    anchor_lock_max_robust_auc_ratio: float = 0.30  # 弱封单/回补一字板最大稳健竞价量比（防爆量漏单）
    anchor_high_open_min: float = 4.50           # 10cm非涨停强表态最低高开幅度 (%)
    anchor_auc_prev_ratio_min: float = 0.08      # 10cm非涨停强表态竞价占昨成交最低比例
    anchor_robust_auc_ratio_min: float = 0.06    # 10cm强高开相对稳健参考成交额的最低竞价占比
    elastic_anchor_open_min: float = 9.00        # 20cm弹性先锋独立领涨锚最低高开 (%)
    large_auction_amt_min: float = 8000.0        # 单票大额竞价绝对承接线（万元）
    elastic_20cm_open_range: tuple[float, float] = (2.5, 8.8)   # 20cm舒适右侧击球高开区间 (%)
    core_10cm_open_range: tuple[float, float] = (1.8, 6.2)      # 10cm中军/轮动舒适击球高开区间 (%)
    min_entry_auc_prev_ratio: float = 0.05       # 跟随标的竞价成交额/昨日全天成交额下限


@dataclass
class HistoricalMemoryInput:
    """单只标的在 [T-250, T-1] 窗口内的历史涨停与筹码状态（严格截止至 T-1 收盘）"""
    ts_code: str
    limit_up_days_ago: list[int] = field(default_factory=list)  # 每次涨停距离 T 日的交易日天数（必须 >= 1）
    max_streak_250d: int = 0                                    # 过去250日最高连板高度
    days_since_spike_peak: int = 999                            # 距离最近一次阶段爆炒见顶的交易日数
    drawdown_from_peak: float = 0.0                             # 较最近阶段顶部的回撤比例 (0~1)
    cum_turnover_since_peak: float = 5.0                        # 见顶以来的累计换手率倍数 (如 2.1 代表 210%)
    max_drawdown_since_peak: float = 0.0
    peak_price: float = 0.0
    prev_close: float = 0.0


@dataclass
class AuctionBar:
    """T日 09:25 集合竞价截面快照"""
    ts_code: str
    open_pct: float              # 9:25 竞价涨跌幅 (%)
    auction_amt: float           # 9:25 竞价成交额 (万元)
    prev_day_amt: float          # T-1 全天成交额 (万元)
    bid_lock_ratio: float = 0.0  # 若竞价涨停，封单金额占流通市值比例 (%)；未涨停为 0
    ref_day_amt: float | None = None  # T-1 稳健参考成交额（万元）；缺省回退 prev_day_amt
    is_backfill: bool = False    # 盘后回补的历史竞价截面（无买一队列）


@dataclass
class CatalystEvent:
    """LLM 解析并带严格时间戳的催化事件"""
    theme_id: str
    catalyst_level: str          # "S" | "A" | "B"
    pub_time: str                # ISO 格式: "2026-12-01T08:30:00"
    decision_time: str           # 竞价决策时点: "2026-12-01T09:25:00"
    summary: str = ""
    cooling_notice_count: int = 0


def validate_no_lookahead(event: CatalystEvent) -> tuple[bool, str]:
    """校验事件发布时间是否早于集合竞价冻结窗口（09:15前发布方可参与当日09:25决策）"""
    pub_dt = datetime.fromisoformat(event.pub_time)
    dec_dt = datetime.fromisoformat(event.decision_time)
    cutoff_dt = dec_dt.replace(hour=9, minute=15, second=0, microsecond=0)
    if pub_dt > cutoff_dt:
        return False, f"Lookahead blocked: pub_time ({event.pub_time}) > cutoff ({cutoff_dt.isoformat()})"
    return True, "OK"


def compute_memory_score(hist: HistoricalMemoryInput, cfg: EngineConfig) -> float:
    """计算指数时间衰减的妖股记忆强度分（仅使用 d >= 1 的历史数据，杜绝当日数据泄露）"""
    decay_lambda = math.log(2.0) / max(cfg.memory_half_life_days, 1.0)
    decayed_lu = 0.0
    for d in hist.limit_up_days_ago:
        if d < 1:
            raise ValueError(f"Lookahead violation for {hist.ts_code}: limit_up_days_ago={d} must be >= 1")
        decayed_lu += math.exp(-decay_lambda * d)

    streak_bonus = 1.0 + 0.25 * max(0, hist.max_streak_250d - 1)
    raw = decayed_lu * streak_bonus
    return round(1.0 - math.exp(-0.35 * raw), 4)


def check_cooldown(hist: HistoricalMemoryInput, cfg: EngineConfig, bar: AuctionBar | None = None) -> tuple[bool, str]:
    """判断标的是否处于刚退潮的巨量套牢区（高低切核心过滤器）"""
    if (
        hist.days_since_spike_peak < cfg.min_cooldown_days
        and max(hist.drawdown_from_peak, hist.max_drawdown_since_peak) >= cfg.overheated_drawdown_min
        and hist.cum_turnover_since_peak < cfg.min_turnover_digestion
    ):
        return (
            False,
            f"OVERHEATED(见顶仅{hist.days_since_spike_peak}日, 累计换手{hist.cum_turnover_since_peak:.2f}x不足)",
        )
    if (
        hist.days_since_spike_peak < cfg.min_cooldown_days
        and hist.cum_turnover_since_peak < cfg.min_turnover_digestion
        and hist.max_drawdown_since_peak >= 0.12
        and bar is not None and hist.prev_close > 0 and hist.peak_price > 0
    ):
        open_price = hist.prev_close * (1.0 + bar.open_pct / 100.0)
        ratio = open_price / hist.peak_price
        if 0.92 <= ratio <= 1.01:
            return False, f"RESISTANCE_TRAP(左肩套牢区 {ratio:.3f})"
    return True, "COOLED"


def _score_profile(member: dict, cfg: EngineConfig) -> dict | None:
    """返回角色对应的打分权重和竞价舒适区间；未知角色不参与可买路由。"""
    tier = member.get("tier")
    purity_bonus_map = {"high": 0.15, "medium": 0.08, "low": 0.0}
    purity_bonus = purity_bonus_map.get(member.get("purity", "medium"), 0.05)
    if tier == "elastic_20cm":
        return {
            "tier": tier,
            "memory_weight": 0.45,
            "liquidity_weight": 0.40,
            "purity_bonus": purity_bonus,
            "open_range": cfg.elastic_20cm_open_range,
            "rationale": "10cm锚点确认 -> 20cm弹性先锋右侧跟随",
        }
    if tier in ("capacity_core", "leader_10cm"):
        return {
            "tier": tier,
            "memory_weight": 0.50,
            "liquidity_weight": 0.35,
            "purity_bonus": purity_bonus,
            "open_range": cfg.core_10cm_open_range,
            "rationale": (
                "容量整机中军共振"
                if tier == "capacity_core"
                else "10cm高低切轮动先手"
            ),
        }
    return None


def _robust_auc_ratio(bar: AuctionBar) -> float:
    return bar.auction_amt / max(bar.ref_day_amt or bar.prev_day_amt, 1.0)


def _volume_gate(bar: AuctionBar, cfg: EngineConfig) -> tuple[bool, float, float]:
    robust_ratio = _robust_auc_ratio(bar)
    raw_ratio = bar.auction_amt / max(bar.prev_day_amt, 1.0)
    passed = robust_ratio >= cfg.min_entry_auc_prev_ratio or (
        bar.auction_amt >= cfg.large_auction_amt_min and bar.open_pct > 0
    )
    return passed, robust_ratio, raw_ratio


def _build_candidate_diagnostics(
    active_members: list[dict],
    auctions: dict[str, AuctionBar],
    mem_scores: dict[str, float],
    cooldown_map: dict[str, tuple[bool, str]],
    cfg: EngineConfig,
    anchor_confirmed: bool,
) -> tuple[list[dict], dict[str, float], dict]:
    """对池内每只非黑名单成员输出统一排序与逐阈值诊断。

    诊断分独立于最终可买结论：即使无锚点、竞价未入舒适区或竞价量不足，
    也保留可计算的风险分项和实际值，便于盘后复盘，不改变 `picks` 的买入语义。
    """
    diagnostics: list[dict] = []
    raw_scores: dict[str, float] = {}
    for order, member in enumerate(active_members):
        code = member["ts_code"]
        bar = auctions.get(code)
        memory_score = mem_scores[code]
        cooled, cool_msg = cooldown_map[code]
        profile = _score_profile(member, cfg)
        board_limit = member.get(
            "board_limit",
            20.0 if member.get("tier") == "elastic_20cm" else 10.0,
        )

        auc_ratio = None
        robust_ratio = None
        volume_passed = None
        vol_norm = None
        raw_score = None
        score_components = None
        if bar is not None:
            auc_ratio = bar.auction_amt / max(bar.prev_day_amt, 1.0)
            robust_ratio = _robust_auc_ratio(bar)
            volume_passed, robust_ratio, _raw_ratio = _volume_gate(bar, cfg)
            vol_norm = min(robust_ratio / 0.15, 1.0)
            if profile is not None:
                raw_score = (
                    profile["memory_weight"] * memory_score
                    + profile["liquidity_weight"] * vol_norm
                    + profile["purity_bonus"]
                )
                raw_scores[code] = raw_score
                score_components = {
                    "memory_contribution": round(
                        profile["memory_weight"] * memory_score, 4
                    ),
                    "liquidity_contribution": round(
                        profile["liquidity_weight"] * vol_norm, 4
                    ),
                    "purity_bonus": round(profile["purity_bonus"], 4),
                    "auction_volume_normalized": round(vol_norm, 4),
                }

        lo, hi = profile["open_range"] if profile is not None else (None, None)
        checks = {
            "anchor_confirmed": {
                "label": "三路径锚点共识",
                "passed": bool(anchor_confirmed),
                "actual": "已确认" if anchor_confirmed else "未确认",
                "threshold": "10cm强封单/强高开、20cm强领涨或梯队协同共振任一成立",
            },
            "auction_data": {
                "label": "竞价截面",
                "passed": bar is not None,
                "actual": "已取得" if bar is not None else "缺失",
                "threshold": "必须有 09:25 竞价价量额",
            },
            "buyable": {
                "label": "未近涨停可买",
                "passed": (
                    bar.open_pct < board_limit - 0.4 if bar is not None else None
                ),
                "actual": bar.open_pct if bar is not None else None,
                "threshold": f"< {board_limit - 0.4:.2f}%",
            },
            "cooled": {
                "label": "筹码冷却",
                "passed": cooled,
                "actual": cool_msg,
                "threshold": "非刚见顶且换手未消化的套牢区",
            },
            "auction_volume": {
                "label": "竞价量能（稳健分母 / 大额承接线）",
                "passed": volume_passed,
                "actual": (
                    f"稳健量比 {robust_ratio * 100:.2f}% / 竞价额 {bar.auction_amt:.0f}万 / 原始量比 {auc_ratio * 100:.2f}%"
                    if bar is not None else None
                ),
                "robust_auc_ratio": round(robust_ratio, 4) if robust_ratio is not None else None,
                "raw_auc_to_prev_ratio": round(auc_ratio, 4) if auc_ratio is not None else None,
                "auction_amt": bar.auction_amt if bar is not None else None,
                "threshold": f"稳健量比>={cfg.min_entry_auc_prev_ratio:.2f} 或 竞价额>={cfg.large_auction_amt_min:.0f}万且高开>0",
            },
            "open_in_comfort_range": {
                "label": "竞价舒适区",
                "passed": (
                    lo <= bar.open_pct <= hi
                    if bar is not None and profile is not None
                    else (False if profile is None else None)
                ),
                "actual": bar.open_pct if bar is not None else None,
                "threshold": (
                    f"[{lo:.2f}%, {hi:.2f}%]" if profile is not None else "未知角色"
                ),
            },
        }
        blocking_reasons = [
            key.upper() for key, check in checks.items() if check["passed"] is False
        ]
        stock_checks_passed = all(
            check["passed"] is True
            for key, check in checks.items()
            if key != "anchor_confirmed"
        )
        diagnostics.append(
            {
                "ts_code": code,
                "name": member["name"],
                "tier": member.get("tier"),
                "board_limit": board_limit,
                "composite_score": round(raw_score, 4) if raw_score is not None else None,
                "memory_score": memory_score,
                "open_pct": bar.open_pct if bar is not None else None,
                "auction_amt": bar.auction_amt if bar is not None else None,
                "prev_day_amt": bar.prev_day_amt if bar is not None else None,
                "ref_day_amt": (
                    bar.ref_day_amt if bar is not None and bar.ref_day_amt is not None
                    else (bar.prev_day_amt if bar is not None else None)
                ),
                "auc_to_prev_ratio": (
                    round(auc_ratio, 4) if auc_ratio is not None else None
                ),
                "robust_auc_ratio": (
                    round(robust_ratio, 4) if robust_ratio is not None else None
                ),
                "score_components": score_components,
                "role_rationale": (
                    profile["rationale"] if profile is not None else "未知角色，未参与打分"
                ),
                "checks": checks,
                "blocking_reasons": blocking_reasons,
                "primary_blocking_reason": (
                    blocking_reasons[0] if blocking_reasons else None
                ),
                "eligible_for_pick": bool(anchor_confirmed and stock_checks_passed),
                "stock_filters_passed": stock_checks_passed,
                "_sort_score": raw_score if raw_score is not None else -math.inf,
                "_sort_order": order,
            }
        )

    diagnostics.sort(key=lambda item: (-item["_sort_score"], item["_sort_order"]))
    for rank, item in enumerate(diagnostics, start=1):
        item["rank"] = rank
        item.pop("_sort_score", None)
        item.pop("_sort_order", None)

    summary = {
        "pool_size": len(active_members),
        "diagnosed": len(diagnostics),
        "eligible_for_pick": sum(1 for item in diagnostics if item["eligible_for_pick"]),
        "stock_filters_passed": sum(
            1 for item in diagnostics if item["stock_filters_passed"]
        ),
        "anchor_confirmed": bool(anchor_confirmed),
    }
    return diagnostics, raw_scores, summary


def _build_no_comfort_reason(diagnostics: list[dict], cfg: EngineConfig) -> str:
    overheated: list[str] = []
    under_open: list[str] = []
    trapped: list[str] = []
    low_volume: list[str] = []
    for item in diagnostics:
        checks = item.get("checks") or {}
        if (checks.get("open_in_comfort_range") or {}).get("passed") is False:
            lo, hi = (
                cfg.elastic_20cm_open_range
                if item.get("tier") == "elastic_20cm"
                else cfg.core_10cm_open_range
            )
            open_pct = item.get("open_pct")
            if open_pct is not None and open_pct > hi:
                overheated.append(f"{item['name']}高开{open_pct:.2f}%超出舒适区上限{hi:.1f}%")
            elif open_pct is not None and open_pct < lo:
                under_open.append(f"{item['name']}高开{open_pct:.2f}%未达右侧舒适区下限{lo:.1f}%")
        if (checks.get("cooled") or {}).get("passed") is False:
            trapped.append(item["name"])
        if (checks.get("auction_volume") or {}).get("passed") is False:
            low_volume.append(item["name"])
    parts: list[str] = []
    if overheated:
        parts.append("前排高开过热超出舒适区（" + "；".join(overheated[:2]) + "）")
    if trapped:
        parts.append("候选处套牢区（" + "、".join(trapped[:3]) + "）")
    if under_open:
        parts.append("中军高开未达右侧阈值（" + "；".join(under_open[:2]) + "）")
    if low_volume:
        parts.append("部分跟随标的竞价量能不足（" + "、".join(low_volume[:2]) + "）")
    detail = "；".join(parts) if parts else "候选均未进入可交易舒适区"
    return (
        f"板块做多共识已确认，但{detail}，"
        "放弃竞价追高，观察盘中分歧承接"
    )


def evaluate_auction_dispatch(
    theme_meta: dict,
    event: CatalystEvent,
    histories: dict[str, HistoricalMemoryInput],
    auctions: dict[str, AuctionBar],
    macro_sentiment_quantile: float = 0.50,
    cfg: EngineConfig | None = None,
) -> dict:
    """主决策流水线：防穿越检查 -> 黑名单过滤 -> 宏观门控 -> 10cm锚点确认 -> 20cm/中军优选路由"""
    cfg = cfg or EngineConfig()

    # Step 1: 严格时间戳校验
    time_ok, time_msg = validate_no_lookahead(event)
    if not time_ok:
        return {
            "action": "REJECTED_LOOKAHEAD",
            "reason": time_msg,
            "picks": [],
            "candidate_diagnostics": [],
            "diagnostic_summary": {
                "pool_size": 0,
                "diagnosed": 0,
                "eligible_for_pick": 0,
                "stock_filters_passed": 0,
                "anchor_confirmed": False,
            },
        }

    # Step 2: 宏观与市场情绪冰点门控
    lvl = event.catalyst_level.upper()
    if macro_sentiment_quantile < cfg.macro_freeze_quantile and lvl != "S":
        return {
            "action": "HOLD_OFF",
            "reason": f"市场情绪分位({macro_sentiment_quantile:.2f})低于门控线({cfg.macro_freeze_quantile})且非S级催化",
            "picks": [],
            "candidate_diagnostics": [],
            "diagnostic_summary": {
                "pool_size": 0,
                "diagnosed": 0,
                "eligible_for_pick": 0,
                "stock_filters_passed": 0,
                "anchor_confirmed": False,
            },
        }

    if lvl == "B":
        return {
            "action": "WATCH_ONLY",
            "reason": "B级常规日程催化（预期内会议），竞价追高盈亏比偏低，仅观察分歧低吸",
            "picks": [],
            "candidate_diagnostics": [],
            "diagnostic_summary": {
                "pool_size": 0,
                "diagnosed": 0,
                "eligible_for_pick": 0,
                "stock_filters_passed": 0,
                "anchor_confirmed": False,
            },
        }

    # Step 3: 时点黑名单剔除
    decision_date = event.decision_time[:10]
    blacklisted_codes = {
        b["ts_code"]
        for b in theme_meta.get("blacklist", [])
        if b.get("invalidated_at", "1900-01-01") <= decision_date
    }

    active_members = [
        m for m in theme_meta.get("members", [])
        if m["ts_code"] not in blacklisted_codes and m.get("active", True) is not False
        and m.get("risk_flag") != "clarification_deny"
    ]

    # Step 4: 预计算记忆分与冷却状态
    mem_scores: dict[str, float] = {}
    cooldown_map: dict[str, tuple[bool, str]] = {}
    for m in active_members:
        code = m["ts_code"]
        h = histories.get(code, HistoricalMemoryInput(ts_code=code))
        mem_scores[code] = compute_memory_score(h, cfg)
        cooldown_map[code] = check_cooldown(h, cfg, auctions.get(code))

    # Step 5: 三路径锚点共识（10cm龙头 / 20cm先锋 / 梯队协同）
    confirmed_anchors: list[dict] = []
    anchor_codes: set[str] = set()

    def add_anchor(member: dict, bar: AuctionBar, anchor_type: str) -> None:
        code = member["ts_code"]
        if code in anchor_codes:
            return
        anchor_codes.add(code)
        confirmed_anchors.append({
            "ts_code": code,
            "name": member["name"],
            "tier": member.get("tier"),
            "anchor_type": anchor_type,
            "open_pct": bar.open_pct,
            "bid_lock_ratio": bar.bid_lock_ratio,
            "auction_amt": bar.auction_amt,
            "ref_day_amt": bar.ref_day_amt if bar.ref_day_amt is not None else bar.prev_day_amt,
            "robust_auc_ratio": round(_robust_auc_ratio(bar), 4),
            "auc_to_prev_ratio": round(bar.auction_amt / max(bar.prev_day_amt, 1.0), 4),
        })

    for m in active_members:
        code = m["ts_code"]
        bar = auctions.get(code)
        if not bar:
            continue
        robust_ratio = _robust_auc_ratio(bar)
        tier = m.get("tier")
        if tier == "leader_10cm":
            purity_ok = m.get("purity") in {"high", "medium"}
            strong_lock = bar.bid_lock_ratio >= cfg.anchor_lock_ratio_min * 2
            lock_candidate = (bar.open_pct >= m.get("board_limit", 10.0) - 0.25) and (
                bar.bid_lock_ratio >= cfg.anchor_lock_ratio_min or bar.is_backfill
            )
            is_limit_locked = (
                purity_ok and lock_candidate
                and (strong_lock or robust_ratio <= cfg.anchor_lock_max_robust_auc_ratio)
            )
            is_massive_high_open = (
                purity_ok and bar.open_pct >= cfg.anchor_high_open_min
                and robust_ratio >= cfg.anchor_robust_auc_ratio_min
            )
            if is_limit_locked:
                add_anchor(m, bar, "10cm_lock")
            elif is_massive_high_open:
                add_anchor(m, bar, "10cm_strong_high_open")
        if (
            tier == "elastic_20cm"
            and m.get("purity") in {"high", "medium"}
            and bar.open_pct >= cfg.elastic_anchor_open_min
            and robust_ratio >= cfg.min_entry_auc_prev_ratio
        ):
            add_anchor(m, bar, "elastic_20cm_leader")

    high_open_members = [
        (m, auctions[m["ts_code"]])
        for m in active_members
        if m.get("tier") in {"leader_10cm", "elastic_20cm"}
        and m.get("purity") in {"high", "medium"}
        and m["ts_code"] in auctions
        and auctions[m["ts_code"]].open_pct >= cfg.anchor_high_open_min
    ]
    for member, bar in high_open_members:
        code = member["ts_code"]
        other_members = [m for m in active_members if m["ts_code"] != code]
        has_other_strong_open = any(
            m["ts_code"] in auctions and auctions[m["ts_code"]].open_pct >= 4.0
            for m in other_members
        )
        has_core_large_auction = any(
            m.get("tier") in {"capacity_core", "leader_10cm"}
            and m["ts_code"] in auctions
            and auctions[m["ts_code"]].auction_amt >= cfg.large_auction_amt_min
            and auctions[m["ts_code"]].open_pct > 0
            for m in other_members
        )
        if has_other_strong_open or has_core_large_auction:
            add_anchor(member, bar, "tier_resonance")

    capacity_bars = [
        auctions[m["ts_code"]] for m in active_members
        if m.get("tier") == "capacity_core" and m["ts_code"] in auctions
    ]
    capacity_veto = bool(capacity_bars) and all(
        bar.open_pct <= -0.8 for bar in capacity_bars
    ) and any(bar.auction_amt >= cfg.large_auction_amt_min for bar in capacity_bars)

    if not confirmed_anchors:
        diagnostics, _, diagnostic_summary = _build_candidate_diagnostics(
            active_members, auctions, mem_scores, cooldown_map, cfg, False
        )
        return {
            "action": "NO_ANCHOR_CONSENSUS",
            "reason": (
                "容量中军竞价水下负反馈，谨防前排炸板补跌"
                if capacity_veto else
                "10cm前排记忆龙头竞价既无强封单也无爆量高开，资金未形成做多共识"
            ),
            "anchors": [],
            "picks": [],
            "candidate_diagnostics": diagnostics,
            "diagnostic_summary": diagnostic_summary,
            "config_snapshot": asdict(cfg),
        }

    # Step 6: 可交易跟随标的打分路由（剔除一字涨停不可买 + 剔除未冷却套牢标的）
    diagnostics, raw_scores, diagnostic_summary = _build_candidate_diagnostics(
        active_members, auctions, mem_scores, cooldown_map, cfg, True
    )
    diagnostics_by_code = {item["ts_code"]: item for item in diagnostics}
    candidates = []
    skipped_log = []

    for m in active_members:
        code = m["ts_code"]
        bar = auctions.get(code)
        if not bar:
            continue

        board_limit = m.get("board_limit", 20.0 if m["tier"] == "elastic_20cm" else 10.0)
        if bar.open_pct >= board_limit - 0.4:
            skipped_log.append({"ts_code": code, "reason": "UNBUYABLE_NEAR_LIMIT_UP"})
            continue

        cooled, cool_msg = cooldown_map[code]
        if not cooled:
            skipped_log.append({"ts_code": code, "reason": cool_msg})
            continue
        hist = histories.get(code, HistoricalMemoryInput(ts_code=code))
        if (
            m.get("risk_flag") == "cooling_warning"
            and event.cooling_notice_count >= 3
            and m.get("tier") == "leader_10cm"
            and hist.days_since_spike_peak < cfg.min_cooldown_days
        ):
            skipped_log.append({"ts_code": code, "reason": "COOLING_WARNING(板块集中降温潮)"})
            continue

        auc_ratio = bar.auction_amt / max(bar.prev_day_amt, 1.0)
        robust_ratio = _robust_auc_ratio(bar)
        volume_ok, _, _ = _volume_gate(bar, cfg)
        if not volume_ok:
            skipped_log.append({
                "ts_code": code,
                "reason": f"LOW_AUCTION_VOL(稳健{robust_ratio:.3f}/原始{auc_ratio:.3f})",
            })
            continue

        diagnostic = diagnostics_by_code[code]
        if diagnostic["eligible_for_pick"]:
            candidates.append(
                (
                    raw_scores[code],
                    m,
                    bar,
                    auc_ratio,
                    diagnostic["role_rationale"],
                    robust_ratio,
                )
            )

    candidates.sort(key=lambda x: x[0], reverse=True)
    pos_scale = round(min(1.0, max(0.3, macro_sentiment_quantile + (0.2 if lvl == "S" else 0.0))), 2)

    picks = [
        {
            "rank": idx + 1,
            "ts_code": item[1]["ts_code"],
            "name": item[1]["name"],
            "tier": item[1]["tier"],
            "composite_score": round(item[0], 4),
            "memory_score": mem_scores[item[1]["ts_code"]],
            "open_pct": item[2].open_pct,
            "auc_to_prev_ratio": round(item[3], 4),
            "robust_auc_ratio": round(item[5], 4),
            "ref_day_amt": item[2].ref_day_amt if item[2].ref_day_amt is not None else item[2].prev_day_amt,
            "position_scale": pos_scale,
            "rationale": item[4],
        }
        for idx, item in enumerate(candidates[:3])
    ]

    action = "TRIGGER_ENTRY" if picks else "ANCHOR_OK_NO_COMFORT_TARGET"
    if capacity_veto and picks:
        picks = []
        action = "ANCHOR_OK_NO_COMFORT_TARGET"
    reason = (
        "锚点共识已确认，存在进入舒适区的可交易跟随标的"
        if picks else (
            "容量中军竞价水下负反馈，谨防前排炸板补跌"
            if capacity_veto else _build_no_comfort_reason(diagnostics, cfg)
        )
    )
    return {
        "action": action,
        "reason": reason,
        "theme_name": theme_meta.get("name", event.theme_id),
        "catalyst_level": lvl,
        "anchors": confirmed_anchors,
        "picks": picks,
        "filtered_out": skipped_log,
        "candidate_diagnostics": diagnostics,
        "diagnostic_summary": diagnostic_summary,
        "config_snapshot": asdict(cfg),
    }
