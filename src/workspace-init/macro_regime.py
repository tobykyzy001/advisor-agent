#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
宏观风格、流动性与估值分析工具（macro-regime，自包含纯标准库真源）

定位：
  自上而下分析「全球市场风险与流动性 / 国内流动性与信用周期 / A股估值与ERP / 跨资产风险偏好」，
  给出当期投资风格判定（进攻档 / 均衡档 / 防御档）及与哑铃框架衔接的攻防仓位建议。
  建议周频或双周频收盘后运行，作为动量选股（etf-rotation / momentum-rotation）
  与防守腿（铁三角 / 自由现金流价值）之间手动低频切档的客观依据。

数据来源（免第三方 Python 依赖，全直连公开/Tushare REST 接口）：
  - Tushare REST（需 TUSHARE_TOKEN）：
      us_tycr（美债全期限收益率）、index_global（SPX/IXIC/HSI 全球股指）、
      shibor / shibor_lpr（国内资金利率）、cn_m（M1/M2）、sf_month（社融）、
      cn_pmi / cn_ppi / cn_cpi（国内景气与通胀）、
      index_dailybasic / index_daily（沪深300/中证500/创业板 5年估值分位与成交趋势）、
      fund_daily（红利低波/国债/黄金 ETF 跨资产相对强弱）
  - 东方财富公开数据中心（免 token）：中债 10Y/2Y 国债收益率（用于计算真实 ERP 与中美利差）
  - 新浪财经公开行情（免 token，可选增强）：美元指数 DXY、离岸人民币 USDCNH、VIX

退出码约定：
  0 - 正常完成
  2 - 缺少 TUSHARE_TOKEN（fail-closed，不编造数据）
  1 - 核心数据拉取失败

仅供研究参考，不构成投资建议。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import statistics
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# ==================== 常量配置 ====================

TUSHARE_URL = "https://api.tushare.pro"
EM_BOND_URL = (
    "https://datacenter-web.eastmoney.com/api/data/v1/get"
    "?reportName=RPTA_WEB_TREASURYYIELD"
    "&columns=SOLAR_DATE,EMM00166466,EMM00588704"
    "&pageSize=1500&sortColumns=SOLAR_DATE&sortTypes=-1"
)
SINA_GLOBAL_URL = "https://hq.sinajs.cn/list=DINIW,fx_susdcnh,gb_$vix"

# 四维权重（合计 1.0）
DIM_WEIGHTS = {
    "global_risk": 0.30,      # 全球市场风险与流动性
    "china_liquidity": 0.25,  # 国内流动性与信用周期
    "valuation_erp": 0.25,    # A股估值水位与股权风险溢价 ERP
    "cross_asset": 0.20,      # 跨资产风险偏好与趋势确认
}

# 哑铃攻防三档映射（严格锚定 docs/dumbbell_value_timing.md 聚宽 10 年实测区间）
REGIME_BANDS = {
    "offense": {
        "label": "进攻档（偏进攻）",
        "offense_range": "70%–80%",
        "defensive_range": "20%–30%",
        "recommended_split": "70/30（对齐聚宽实测冠军 J3a：10年年化19.84%/夏普1.204/回撤12.20%）",
    },
    "balanced": {
        "label": "均衡档（攻守平衡）",
        "offense_range": "55%–65%",
        "defensive_range": "35%–45%",
        "recommended_split": "55/45（对齐聚宽实测低波组 J3b：10年年化17.16%/夏普1.177/回撤10.91%）",
    },
    "defense": {
        "label": "防御档（重价值防御）",
        "offense_range": "30%–45%",
        "defensive_range": "55%–70%",
        "recommended_split": "40/60 或极端风险期切入纯铁三角（10年年化7.67%/回撤仅8.93%）",
    },
}


# ==================== 基础网络与配置工具 ====================

def resolve_token(cli_token: str | None = None, workspace: Path | None = None) -> str:
    """token 优先级：--token > 环境变量 TUSHARE_TOKEN > 工作区 .env"""
    if cli_token and cli_token.strip():
        return cli_token.strip()
    env_tok = os.getenv("TUSHARE_TOKEN", "").strip()
    if env_tok:
        return env_tok
    search_roots = []
    if workspace:
        search_roots.append(workspace)
    search_roots.append(Path.cwd())
    for root in search_roots:
        env_path = root / ".env"
        if env_path.is_file():
            for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "TUSHARE_TOKEN":
                    tok = v.strip().strip('"').strip("'")
                    if tok:
                        return tok
    return ""


def http_get_text(url: str, headers: dict[str, str] | None = None, timeout: int = 12,
                  encoding: str = "utf-8") -> str:
    req_headers = {"User-Agent": "Mozilla/5.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(encoding, errors="replace")


def ts_query(token: str, api_name: str, params: dict[str, Any],
             fields: str = "", timeout: int = 15) -> list[dict[str, Any]]:
    payload = json.dumps({
        "api_name": api_name,
        "token": token,
        "params": params,
        "fields": fields,
    }).encode("utf-8")
    req = urllib.request.Request(
        TUSHARE_URL,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("code") != 0:
        raise RuntimeError(f"Tushare {api_name} 报错({data.get('code')}): {data.get('msg')}")
    flds = data["data"]["fields"]
    items = data["data"]["items"]
    return [dict(zip(flds, row)) for row in items]


def to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return None if math.isnan(f) or math.isinf(f) else f
    except (TypeError, ValueError):
        return None


def percentile_rank(history: list[float], current: float) -> float | None:
    vals = [v for v in history if v is not None]
    if len(vals) < 10 or current is None:
        return None
    le = sum(1 for v in vals if v <= current)
    return le / len(vals)


def annualized_vol(closes: list[float], window: int) -> float | None:
    """closes 须按时间升序排列"""
    if len(closes) < window + 1:
        return None
    sub = closes[-(window + 1):]
    rets = []
    for i in range(1, len(sub)):
        if sub[i - 1] > 0:
            rets.append(sub[i] / sub[i - 1] - 1.0)
    if len(rets) < max(10, window // 2):
        return None
    return statistics.stdev(rets) * math.sqrt(252.0)


def clamp(v: float, lo: float = -2.0, hi: float = 2.0) -> float:
    return max(lo, min(hi, v))


# ==================== 数据采集模块 ====================

def fetch_cn_bond_yields() -> tuple[list[dict[str, Any]], str | None]:
    """从东方财富公开接口获取中债 10Y / 2Y 国债收益率（按日期升序）"""
    try:
        raw = json.loads(http_get_text(EM_BOND_URL, timeout=12))
        rows = (raw.get("result") or {}).get("data") or []
        parsed = []
        for r in rows:
            d_str = str(r.get("SOLAR_DATE") or "")[:10].replace("-", "")
            y10 = to_float(r.get("EMM00166466"))
            y2 = to_float(r.get("EMM00588704"))
            if len(d_str) == 8 and y10 is not None:
                parsed.append({"date": d_str, "y10": y10, "y2": y2})
        parsed.sort(key=lambda x: x["date"])
        if not parsed:
            return [], "东财中债收益率返回为空"
        return parsed, None
    except Exception as exc:
        return [], f"东财中债收益率拉取失败: {exc}"


def fetch_sina_global_snapshot() -> tuple[dict[str, Any], str | None]:
    """从新浪公开行情获取美元指数 DXY、离岸人民币 USDCNH 及可选 VIX"""
    out: dict[str, Any] = {}
    try:
        txt = http_get_text(
            SINA_GLOBAL_URL,
            headers={"Referer": "https://finance.sina.com.cn"},
            timeout=8,
            encoding="gbk",
        )
        for line in txt.splitlines():
            if '="' not in line:
                continue
            key_part, val_part = line.split('="', 1)
            val_str = val_part.rsplit('"', 1)[0]
            if not val_str:
                continue
            parts = val_str.split(",")
            if key_part.endswith("DINIW") and len(parts) >= 11:
                out["dxy"] = to_float(parts[1])
                out["dxy_prev"] = to_float(parts[3])
                out["dxy_date"] = parts[10]
            elif key_part.endswith("fx_susdcnh") and len(parts) >= 18:
                out["usdcnh"] = to_float(parts[1])
                out["usdcnh_prev"] = to_float(parts[3])
                out["usdcnh_date"] = parts[17]
            elif key_part.endswith("gb_$vix") and len(parts) >= 2:
                v = to_float(parts[1])
                if v is not None:
                    out["vix"] = v
        return out, None
    except Exception as exc:
        return out, f"新浪外盘快照拉取失败(已降级忽略): {exc}"


def fetch_lpr_with_cache(token: str, start_2y: str, end_d: str,
                         cache_dir: Path | None = None) -> tuple[list[dict[str, Any]], str | None]:
    """LPR 每月 20 日才更新且 Tushare 限频 1 次/小时，优先复用 3 天内本地缓存"""
    cache_path = (cache_dir / "lpr_cache.json") if cache_dir else None
    if cache_path and cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            cached_at = dt.datetime.fromisoformat(cached.get("fetched_at", "2000-01-01"))
            if (dt.datetime.now() - cached_at).total_seconds() < 3 * 86400 and cached.get("rows"):
                return cached["rows"], None
        except Exception:
            pass
    try:
        rows = ts_query(token, "shibor_lpr", {"start_date": start_2y, "end_date": end_d}, "date,1y,5y")
        rows.sort(key=lambda x: x["date"])
        if cache_path and rows:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps({"fetched_at": dt.datetime.now().isoformat(), "rows": rows}, ensure_ascii=False),
                encoding="utf-8",
            )
        return rows, None
    except Exception as exc:
        return [], f"国内宏观 shibor_lpr 缺失: {exc}"


def fetch_all_macro_data(token: str, as_of: dt.date, cache_dir: Path | None = None) -> dict[str, Any]:
    """统一拉取四大维度所需的真实宏观与市场数据，并记录数据时点与缺口"""
    end_d = as_of.strftime("%Y%m%d")
    start_5y = (as_of - dt.timedelta(days=365 * 5 + 90)).strftime("%Y%m%d")
    start_2y = (as_of - dt.timedelta(days=365 * 2 + 60)).strftime("%Y%m%d")
    start_1y = (as_of - dt.timedelta(days=400)).strftime("%Y%m%d")
    start_m = (as_of - dt.timedelta(days=365 * 3)).strftime("%Y%m")
    end_m = as_of.strftime("%Y%m")

    gaps: list[str] = []
    bundle: dict[str, Any] = {"as_of_query": end_d, "gaps": gaps}

    # 1. 美债收益率曲线
    try:
        rows = ts_query(token, "us_tycr", {"start_date": start_2y, "end_date": end_d},
                        "date,y2,y10,y30")
        rows.sort(key=lambda x: x["date"])
        bundle["us_tycr"] = rows
    except Exception as exc:
        bundle["us_tycr"] = []
        gaps.append(f"美债收益率(us_tycr)缺失: {exc}")

    # 2. 全球股指（标普500 + 纳斯达克 + 恒生指数）
    bundle["global_idx"] = {}
    for code in ("SPX", "IXIC", "HSI"):
        try:
            rows = ts_query(token, "index_global",
                            {"ts_code": code, "start_date": start_2y, "end_date": end_d},
                            "trade_date,close")
            rows.sort(key=lambda x: x["trade_date"])
            bundle["global_idx"][code] = rows
        except Exception as exc:
            bundle["global_idx"][code] = []
            gaps.append(f"全球指数 {code} 缺失: {exc}")

    # 3. 新浪外盘实时快照（DXY / USDCNH / VIX）
    sina_snap, sina_err = fetch_sina_global_snapshot()
    bundle["sina_global"] = sina_snap
    if sina_err:
        gaps.append(sina_err)

    # 4. 中债收益率曲线（东方财富公开接口）
    cn_bonds, bond_err = fetch_cn_bond_yields()
    bundle["cn_bond"] = cn_bonds
    if bond_err:
        gaps.append(bond_err)

    # 5. 国内流动性：SHIBOR / LPR（带低频缓存防限频）/ M1M2 / 社融 / PMI / PPI / CPI
    lpr_rows, lpr_err = fetch_lpr_with_cache(token, start_2y, end_d, cache_dir=cache_dir)
    bundle["lpr"] = lpr_rows
    if lpr_err:
        gaps.append(lpr_err)

    for key, api, params, fields, sort_col in [
        ("shibor", "shibor", {"start_date": start_1y, "end_date": end_d}, "date,on,1w,3m", "date"),
        ("cn_m", "cn_m", {"start_m": start_m, "end_m": end_m}, "month,m1_yoy,m2_yoy", "month"),
        ("sf_month", "sf_month", {"start_m": start_m, "end_m": end_m}, "month,inc_month,stk_endval", "month"),
        ("cn_pmi", "cn_pmi", {"start_m": start_m, "end_m": end_m}, "month,pmi010000", "month"),
        ("cn_ppi", "cn_ppi", {"start_m": start_m, "end_m": end_m}, "month,ppi_yoy", "month"),
        ("cn_cpi", "cn_cpi", {"start_m": start_m, "end_m": end_m}, "month,nt_yoy", "month"),
    ]:
        try:
            rows = ts_query(token, api, params, fields)
            rows.sort(key=lambda x: x[sort_col])
            bundle[key] = rows
        except Exception as exc:
            bundle[key] = []
            gaps.append(f"国内宏观 {api} 缺失: {exc}")

    # 6. A 股宽基 5 年估值（沪深300 / 中证500 / 创业板）
    bundle["idx_basic"] = {}
    for code in ("000300.SH", "000905.SH", "399006.SZ"):
        try:
            rows = ts_query(token, "index_dailybasic",
                            {"ts_code": code, "start_date": start_5y, "end_date": end_d},
                            "trade_date,pe_ttm,pb")
            rows.sort(key=lambda x: x["trade_date"])
            bundle["idx_basic"][code] = rows
        except Exception as exc:
            bundle["idx_basic"][code] = []
            gaps.append(f"指数估值 {code} 缺失: {exc}")

    # 7. A 股宽基日线（成交额 + 趋势）与跨资产 ETF 日线（国债/黄金/红利低波/创业板）
    bundle["idx_daily"] = {}
    for code in ("000300.SH", "000905.SH", "399006.SZ"):
        try:
            rows = ts_query(token, "index_daily",
                            {"ts_code": code, "start_date": start_1y, "end_date": end_d},
                            "trade_date,close,amount")
            rows.sort(key=lambda x: x["trade_date"])
            bundle["idx_daily"][code] = rows
        except Exception as exc:
            bundle["idx_daily"][code] = []
            gaps.append(f"指数日线 {code} 缺失: {exc}")

    bundle["etf_daily"] = {}
    for code in ("511010.SH", "518880.SH", "512890.SH"):
        try:
            rows = ts_query(token, "fund_daily",
                            {"ts_code": code, "start_date": start_1y, "end_date": end_d},
                            "trade_date,close")
            rows.sort(key=lambda x: x["trade_date"])
            bundle["etf_daily"][code] = rows
        except Exception as exc:
            bundle["etf_daily"][code] = []
            gaps.append(f"ETF日线 {code} 缺失: {exc}")

    return bundle


# ==================== 四维定量打分引擎（纯函数，便于单测） ====================

def score_global_risk(bundle: dict[str, Any]) -> dict[str, Any]:
    """维度一：全球市场风险与流动性，输出得分 [-2, +2] 与明细证据"""
    score = 0.0
    notes: list[str] = []
    metrics: dict[str, Any] = {}

    us_rows = bundle.get("us_tycr") or []
    if us_rows:
        last = us_rows[-1]
        y10 = to_float(last.get("y10"))
        y2 = to_float(last.get("y2"))
        metrics["us10y"] = y10
        metrics["us2y"] = y2
        metrics["us_date"] = last.get("date")
        if y10 is not None:
            # 绝对利率水平：全球无风险利率高企压制成长估值
            if y10 >= 4.8:
                score -= 0.7
                notes.append(f"10Y美债 {y10:.2f}% 处于高位压制区间(-0.7)")
            elif y10 >= 4.2:
                score -= 0.25
                notes.append(f"10Y美债 {y10:.2f}% 中性偏高(-0.25)")
            elif y10 <= 3.5:
                score += 0.5
                notes.append(f"10Y美债 {y10:.2f}% 处于宽松友好区间(+0.5)")
            else:
                notes.append(f"10Y美债 {y10:.2f}% 中性(0.0)")

            # 近 60 交易日利率变化（边际收紧 vs 边际放松）
            if len(us_rows) >= 61:
                y10_prev = to_float(us_rows[-61].get("y10"))
                if y10_prev is not None:
                    chg_bp = (y10 - y10_prev) * 100.0
                    metrics["us10y_60d_bp"] = round(chg_bp, 1)
                    if chg_bp >= 45:
                        score -= 0.6
                        notes.append(f"10Y美债近60日急升 +{chg_bp:.0f}bp，全球紧缩冲击(-0.6)")
                    elif chg_bp <= -35:
                        score += 0.5
                        notes.append(f"10Y美债近60日回落 {chg_bp:.0f}bp，流动性边际改善(+0.5)")
                    else:
                        notes.append(f"10Y美债近60日变动 {chg_bp:+.0f}bp，边际平稳(0.0)")

        if y10 is not None and y2 is not None:
            curve_bp = (y10 - y2) * 100.0
            metrics["us_10y_2y_bp"] = round(curve_bp, 1)
            if curve_bp < -20:
                score -= 0.3
                notes.append(f"美债10Y-2Y倒挂 {curve_bp:.0f}bp，衰退预警(-0.3)")

    # 全球股指波动率与趋势（SPX 作为全球风险资产体温计）
    spx_rows = (bundle.get("global_idx") or {}).get("SPX") or []
    spx_closes = [to_float(r.get("close")) for r in spx_rows]
    spx_closes = [c for c in spx_closes if c is not None]
    if len(spx_closes) >= 65:
        vol20 = annualized_vol(spx_closes, 20)
        ma60 = statistics.mean(spx_closes[-60:])
        above_ma60 = spx_closes[-1] >= ma60
        metrics["spx_close"] = round(spx_closes[-1], 2)
        metrics["spx_date"] = spx_rows[-1].get("trade_date")
        metrics["spx_vol20"] = round(vol20 * 100, 1) if vol20 is not None else None
        metrics["spx_above_ma60"] = above_ma60

        if vol20 is not None:
            if vol20 >= 0.22:
                score -= 0.7
                notes.append(f"标普500近20日年化波动 {vol20*100:.1f}% 偏高，全球避险升温(-0.7)")
            elif vol20 <= 0.14:
                score += 0.4
                notes.append(f"标普500近20日年化波动 {vol20*100:.1f}% 低波平稳(+0.4)")
            else:
                notes.append(f"标普500近20日年化波动 {vol20*100:.1f}% 中性(0.0)")

        if above_ma60:
            score += 0.35
            notes.append("标普500站上MA60，外盘趋势偏多(+0.35)")
        else:
            score -= 0.45
            notes.append("标普500跌破MA60，外盘趋势走弱(-0.45)")

    # 美元指数 DXY & 可选 VIX
    sina = bundle.get("sina_global") or {}
    dxy = sina.get("dxy")
    if dxy is not None:
        metrics["dxy"] = round(dxy, 2)
        metrics["dxy_date"] = sina.get("dxy_date")
        if dxy >= 106.0:
            score -= 0.4
            notes.append(f"美元指数 {dxy:.2f} 偏强，压制新兴市场资金(-0.4)")
        elif dxy <= 100.0:
            score += 0.4
            notes.append(f"美元指数 {dxy:.2f} 偏弱，利好新兴市场回流(+0.4)")
        else:
            notes.append(f"美元指数 {dxy:.2f} 中性区间(0.0)")
    if sina.get("usdcnh") is not None:
        metrics["usdcnh"] = round(sina["usdcnh"], 4)
    if sina.get("vix") is not None:
        vix = sina["vix"]
        metrics["vix"] = round(vix, 2)
        if vix >= 25:
            score -= 0.5
            notes.append(f"VIX {vix:.1f} 处于恐慌区(-0.5)")
        elif vix <= 18:
            score += 0.3
            notes.append(f"VIX {vix:.1f} 处于平静区(+0.3)")

    # 中美 10Y 利差（补充外部汇率约束观察）
    cn_bonds = bundle.get("cn_bond") or []
    if cn_bonds and metrics.get("us10y") is not None:
        cn10y = cn_bonds[-1]["y10"]
        metrics["cn10y"] = round(cn10y, 3)
        metrics["cn_bond_date"] = cn_bonds[-1]["date"]
        metrics["cn_us_10y_spread_bp"] = round((cn10y - metrics["us10y"]) * 100.0, 1)

    final_score = round(clamp(score), 2)
    return {"name": "全球风险与流动性", "score": final_score, "metrics": metrics, "notes": notes}


def score_china_liquidity(bundle: dict[str, Any]) -> dict[str, Any]:
    """维度二：国内流动性与信用周期，输出得分 [-2, +2] 与明细证据"""
    score = 0.0
    notes: list[str] = []
    metrics: dict[str, Any] = {}

    # 1) 银行间短端利率 SHIBOR 隔夜/7天
    shibor_rows = bundle.get("shibor") or []
    if shibor_rows:
        last = shibor_rows[-1]
        on_rate = to_float(last.get("on"))
        w1_rate = to_float(last.get("1w"))
        metrics["shibor_on"] = on_rate
        metrics["shibor_1w"] = w1_rate
        metrics["shibor_date"] = last.get("date")
        hist_1w = [to_float(r.get("1w")) for r in shibor_rows[-250:]]
        hist_1w = [x for x in hist_1w if x is not None]
        if w1_rate is not None:
            avg_1w = statistics.mean(hist_1w) if hist_1w else w1_rate
            metrics["shibor_1w_1y_avg"] = round(avg_1w, 3)
            if w1_rate <= 1.6 and w1_rate <= avg_1w + 0.05:
                score += 0.5
                notes.append(f"SHIBOR 1W {w1_rate:.2f}%（1年均 {avg_1w:.2f}%），银行间资金充裕(+0.5)")
            elif w1_rate >= 2.2 or w1_rate > avg_1w + 0.35:
                score -= 0.6
                notes.append(f"SHIBOR 1W {w1_rate:.2f}% 显著收紧(-0.6)")
            else:
                score += 0.15
                notes.append(f"SHIBOR 1W {w1_rate:.2f}% 中性偏松(+0.15)")

    lpr_rows = bundle.get("lpr") or []
    if lpr_rows:
        metrics["lpr_1y"] = to_float(lpr_rows[-1].get("1y"))
        metrics["lpr_5y"] = to_float(lpr_rows[-1].get("5y"))
        metrics["lpr_date"] = lpr_rows[-1].get("date")

    # 2) M1 - M2 剪刀差及其近 3 个月边际改善
    m_rows = bundle.get("cn_m") or []
    if m_rows:
        last = m_rows[-1]
        m1 = to_float(last.get("m1_yoy"))
        m2 = to_float(last.get("m2_yoy"))
        metrics["m1_yoy"] = m1
        metrics["m2_yoy"] = m2
        metrics["m_month"] = last.get("month")
        if m1 is not None and m2 is not None:
            gap = m1 - m2
            metrics["m1_m2_gap"] = round(gap, 2)
            # 水平判断
            if gap >= 0.0:
                score += 0.6
                notes.append(f"M1-M2 剪刀差 {gap:+.2f}% 转正，实体资金高度活化(+0.6)")
            elif gap >= -3.5:
                score += 0.1
                notes.append(f"M1-M2 剪刀差 {gap:+.2f}%（M1 {m1:.1f}% / M2 {m2:.1f}%）温和偏弱(+0.1)")
            else:
                score -= 0.6
                notes.append(f"M1-M2 剪刀差 {gap:+.2f}% 深度负值，货币空转(-0.6)")
            # 近 3 个月边际趋势
            if len(m_rows) >= 4:
                prev = m_rows[-4]
                pm1, pm2 = to_float(prev.get("m1_yoy")), to_float(prev.get("m2_yoy"))
                if pm1 is not None and pm2 is not None:
                    delta_gap = gap - (pm1 - pm2)
                    metrics["m1_m2_gap_3m_chg"] = round(delta_gap, 2)
                    if delta_gap >= 1.0:
                        score += 0.45
                        notes.append(f"M1-M2 近3月走阔 {delta_gap:+.2f}pp，信用活化改善(+0.45)")
                    elif delta_gap <= -1.0:
                        score -= 0.45
                        notes.append(f"M1-M2 近3月收窄 {delta_gap:+.2f}pp，资金活化走弱(-0.45)")

    # 3) 社融存量同比（边际趋势）
    sf_rows = bundle.get("sf_month") or []
    if sf_rows:
        last_sf = sf_rows[-1]
        metrics["sf_month"] = last_sf.get("month")
        metrics["sf_inc"] = to_float(last_sf.get("inc_month"))
        metrics["sf_stock"] = to_float(last_sf.get("stk_endval"))

    # 4) 制造业 PMI & PPI/CPI 景气交叉验证
    pmi_rows = bundle.get("cn_pmi") or []
    if pmi_rows:
        pmi = to_float(pmi_rows[-1].get("pmi010000"))
        metrics["pmi"] = pmi
        metrics["pmi_month"] = pmi_rows[-1].get("month")
        if pmi is not None:
            if pmi >= 50.5:
                score += 0.45
                notes.append(f"制造业PMI {pmi:.1f} 明显扩张(+0.45)")
            elif pmi >= 49.5:
                notes.append(f"制造业PMI {pmi:.1f} 荣枯线附近震荡(0.0)")
            else:
                score -= 0.45
                notes.append(f"制造业PMI {pmi:.1f} 位于荣枯线下偏弱(-0.45)")

    ppi_rows = bundle.get("cn_ppi") or []
    if ppi_rows:
        ppi = to_float(ppi_rows[-1].get("ppi_yoy"))
        metrics["ppi_yoy"] = ppi
        metrics["ppi_month"] = ppi_rows[-1].get("month")
        if ppi is not None:
            if ppi > 4.5:
                score -= 0.25
                notes.append(f"PPI同比 +{ppi:.1f}% 偏热，需防上游成本挤压与政策约束(-0.25)")
            elif ppi < -2.0:
                score -= 0.3
                notes.append(f"PPI同比 {ppi:.1f}% 深度通缩，压制企业盈利(-0.3)")
            else:
                score += 0.2
                notes.append(f"PPI同比 {ppi:+.1f}% 温和盈利区间(+0.2)")

    cpi_rows = bundle.get("cn_cpi") or []
    if cpi_rows:
        metrics["cpi_yoy"] = to_float(cpi_rows[-1].get("nt_yoy"))
        metrics["cpi_month"] = cpi_rows[-1].get("month")

    final_score = round(clamp(score), 2)
    return {"name": "国内流动性与信用", "score": final_score, "metrics": metrics, "notes": notes}


def score_valuation_erp(bundle: dict[str, Any]) -> dict[str, Any]:
    """维度三：A股估值水位与股权风险溢价 ERP，输出得分 [-2, +2] 与明细证据"""
    score = 0.0
    notes: list[str] = []
    metrics: dict[str, Any] = {}

    idx_basic = bundle.get("idx_basic") or {}
    pe_pcts: list[float] = []

    for code, label in (("000300.SH", "沪深300"), ("000905.SH", "中证500"), ("399006.SZ", "创业板指")):
        rows = idx_basic.get(code) or []
        pes = [to_float(r.get("pe_ttm")) for r in rows]
        pes = [p for p in pes if p is not None and p > 0]
        pbs = [to_float(r.get("pb")) for r in rows]
        pbs = [p for p in pbs if p is not None and p > 0]
        if pes:
            cur_pe = pes[-1]
            pct = percentile_rank(pes, cur_pe)
            cur_pb = pbs[-1] if pbs else None
            pb_pct = percentile_rank(pbs, cur_pb) if cur_pb is not None else None
            metrics[code] = {
                "name": label,
                "date": rows[-1].get("trade_date"),
                "pe_ttm": round(cur_pe, 2),
                "pe_5y_pct": round(pct * 100, 1) if pct is not None else None,
                "pb": round(cur_pb, 2) if cur_pb is not None else None,
                "pb_5y_pct": round(pb_pct * 100, 1) if pb_pct is not None else None,
            }
            if pct is not None:
                pe_pcts.append(pct)

    # 1) 三大宽基 5 年 PE_TTM 分位均值
    if pe_pcts:
        avg_pe_pct = statistics.mean(pe_pcts)
        metrics["avg_pe_5y_pct"] = round(avg_pe_pct * 100, 1)
        if avg_pe_pct <= 0.25:
            score += 0.9
            notes.append(f"宽基5年PE均值分位 {avg_pe_pct*100:.1f}% 处于极低估安全区(+0.9)")
        elif avg_pe_pct <= 0.45:
            score += 0.4
            notes.append(f"宽基5年PE均值分位 {avg_pe_pct*100:.1f}% 偏低估(+0.4)")
        elif avg_pe_pct >= 0.78:
            score -= 1.0
            notes.append(f"宽基5年PE均值分位 {avg_pe_pct*100:.1f}% 偏高，存在明显估值回归压力(-1.0)")
        elif avg_pe_pct >= 0.65:
            score -= 0.45
            notes.append(f"宽基5年PE均值分位 {avg_pe_pct*100:.1f}% 偏贵(-0.45)")
        else:
            notes.append(f"宽基5年PE均值分位 {avg_pe_pct*100:.1f}% 中性合理(0.0)")

    # 2) 沪深 300 股权风险溢价 ERP = 1/PE_TTM - 中债10Y收益率（含历史分位）
    hs300_rows = idx_basic.get("000300.SH") or []
    cn_bonds = bundle.get("cn_bond") or []
    if hs300_rows and cn_bonds:
        bond_map = {b["date"]: b["y10"] for b in cn_bonds}
        erp_series: list[float] = []
        last_bond = cn_bonds[0]["y10"]
        for r in hs300_rows:
            d = r["trade_date"]
            if d in bond_map:
                last_bond = bond_map[d]
            pe = to_float(r.get("pe_ttm"))
            if pe and pe > 0:
                erp_series.append((100.0 / pe) - last_bond)
        if erp_series:
            cur_erp = erp_series[-1]
            erp_pct = percentile_rank(erp_series, cur_erp)
            metrics["hs300_erp_pct_pt"] = round(cur_erp, 2)
            metrics["hs300_erp_5y_pct"] = round(erp_pct * 100, 1) if erp_pct is not None else None
            if erp_pct is not None:
                if erp_pct >= 0.75:
                    score += 0.9
                    notes.append(f"沪深300 ERP {cur_erp:.2f}%（5年分位 {erp_pct*100:.1f}%），股相对债极具性价比(+0.9)")
                elif erp_pct >= 0.55:
                    score += 0.4
                    notes.append(f"沪深300 ERP {cur_erp:.2f}%（5年分位 {erp_pct*100:.1f}%），股债性价比偏优(+0.4)")
                elif erp_pct <= 0.25:
                    score -= 0.9
                    notes.append(f"沪深300 ERP {cur_erp:.2f}%（5年分位 {erp_pct*100:.1f}%），股票相对国债偏贵(-0.9)")
                else:
                    notes.append(f"沪深300 ERP {cur_erp:.2f}%（5年分位 {erp_pct*100:.1f}%），股债性价比中性(0.0)")

    final_score = round(clamp(score), 2)
    return {"name": "A股估值与ERP", "score": final_score, "metrics": metrics, "notes": notes}


def score_cross_asset(bundle: dict[str, Any]) -> dict[str, Any]:
    """维度四：跨资产风险偏好与趋势确认（防低估左侧接飞刀），输出得分 [-2, +2]"""
    score = 0.0
    notes: list[str] = []
    metrics: dict[str, Any] = {}

    idx_daily = bundle.get("idx_daily") or {}
    etf_daily = bundle.get("etf_daily") or {}

    # 1) 沪深 300 趋势确认（站上/跌破 MA60 & MA120）
    hs300 = idx_daily.get("000300.SH") or []
    closes_300 = [to_float(r.get("close")) for r in hs300]
    closes_300 = [c for c in closes_300 if c is not None]
    if len(closes_300) >= 121:
        c_now = closes_300[-1]
        ma60 = statistics.mean(closes_300[-60:])
        ma120 = statistics.mean(closes_300[-120:])
        metrics["hs300_close"] = round(c_now, 2)
        metrics["hs300_date"] = hs300[-1].get("trade_date")
        metrics["hs300_above_ma60"] = c_now >= ma60
        metrics["hs300_above_ma120"] = c_now >= ma120
        if c_now >= ma60 and c_now >= ma120:
            score += 0.65
            notes.append("沪深300同时站上MA60与MA120，中期趋势向好(+0.65)")
        elif c_now < ma60 and c_now < ma120:
            score -= 0.75
            notes.append("沪深300跌破MA60与MA120，防范低估值左侧接飞刀(-0.75)")
        else:
            notes.append("沪深300处于MA60/MA120之间震荡(0.0)")

    # 2) A股成交活跃度（沪深300 + 中证500 近20日均额 / 近1年均额）
    amts_300 = [to_float(r.get("amount")) or 0.0 for r in hs300]
    amts_500 = [to_float(r.get("amount")) or 0.0 for r in (idx_daily.get("000905.SH") or [])]
    if len(amts_300) >= 120 and len(amts_500) >= 120:
        n = min(len(amts_300), len(amts_500))
        tot = [amts_300[-n + i] + amts_500[-n + i] for i in range(n)]
        avg20 = statistics.mean(tot[-20:])
        avg1y = statistics.mean(tot[-min(n, 240):])
        if avg1y > 0:
            ratio = avg20 / avg1y
            metrics["turnover_20d_vs_1y"] = round(ratio, 2)
            if ratio >= 1.15:
                score += 0.45
                notes.append(f"300+500近20日成交额为1年均值的 {ratio:.2f}x，交投活跃(+0.45)")
            elif ratio <= 0.80:
                score -= 0.45
                notes.append(f"300+500近20日成交额仅为1年均值的 {ratio:.2f}x，交投萎缩(-0.45)")
            else:
                notes.append(f"300+500近20日成交额为1年均值的 {ratio:.2f}x，交投平稳(0.0)")

    # 3) 跨资产 60 日相对强弱：风险资产（沪深300+创业板）vs 避险防御（国债+黄金+红利低波）
    def ret60(rows: list[dict[str, Any]]) -> float | None:
        cs = [to_float(r.get("close")) for r in rows]
        cs = [c for c in cs if c is not None and c > 0]
        if len(cs) < 61:
            return None
        return cs[-1] / cs[-61] - 1.0

    r_300 = ret60(hs300)
    r_cyb = ret60(idx_daily.get("399006.SZ") or [])
    r_bond = ret60(etf_daily.get("511010.SH") or [])
    r_gold = ret60(etf_daily.get("518880.SH") or [])
    r_div = ret60(etf_daily.get("512890.SH") or [])

    risk_list = [x for x in (r_300, r_cyb) if x is not None]
    safe_list = [x for x in (r_bond, r_gold) if x is not None]
    if risk_list and safe_list:
        r_risk = statistics.mean(risk_list)
        r_safe = statistics.mean(safe_list)
        spread = (r_risk - r_safe) * 100.0
        metrics["risk_60d_pct"] = round(r_risk * 100, 2)
        metrics["safe_60d_pct"] = round(r_safe * 100, 2)
        metrics["risk_minus_safe_60d_pp"] = round(spread, 2)
        if r_div is not None:
            metrics["div_lowvol_60d_pct"] = round(r_div * 100, 2)
        if spread >= 4.0:
            score += 0.65
            notes.append(f"近60日风险资产跑赢避险(国债+黄金) {spread:+.1f}pp，Risk-On(+0.65)")
        elif spread <= -4.0:
            score -= 0.65
            notes.append(f"近60日避险(国债+黄金)跑赢股市 {-spread:+.1f}pp，Risk-Off(-0.65)")
        else:
            notes.append(f"近60日风险资产相对避险差 {spread:+.1f}pp，风格均衡(0.0)")

    final_score = round(clamp(score), 2)
    return {"name": "跨资产风险偏好", "score": final_score, "metrics": metrics, "notes": notes}


def evaluate_macro_regime(bundle: dict[str, Any]) -> dict[str, Any]:
    """汇总四大维度并输出最终投资风格档位与哑铃配比建议"""
    d_global = score_global_risk(bundle)
    d_china = score_china_liquidity(bundle)
    d_val = score_valuation_erp(bundle)
    d_cross = score_cross_asset(bundle)

    dims = {
        "global_risk": d_global,
        "china_liquidity": d_china,
        "valuation_erp": d_val,
        "cross_asset": d_cross,
    }
    total_score = round(
        sum(dims[k]["score"] * DIM_WEIGHTS[k] for k in DIM_WEIGHTS),
        2,
    )

    if total_score >= 0.45:
        regime_key = "offense"
    elif total_score <= -0.45:
        regime_key = "defense"
    else:
        regime_key = "balanced"

    # 额外硬风险提示：若估值明显偏贵且趋势走弱，或全球风险维度触发深度红灯，则给出降档警示
    warnings: list[str] = []
    if d_global["score"] <= -1.0:
        warnings.append("全球风险与流动性亮红灯（得分≤-1.0），建议人工复核外盘关税/利率/地缘事件，必要时手动下调一档。")
    if d_val["score"] <= -0.8:
        warnings.append("A股估值水位偏贵/ERP偏低（得分≤-0.8），存在估值回归压力，切勿盲目加杠杆追高。")
    if d_val["score"] >= 0.6 and d_cross["score"] <= -0.6:
        warnings.append("估值便宜但趋势未企稳（低估+下行），警惕左侧接飞刀，建议以均衡/防御档等待右侧确认。")

    return {
        "as_of": bundle.get("as_of_query"),
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_score": total_score,
        "regime_key": regime_key,
        "regime": REGIME_BANDS[regime_key],
        "dimensions": dims,
        "warnings": warnings,
        "gaps": bundle.get("gaps") or [],
    }


# ==================== 报告与摘要渲染 ====================

def render_markdown_report(result: dict[str, Any]) -> str:
    reg = result["regime"]
    dims = result["dimensions"]
    lines = [
        f"# 宏观风格、流动性与估值诊断报告（{result['as_of']}）",
        "",
        f"> 生成时间：{result['generated_at']} ｜ 仅供研究参考，不构成投资建议。",
        "",
        "## 一、核心结论与哑铃档位建议",
        "",
        f"- **综合宏观得分**：`{result['total_score']:+.2f}`（范围 `-2.00 ~ +2.00`）",
        f"- **当期投资风格**：**{reg['label']}**",
        f"- **建议哑铃配比**：进攻腿 `{reg['offense_range']}`（`etf-rotation` / `momentum-rotation`） + 防守腿 `{reg['defensive_range']}`（铁三角 / FCF 价值）",
        f"- **基准参考**：{reg['recommended_split']}",
        "",
        "## 二、四维分项得分",
        "",
        "| 维度 | 权重 | 得分 (`-2 ~ +2`) | 状态 |",
        "|---|---:|---:|---|",
    ]
    for k, w in DIM_WEIGHTS.items():
        d = dims[k]
        sc = d["score"]
        tag = "顺风偏攻" if sc >= 0.45 else ("逆风偏守" if sc <= -0.45 else "中性平衡")
        lines.append(f"| {d['name']} | {int(w*100)}% | `{sc:+.2f}` | {tag} |")

    if result["warnings"]:
        lines.extend(["", "## 三、风控与错配警示", ""])
        for w in result["warnings"]:
            lines.append(f"- ⚠️ {w}")

    lines.extend(["", "## 四、分维度核心数据与判断依据", ""])

    # 1. 全球
    gm = dims["global_risk"]["metrics"]
    lines.append("### 1. 全球市场风险与流动性")
    lines.append(
        f"- 美债收益率（{gm.get('us_date', 'N/A')}）：10Y `{gm.get('us10y', 'N/A')}%` / 2Y `{gm.get('us2y', 'N/A')}%` "
        f"/ 10Y-2Y利差 `{gm.get('us_10y_2y_bp', 'N/A')}bp` / 近60日10Y变动 `{gm.get('us10y_60d_bp', 'N/A')}bp`"
    )
    lines.append(
        f"- 中债10Y（{gm.get('cn_bond_date', 'N/A')}）：`{gm.get('cn10y', 'N/A')}%` ｜ 中美10Y利差：`{gm.get('cn_us_10y_spread_bp', 'N/A')}bp`"
    )
    lines.append(
        f"- 外盘与汇率：标普500 `{gm.get('spx_close', 'N/A')}`（{gm.get('spx_date', 'N/A')}，20日年化波 `{gm.get('spx_vol20', 'N/A')}%`）"
        f"｜ 美元指数 DXY `{gm.get('dxy', 'N/A')}`（{gm.get('dxy_date', 'N/A')}）｜ 离岸人民币 `{gm.get('usdcnh', 'N/A')}`"
    )
    for n in dims["global_risk"]["notes"]:
        lines.append(f"  - {n}")
    lines.append("")

    # 2. 国内流动性
    cm = dims["china_liquidity"]["metrics"]
    lines.append("### 2. 国内流动性与信用周期")
    lines.append(
        f"- 资金利率：SHIBOR隔夜 `{cm.get('shibor_on', 'N/A')}%` / 1W `{cm.get('shibor_1w', 'N/A')}%`（{cm.get('shibor_date', 'N/A')}）"
        f"｜ LPR 1Y `{cm.get('lpr_1y', 'N/A')}%` / 5Y `{cm.get('lpr_5y', 'N/A')}%`（{cm.get('lpr_date', 'N/A')}）"
    )
    lines.append(
        f"- 货币与信用：M1同比 `{cm.get('m1_yoy', 'N/A')}%` / M2同比 `{cm.get('m2_yoy', 'N/A')}%` "
        f"/ M1-M2剪刀差 `{cm.get('m1_m2_gap', 'N/A')}%`（{cm.get('m_month', 'N/A')}）"
        f"｜ 社融单月增量 `{cm.get('sf_inc', 'N/A')}亿`（{cm.get('sf_month', 'N/A')}）"
    )
    lines.append(
        f"- 经济与通胀：制造业PMI `{cm.get('pmi', 'N/A')}`（{cm.get('pmi_month', 'N/A')}）"
        f"｜ PPI同比 `{cm.get('ppi_yoy', 'N/A')}%`（{cm.get('ppi_month', 'N/A')}）"
        f"｜ CPI同比 `{cm.get('cpi_yoy', 'N/A')}%`（{cm.get('cpi_month', 'N/A')}）"
    )
    for n in dims["china_liquidity"]["notes"]:
        lines.append(f"  - {n}")
    lines.append("")

    # 3. 估值与 ERP
    vm = dims["valuation_erp"]["metrics"]
    lines.append("### 3. A股估值水位与股权风险溢价（ERP）")
    lines.append(
        f"- 沪深300 ERP：`{vm.get('hs300_erp_pct_pt', 'N/A')}%`（近5年分位 `{vm.get('hs300_erp_5y_pct', 'N/A')}%`）"
        f"｜ 三大宽基5年PE均值分位：`{vm.get('avg_pe_5y_pct', 'N/A')}%`"
    )
    lines.append("")
    lines.append("| 宽基指数 | 数据日期 | PE_TTM | 5年PE分位 | PB | 5年PB分位 |")
    lines.append("|---|---|---:|---:|---:|---:|")
    for code in ("000300.SH", "000905.SH", "399006.SZ"):
        item = vm.get(code)
        if item:
            lines.append(
                f"| {item['name']} (`{code}`) | {item['date']} | {item['pe_ttm']} | "
                f"{item['pe_5y_pct']}% | {item['pb']} | {item['pb_5y_pct']}% |"
            )
    lines.append("")
    for n in dims["valuation_erp"]["notes"]:
        lines.append(f"  - {n}")
    lines.append("")

    # 4. 跨资产交叉验证
    xm = dims["cross_asset"]["metrics"]
    lines.append("### 4. 跨资产风险偏好与趋势确认")
    lines.append(
        f"- 沪深300（{xm.get('hs300_date', 'N/A')}）：`{xm.get('hs300_close', 'N/A')}` "
        f"｜ 站上MA60=`{xm.get('hs300_above_ma60', 'N/A')}` ｜ 站上MA120=`{xm.get('hs300_above_ma120', 'N/A')}`"
        f" ｜ 20日/1年成交额比=`{xm.get('turnover_20d_vs_1y', 'N/A')}x`"
    )
    lines.append(
        f"- 近60日跨资产表现：风险资产(300+创业板) `{xm.get('risk_60d_pct', 'N/A')}%` vs "
        f"避险资产(国债+黄金) `{xm.get('safe_60d_pct', 'N/A')}%`（差值 `{xm.get('risk_minus_safe_60d_pp', 'N/A')}pp`）"
        f"｜ 红利低波(512890) `{xm.get('div_lowvol_60d_pct', 'N/A')}%`"
    )
    for n in dims["cross_asset"]["notes"]:
        lines.append(f"  - {n}")
    lines.append("")

    lines.extend([
        "## 五、外生宏观事件人工复核清单（定量之外的降档开关）",
        "",
        "定量数据仅反映已定价事实，请人工核对以下 4 项外生不确定性（若 ≥2 项处于高不确定/未落地状态，建议在定量档位基础上**手动下调一档**）：",
        "1. **全球关税与贸易政策**：是否存在尚未落地的新一轮关税/制裁博弈？",
        "2. **主要央行货币路径**：美联储/欧央行/日央行议息路径是否出现超预期转向？",
        "3. **重大地缘冲突**：是否存在升级风险并传导至能源、航运或通胀预期？",
        "4. **国内政策与重要会议**：是否存在关键财政/化债/产业政策窗口前的预期博弈？",
    ])

    if result["gaps"]:
        lines.extend(["", "## 六、数据缺口与降级说明", ""])
        for g in result["gaps"]:
            lines.append(f"- {g}")

    return "\n".join(lines) + "\n"


def print_console_summary(result: dict[str, Any], report_path: Path | None) -> None:
    reg = result["regime"]
    dims = result["dimensions"]
    print(f"=== 宏观风格与哑铃档位评估（{result['as_of']}）===")
    print(f"综合得分: {result['total_score']:+.2f}  |  投资风格: {reg['label']}")
    print(f"建议配比: 进攻腿 {reg['offense_range']} + 防守腿 {reg['defensive_range']}")
    print("-" * 64)
    for k, w in DIM_WEIGHTS.items():
        d = dims[k]
        print(f"  {d['name']:<10} (权重{int(w*100):>2}%): {d['score']:+.2f}")
    if result["warnings"]:
        print("-" * 64)
        for w in result["warnings"]:
            print(f"  ⚠️ {w}")
    if result["gaps"]:
        print("-" * 64)
        print(f"  [数据缺口/降级] {len(result['gaps'])} 项（详见报告）")
    if report_path:
        print("-" * 64)
        print(f"详细报告: {report_path}")


# ==================== CLI 入口 ====================

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="宏观风格、流动性与估值分析工具（macro-regime）"
    )
    parser.add_argument("--token", default=None, help="Tushare token（不传则读环境变量或 .env）")
    parser.add_argument("--date", default=None, help="评估基准日期 YYYY-MM-DD（默认今日）")
    parser.add_argument("--output-dir", default="output/macro-regime", help="报告与状态输出目录")
    parser.add_argument("--dry-run", action="store_true", help="仅打印结论，不写报告与 state.json")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出完整评估结果")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token = resolve_token(args.token)
    if not token:
        print("错误：未找到 TUSHARE_TOKEN。请通过 --token、环境变量或工作区 .env 配置后再运行。",
              file=sys.stderr)
        return 2

    if args.date:
        try:
            as_of = dt.date.fromisoformat(args.date)
        except ValueError:
            print(f"错误：日期格式须为 YYYY-MM-DD，当前输入: {args.date}", file=sys.stderr)
            return 1
    else:
        as_of = dt.date.today()

    try:
        cache_dir = None if args.dry_run else Path(args.output_dir)
        bundle = fetch_all_macro_data(token, as_of, cache_dir=cache_dir)
    except Exception as exc:
        print(f"错误：宏观数据拉取失败: {exc}", file=sys.stderr)
        return 1

    result = evaluate_macro_regime(bundle)
    report_path: Path | None = None

    if not args.dry_run:
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        ts_tag = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = out_dir / f"report_{ts_tag}.md"
        report_path.write_text(render_markdown_report(result), encoding="utf-8")
        state_path = out_dir / "state.json"
        state_payload = {
            "as_of": result["as_of"],
            "generated_at": result["generated_at"],
            "total_score": result["total_score"],
            "regime_key": result["regime_key"],
            "regime_label": result["regime"]["label"],
            "offense_range": result["regime"]["offense_range"],
            "defensive_range": result["regime"]["defensive_range"],
            "dim_scores": {k: v["score"] for k, v in result["dimensions"].items()},
            "warnings": result["warnings"],
            "report_file": str(report_path),
        }
        state_path.write_text(json.dumps(state_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_console_summary(result, report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
