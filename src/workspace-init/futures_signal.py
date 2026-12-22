"""商品期货近/中/远期多空信号引擎（futures-signal）：自包含单文件纯标准库脚本。

与 momentum_strategy.py / etf_rotation_strategy.py 同一分发模式：随插件包分发，
面板场景由投研工具预置到目标工作区 scripts/ 供 agent 直接执行，零第三方依赖
（argparse / datetime / json / math / os / pathlib / statistics / sys / time / urllib）。

**方法论与实证依据（2010–2026 20 品种、3bps/边、严格零前视回测验证）**
把「三周期投研展示（近/中/远全景）」与「实盘仓位权重引擎（--profile）」解耦：
- 三周期投研视角始终完整输出：
  1. 近期（数日 ~ 4 周）：Donchian(20/10) + KAMA 双线(10/40) + 5/20 日 OI 变动与 20 日波动率；
  2. 中期（1 ~ 6 个月）：Goulding 双周期状态机(12M/2M) + 零前视期限结构 Carry_EMA20（ln(F_near/F_far)/ΔT_years，clip(EMA20/10%, -1, +1)），并标出趋势与 Carry 背离；
  3. 远期（6 个月 ~ 2 年+）：Baltas TREND(252) 连续 t 值 + 近 3 年复权价/Carry 分位赔率参考。
- 实盘仓位引擎（--profile）与频率/缓冲带（2010-01 ~ 2026-11-06，3bps/边，净额抵消口径）：
  - `core2_rp`（默认）：两腿等风险（35% KAMA双线 + 65% Carry_EMA20）→ 夏普 1.37（OOS 1.26）、回撤 5.33%、换手 8.1x、17/17 正年；
  - `core2_eq`：两腿资金等权（50% KAMA双线 + 50% Carry_EMA20）→ 夏普 1.32（OOS 1.19）、Calmar 0.99、换手 9.7x；
  - `core3`：精简三腿等权（KAMA + Goulding + Carry）→ 夏普 1.18（OOS 1.05）、17/17 正年；
  - `full`：四维三周期全景（15% Donchian + 20% KAMA + 20% Goulding + 25% Carry + 20% Baltas）→ 夏普 1.11（OOS 1.01）、回撤 5.12%。
  - 调仓节奏：支持日频 + 20% 换手缓冲带（默认 `--rebalance-buffer 0.20`，降换手 25%~30%、10bps 高成本下夏普反升）或周频（每周五运行）。

**数据与工程硬约束**
- 收益拼接严格采用 fut_mapping + 单合约 fut_daily，换月日取新主力自身日涨跌复利连乘，
  彻底剔除主力连续换月跳空；并绕开郑商所历史 pre_close == close 缺陷。
- 期限结构 Carry 只用当日已挂牌且未进交割月(d_month > trade_date[:6])、oi>=100 的合约，
  优先主力为 near、到期晚于主力的最大持仓合约为 far，严格零前视。
- 仓单快照（fut_wsr）作为辅助风控信息，接口异常时优雅降级标注缺口，不阻断主流程。
- 退出码：0=成功；2=token 缺失或数据门禁 fail-closed；3=网络/接口持续失败。

**用法**
  # 1) 一键增量刷库 + 出预注册 standard 38 品种三周期多空信号报告（默认）
  python futures_signal.py
  # 也可选择 core20 / emerging / all_active；显式 --codes 优先
  python futures_signal.py --universe emerging
  # 2) 只看快照不改 state.json（周中随手查看）
  python futures_signal.py --dry-run
  # 3) 只看指定品种（支持简写如 RB,CU,AU,TA 或完整代码 RB.SHF）
  python futures_signal.py --codes RB,CU,AU --dry-run
  # 4) 仅刷库 / 仅读库计算 / 仅诊断本地缓存
  python futures_signal.py --fetch-only
  python futures_signal.py --no-fetch
  python futures_signal.py --plan
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# --------------------------------------------------------------------------- #
# 品种池与交易所元数据
# --------------------------------------------------------------------------- #

#: 预注册 standard 38 品种：代码 -> (中文名, 七大板块)
UNIVERSE_META: dict[str, tuple[str, str]] = {
    # 原 core20
    "RB.SHF": ("螺纹钢", "黑色"),
    "I.DCE": ("铁矿石", "黑色"),
    "JM.DCE": ("焦煤", "黑色"),
    "HC.SHF": ("热卷", "黑色"),
    "CU.SHF": ("沪铜", "有色"),
    "AL.SHF": ("沪铝", "有色"),
    "ZN.SHF": ("沪锌", "有色"),
    "NI.SHF": ("沪镍", "有色"),
    "TA.ZCE": ("PTA", "能化"),
    "MA.ZCE": ("甲醇", "能化"),
    "PP.DCE": ("聚丙烯", "能化"),
    "SC.INE": ("原油", "能化"),
    "FG.ZCE": ("玻璃", "能化"),
    "M.DCE": ("豆粕", "农产品"),
    "Y.DCE": ("豆油", "农产品"),
    "P.DCE": ("棕榈油", "农产品"),
    "SR.ZCE": ("白糖", "农产品"),
    "CF.ZCE": ("棉花", "农产品"),
    "AU.SHF": ("沪金", "贵金属"),
    "AG.SHF": ("沪银", "贵金属"),
    # 黑色合金、有色与新能源
    "SM.ZCE": ("锰硅", "黑色"),
    "SF.ZCE": ("硅铁", "黑色"),
    "SN.SHF": ("沪锡", "有色"),
    "LC.GFE": ("碳酸锂", "新能源"),
    "SI.GFE": ("工业硅", "新能源"),
    "PS.GFE": ("多晶硅", "新能源"),
    "AO.SHF": ("氧化铝", "新能源"),
    # 广期所贵金属
    "PT.GFE": ("铂", "贵金属"),
    "PD.GFE": ("钯", "贵金属"),
    # 独立能化子链
    "SH.ZCE": ("烧碱", "能化"),
    "SA.ZCE": ("纯碱", "能化"),
    "EB.DCE": ("苯乙烯", "能化"),
    "RU.SHF": ("橡胶", "能化"),
    "PG.DCE": ("液化石油气", "能化"),
    "UR.ZCE": ("尿素", "能化"),
    # 农产品与航运
    "LH.DCE": ("生猪", "农产品"),
    "C.DCE": ("玉米", "农产品"),
    "EC.INE": ("集运指数(欧线)", "航运"),
}

CORE20 = [
    "RB.SHF", "I.DCE", "JM.DCE", "HC.SHF", "CU.SHF", "AL.SHF", "ZN.SHF", "NI.SHF",
    "TA.ZCE", "MA.ZCE", "PP.DCE", "SC.INE", "FG.ZCE", "M.DCE", "Y.DCE", "P.DCE",
    "SR.ZCE", "CF.ZCE", "AU.SHF", "AG.SHF",
]
EMERGING = [
    "LC.GFE", "SI.GFE", "PS.GFE", "AO.SHF", "LI.GFE", "PT.GFE", "PD.GFE", "EC.INE",
    "SH.ZCE", "BR.SHF", "PX.ZCE", "PR.ZCE", "BZ.DCE", "PL.ZCE", "AD.SHF", "LH.DCE",
]
ALL_ACTIVE_EXTRA = [
    "EG.DCE", "L.DCE", "OI.ZCE", "FU.SHF", "V.DCE", "BU.SHF", "BZ.DCE", "PL.ZCE",
    "BR.SHF", "PX.ZCE", "PR.ZCE", "SP.SHF", "RM.ZCE", "A.DCE", "AP.ZCE", "JD.DCE",
    "PK.ZCE", "SS.SHF", "J.DCE", "PB.SHF", "AD.SHF",
]
UNIVERSE_PRESETS: dict[str, tuple[str, list[str]]] = {
    "standard": ("扩展主力池", list(UNIVERSE_META)),
    "core20": ("经典回测池", CORE20),
    "emerging": ("新兴品种专扫", EMERGING),
    "all_active": ("全市场活跃池", list(UNIVERSE_META) + ALL_ACTIVE_EXTRA),
}
DEFAULT_UNIVERSE_NAME = "standard"
DEFAULT_UNIVERSE = UNIVERSE_PRESETS[DEFAULT_UNIVERSE_NAME][1]

#: 受节假日淡旺季、养殖周期或跨作物年度断层主导的非耐储/跨作农副品种（默认禁用 Carry 入仓）
SEASONAL_NO_CARRY_CODES: frozenset[str] = frozenset({
    "LH.DCE",  # 生猪
    "C.DCE",   # 玉米
    "JD.DCE",  # 鸡蛋
    "AP.ZCE",  # 苹果
    "PK.ZCE",  # 花生
    "A.DCE",   # 豆一
    "RM.ZCE",  # 菜粕
})

#: 扩展常用简写映射（供 --codes 自定义品种自动补后缀）
EXTRA_SYMBOL_MAP: dict[str, tuple[str, str, str]] = {
    "J": ("J.DCE", "焦炭", "黑色"),
    "SS": ("SS.SHF", "不锈钢", "黑色"),
    "SF": ("SF.ZCE", "硅铁", "黑色"),
    "SM": ("SM.ZCE", "锰硅", "黑色"),
    "PB": ("PB.SHF", "沪铅", "有色"),
    "SN": ("SN.SHF", "沪锡", "有色"),
    "AO": ("AO.SHF", "氧化铝", "新能源"),
    "LC": ("LC.GFE", "碳酸锂", "新能源"),
    "SI": ("SI.GFE", "工业硅", "新能源"),
    "FU": ("FU.SHF", "燃油", "能化"),
    "BU": ("BU.SHF", "沥青", "能化"),
    "RU": ("RU.SHF", "橡胶", "能化"),
    "SP": ("SP.SHF", "纸浆", "能化"),
    "L": ("L.DCE", "塑料", "能化"),
    "V": ("V.DCE", "PVC", "能化"),
    "EG": ("EG.DCE", "乙二醇", "能化"),
    "EB": ("EB.DCE", "苯乙烯", "能化"),
    "PG": ("PG.DCE", "液化石油气", "能化"),
    "SA": ("SA.ZCE", "纯碱", "能化"),
    "UR": ("UR.ZCE", "尿素", "能化"),
    "PX": ("PX.ZCE", "对二甲苯", "能化"),
    "A": ("A.DCE", "豆一", "农产品"),
    "B": ("B.DCE", "豆二", "农产品"),
    "C": ("C.DCE", "玉米", "农产品"),
    "CS": ("CS.DCE", "淀粉", "农产品"),
    "JD": ("JD.DCE", "鸡蛋", "农产品"),
    "LH": ("LH.DCE", "生猪", "农产品"),
    "OI": ("OI.ZCE", "菜油", "农产品"),
    "RM": ("RM.ZCE", "菜粕", "农产品"),
    "AP": ("AP.ZCE", "苹果", "农产品"),
    "PK": ("PK.ZCE", "花生", "农产品"),
    "PS": ("PS.GFE", "多晶硅", "新能源"),
    "PT": ("PT.GFE", "铂", "贵金属"),
    "PD": ("PD.GFE", "钯", "贵金属"),
    "LI": ("LI.GFE", "氢氧化锂", "新能源"),
    "AD": ("AD.SHF", "铸造铝合金", "新能源"),
    "EC": ("EC.INE", "集运指数(欧线)", "航运"),
    "SH": ("SH.ZCE", "烧碱", "能化"),
    "BR": ("BR.SHF", "丁二烯橡胶", "能化"),
    "BZ": ("BZ.DCE", "纯苯", "能化"),
    "PL": ("PL.ZCE", "丙烯", "能化"),
    "PR": ("PR.ZCE", "瓶片", "能化"),
    "LG": ("LG.DCE", "原木", "农产品"),
    "PF": ("PF.ZCE", "短纤", "能化"),
    "CJ": ("CJ.ZCE", "红枣", "农产品"),
    "NR": ("NR.INE", "20号胶", "能化"),
    "LU": ("LU.INE", "低硫燃料油", "能化"),
    "BC": ("BC.INE", "国际铜", "有色"),
    "OP": ("OP.SHF", "胶版印刷纸", "能化"),
    "CY": ("CY.ZCE", "棉纱", "农产品"),
    "SO": ("SO.ZCE", "葵花籽油", "农产品"),
    "IF": ("IF.CFX", "沪深300股指", "金融"),
    "IC": ("IC.CFX", "中证500股指", "金融"),
    "IM": ("IM.CFX", "中证1000股指", "金融"),
    "IH": ("IH.CFX", "上证50股指", "金融"),
    "T": ("T.CFX", "10年国债", "金融"),
    "TL": ("TL.CFX", "30年国债", "金融"),
}

SUFFIX_EXCHANGE: dict[str, tuple[str, str]] = {
    ".SHF": ("SHFE", "SHF"),
    ".DCE": ("DCE", "DCE"),
    ".ZCE": ("CZCE", "ZCE"),
    ".CFX": ("CFFEX", "CFX"),
    ".INE": ("INE", "INE"),
    ".GFE": ("GFEX", "GFE"),
}

DAILY_FIELDS = (
    "ts_code,trade_date,pre_close,pre_settle,open,high,low,close,settle,"
    "change1,change2,vol,amount,oi,oi_chg"
)

#: 三周期投研视角固定权重（始终完整计算近/中/远三个独立方向，不随 --profile 改变）
HORIZON_WEIGHTS = {
    "donchian": 0.15,
    "kama_dual": 0.20,
    "goulding": 0.20,
    "carry": 0.25,
    "baltas": 0.20,
}
LONG_HISTORY_BARS = 253
HIGH_VOLATILITY_PCT = 35.0

#: 实盘仓位引擎档位注册表：profile -> (中文说明, 子信号权重)
PROFILES: dict[str, tuple[str, dict[str, float]]] = {
    "core2_rp": (
        "两腿等风险(KAMA35%+Carry65%)",
        {"donchian": 0.0, "kama_dual": 0.35, "goulding": 0.0, "carry": 0.65, "baltas": 0.0},
    ),
    "core2_eq": (
        "两腿等权(KAMA50%+Carry50%)",
        {"donchian": 0.0, "kama_dual": 0.50, "goulding": 0.0, "carry": 0.50, "baltas": 0.0},
    ),
    "core3": (
        "精简三腿(KAMA+Goulding+Carry等权)",
        {"donchian": 0.0, "kama_dual": 1.0 / 3, "goulding": 1.0 / 3, "carry": 1.0 / 3, "baltas": 0.0},
    ),
    "full": (
        "四维三周期全景",
        dict(HORIZON_WEIGHTS),
    ),
}

DEFAULT_PROFILE = "core2_rp"
DEFAULT_WEIGHTS = PROFILES[DEFAULT_PROFILE][1]

DEFAULT_OUT_DIR = os.path.join("output", "futures-signal")
DEFAULT_CACHE_DIR = os.path.join(DEFAULT_OUT_DIR, "cache")
DEFAULT_STATE_FILE = os.path.join(DEFAULT_OUT_DIR, "state.json")


def resolve_universe(codes_raw: str, universe_name: str) -> tuple[str, str, list[str]]:
    """解析 CLI 品种范围；显式 --codes 永远优先于 --universe。"""
    if codes_raw.strip():
        codes = [normalize_code(c) for c in codes_raw.replace("，", ",").split(",") if c.strip()]
        codes = list(dict.fromkeys(c for c in codes if c))
        return "codes", "自定义品种", codes
    if universe_name not in UNIVERSE_PRESETS:
        raise ValueError(f"未知品种池 {universe_name}")
    label, codes = UNIVERSE_PRESETS[universe_name]
    return universe_name, label, list(codes)


def normalize_code(raw: str) -> str:
    """将简写或非标准期货代码规范化为 <品种>.<交易所后缀>（如 rb -> RB.SHF）。"""
    s = raw.strip().upper()
    if not s:
        return ""
    if "." in s:
        sym, suf = s.split(".", 1)
        suf_map = {
            "SHFE": "SHF",
            "SHF": "SHF",
            "DCE": "DCE",
            "CZCE": "ZCE",
            "ZCE": "ZCE",
            "CFFEX": "CFX",
            "CFX": "CFX",
            "INE": "INE",
            "GFEX": "GFE",
            "GFE": "GFE",
        }
        return f"{sym}.{suf_map.get(suf, suf)}"
    for full in UNIVERSE_META:
        if full.split(".")[0] == s:
            return full
    if s in EXTRA_SYMBOL_MAP:
        return EXTRA_SYMBOL_MAP[s][0]
    return s


def meta_of(code: str) -> tuple[str, str]:
    """返回品种 (中文名, 板块)。"""
    if code in UNIVERSE_META:
        return UNIVERSE_META[code]
    sym = code.split(".")[0]
    if sym in EXTRA_SYMBOL_MAP:
        _, cn, sec = EXTRA_SYMBOL_MAP[sym]
        return cn, sec
    return sym, "其他"


# --------------------------------------------------------------------------- #
# Token 与 Tushare REST
# --------------------------------------------------------------------------- #

def resolve_token(cli_token: str | None) -> str | None:
    """token 优先级：--token 参数 > 环境变量 TUSHARE_TOKEN > 工作区 .env。"""
    if cli_token and cli_token.strip():
        return cli_token.strip()
    env = os.environ.get("TUSHARE_TOKEN")
    if env and env.strip():
        return env.strip()
    env_path = Path(".env")
    if env_path.exists():
        try:
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip().lstrip("export ").strip() == "TUSHARE_TOKEN":
                    tok = v.strip().strip('"').strip("'")
                    if tok:
                        return tok
        except OSError:
            pass
    return None


def _post(api_name: str, params: dict, token: str, fields: str = "",
          retries: int = 4) -> dict:
    """POST tushare pro REST API（显式跳过系统代理）。"""
    payload = json.dumps({
        "api_name": api_name,
        "token": token,
        "params": params,
        "fields": fields,
    }).encode("utf-8")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                "http://api.tushare.pro",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            raw = opener.open(req, timeout=60).read().decode("utf-8")
            body = json.loads(raw)
            if body.get("code") != 0:
                raise RuntimeError(
                    f"tushare {api_name} 返回 code={body.get('code')} msg={body.get('msg')}"
                )
            data = body.get("data") or {}
            return {"fields": data.get("fields") or [], "items": data.get("items") or []}
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"tushare {api_name} 持续失败：{last}")


# --------------------------------------------------------------------------- #
# 期货取数与本地增量缓存（换月复权 + 零前视 Carry）
# --------------------------------------------------------------------------- #

def ym_to_int(ym: str) -> int | None:
    """YYYYMM -> 绝对月数，用于精确计算合约到期月差。"""
    if not ym or len(ym) < 6 or not ym[:6].isdigit():
        return None
    return int(ym[:4]) * 12 + int(ym[4:6])


def parse_ymd(s: str) -> dt.date | None:
    if not s or len(s) < 8 or not s[:8].isdigit():
        return None
    try:
        return dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


def fetch_fut_basic(exchanges: set[str], token: str) -> dict[tuple[str, str], list[dict]]:
    """按交易所拉取期货合约元数据（含 d_month / list_date / delist_date）。"""
    out: dict[tuple[str, str], list[dict]] = {}
    for ex in sorted(exchanges):
        res = _post("fut_basic", {"exchange": ex, "fut_type": "1"}, token)
        f = res["fields"]
        for row in res["items"]:
            rec = dict(zip(f, row))
            out.setdefault((ex, rec.get("fut_code", "")), []).append(rec)
    return out


def fetch_mapping(code: str, start: str, end: str, token: str) -> dict[str, str]:
    """分页拉取每日真实主力合约映射 trade_date -> 合约 ts_code。"""
    out: dict[str, str] = {}
    page = 0
    while True:
        data = _post("fut_mapping", {
            "ts_code": code,
            "start_date": start,
            "end_date": end,
            "offset": page * 2000,
            "limit": 2000,
        }, token)
        items = data["items"]
        if not items:
            break
        f = data["fields"] or ["ts_code", "trade_date", "mapping_ts_code"]
        i_td, i_map = f.index("trade_date"), f.index("mapping_ts_code")
        for row in items:
            out[row[i_td]] = row[i_map]
        page += 1
        if len(items) < 2000:
            break
    return out


def fetch_contract_daily(contracts: list[str], token: str,
                         start_date: str = "", end_date: str = "") -> dict[str, dict[str, dict]]:
    """批量分页拉取单合约 fut_daily：{合约: {trade_date: 行dict}}。"""
    result: dict[str, dict[str, dict]] = {}
    for idx in range(0, len(contracts), 30):
        batch = contracts[idx:idx + 30]
        offset = 0
        while True:
            params: dict[str, object] = {
                "ts_code": ",".join(batch),
                "offset": offset,
                "limit": 2000,
            }
            if start_date:
                params["start_date"] = start_date
            if end_date:
                params["end_date"] = end_date
            data = _post("fut_daily", params, token, DAILY_FIELDS)
            items = data["items"]
            if not items:
                break
            f = data["fields"]
            for row in items:
                rec = dict(zip(f, row))
                result.setdefault(rec["ts_code"], {})[rec["trade_date"]] = rec
            offset += 2000
            if len(items) < 2000:
                break
    return result


def fetch_warehouse_receipts(trade_date: str, token: str) -> tuple[dict[str, dict], str | None]:
    """拉取某日仓单日报汇总（优雅降级，单次 API 调用）。

    返回 ({symbol: {"vol": 总仓单, "vol_chg": 当日增减, "unit": 单位}}, 实际日期或None)。
    """
    d0 = parse_ymd(trade_date)
    if d0 is None:
        return {}, None
    # 仓单日报偶尔晚于日线或遇节假日，最多回溯 5 个自然日找最近有效日
    for shift in range(6):
        td = (d0 - dt.timedelta(days=shift)).strftime("%Y%m%d")
        try:
            res = _post("fut_wsr", {"trade_date": td}, token, retries=2)
        except Exception:  # noqa: BLE001
            return {}, None
        items = res["items"]
        if not items:
            continue
        f = res["fields"]
        agg: dict[str, dict] = {}
        for row in items:
            rec = dict(zip(f, row))
            sym = (rec.get("symbol") or "").upper()
            if not sym:
                continue
            vol = float(rec.get("vol") or 0.0)
            chg = float(rec.get("vol_chg") or 0.0)
            unit = rec.get("unit") or ""
            slot = agg.setdefault(sym, {"vol": 0.0, "vol_chg": 0.0, "unit": unit})
            slot["vol"] += vol
            slot["vol_chg"] += chg
            if not slot["unit"] and unit:
                slot["unit"] = unit
        return agg, td
    return {}, None


def build_series_with_carry(
    mapping: dict[str, str],
    contract_daily: dict[str, dict[str, dict]],
    meta_by_ts: dict[str, dict],
    prev_series: list[dict] | None = None,
) -> list[dict]:
    """拼接无换月跳空复权序列 + 逐日零前视 Carry 字段，并支持衔接既有缓存尾部。"""
    if not mapping:
        return list(prev_series) if prev_series else []

    # 预先按交易日索引当日全部活跃合约：td -> [(ts_code, d_month_int, close, oi)]
    by_date: dict[str, list[tuple[str, int, float, float]]] = {}
    for ts, daily_map in contract_daily.items():
        meta = meta_by_ts.get(ts)
        dm_int = ym_to_int((meta.get("d_month") if meta else None) or "")
        if dm_int is None:
            continue
        for td, rec in daily_map.items():
            c = rec.get("close")
            oi = rec.get("oi") or 0.0
            if c is None or float(c) <= 0:
                continue
            by_date.setdefault(td, []).append((ts, dm_int, float(c), float(oi)))

    # 增量衔接点：若有 prev_series，保留早于本次增量起始日的部分
    dates = sorted(mapping)
    first_new_td = dates[0]
    prefix: list[dict] = []
    equity = 1.0
    prev_contract: str | None = None
    prev_close_of: dict[str, float] = {}
    started = False

    if prev_series:
        prefix = [b for b in prev_series if b["trade_date"] < first_new_td]
        if prefix:
            last_bar = prefix[-1]
            equity = float(last_bar["price_adj"])
            prev_contract = last_bar["contract"]
            prev_close_of[prev_contract] = float(last_bar["raw_close"])
            started = True
            # 若 contract_daily 中含该合约在衔接日前一日收盘，也写入 prev_close_of 以更精准衔接
            for ts, dmap in contract_daily.items():
                older_tds = [t for t in dmap if t < first_new_td and dmap[t].get("close")]
                if older_tds:
                    latest_old = max(older_tds)
                    prev_close_of[ts] = float(dmap[latest_old]["close"])

    new_bars: list[dict] = []
    for td in dates:
        contract = mapping[td]
        rec = (contract_daily.get(contract) or {}).get(td)
        if rec is None or rec.get("close") is None:
            continue
        close = float(rec["close"])
        if close <= 0:
            continue

        # 收益口径：同一合约内用上次收盘价为主（规避郑商所 pre_close == close 历史缺陷）
        ret: float | None = None
        pc = prev_close_of.get(contract)
        if pc and pc > 0:
            ret = close / pc - 1.0
        else:
            p_close = rec.get("pre_close")
            p_settle = rec.get("pre_settle")
            # 若 pre_close 恰好等于 close 且 pre_settle 不同，优先信 pre_settle
            if p_close and float(p_close) > 0 and (
                not p_settle or abs(float(p_close) - close) > 1e-9
            ):
                ret = close / float(p_close) - 1.0
            elif p_settle and float(p_settle) > 0:
                ret = close / float(p_settle) - 1.0
            elif p_close and float(p_close) > 0:
                ret = close / float(p_close) - 1.0

        # 顺手更新当日所有见到的合约收盘价，确保换月日新主力已有前一日真实收盘
        for ts_c, _, c_val, _ in by_date.get(td, []):
            if ts_c != contract:
                prev_close_of[ts_c] = c_val
        prev_close_of[contract] = close

        roll = prev_contract is not None and contract != prev_contract
        prev_contract = contract

        if not started:
            started = True
            ret_val = 0.0
            o_adj = h_adj = l_adj = equity
        else:
            if ret is None:
                continue
            ret_val = ret
            equity *= (1.0 + ret_val)
            factor = equity / close
            o_val = rec.get("open")
            h_val = rec.get("high")
            l_val = rec.get("low")
            o_adj = float(o_val) * factor if o_val else equity
            h_adj = float(h_val) * factor if h_val else equity
            l_adj = float(l_val) * factor if l_val else equity

        # 逐日零前视 Carry 计算
        dom_meta = meta_by_ts.get(contract)
        dom_dm = ym_to_int((dom_meta.get("d_month") if dom_meta else None) or "")
        td_ym = ym_to_int(td[:6])
        day_list = by_date.get(td) or []
        active = [x for x in day_list if td_ym is not None and x[1] > td_ym and x[3] >= 100.0]

        near_item = None
        far_item = None
        # 主力端同样必须通过交割月和 OI 门禁，违规时退回活跃合约配对。
        dom_row = next((x for x in active if x[0] == contract), None)

        if dom_row is not None and dom_dm is not None:
            later = [x for x in active if x[1] > dom_dm]
            if later:
                near_item = dom_row
                far_item = max(later, key=lambda x: x[3])
            else:
                earlier = [x for x in active if x[1] < dom_dm]
                if earlier:
                    near_item = max(earlier, key=lambda x: x[3])
                    far_item = dom_row
        elif len(active) >= 2:
            top2 = sorted(active, key=lambda x: x[3], reverse=True)[:2]
            top2.sort(key=lambda x: x[1])
            if top2[1][1] > top2[0][1]:
                near_item, far_item = top2[0], top2[1]

        carry_ann = None
        carry_near = carry_far = None
        carry_near_close = carry_far_close = None
        carry_dt_months = None
        if near_item and far_item and far_item[1] > near_item[1]:
            dt_months = far_item[1] - near_item[1]
            carry_ann = round(math.log(near_item[2] / far_item[2]) / (dt_months / 12.0), 6)
            carry_near, carry_far = near_item[0], far_item[0]
            carry_near_close, carry_far_close = near_item[2], far_item[2]
            carry_dt_months = dt_months

        new_bars.append({
            "trade_date": td,
            "ret": ret_val,
            "contract": contract,
            "delist_date": dom_meta.get("delist_date") if dom_meta else None,
            "roll": roll,
            "price_adj": equity,
            "open_adj": o_adj,
            "high_adj": h_adj,
            "low_adj": l_adj,
            "raw_close": close,
            "vol": rec.get("vol"),
            "oi": rec.get("oi"),
            "carry_ann": carry_ann,
            "carry_near": carry_near,
            "carry_far": carry_far,
            "carry_near_close": carry_near_close,
            "carry_far_close": carry_far_close,
            "carry_dt_months": carry_dt_months,
        })

    return prefix + new_bars


def cache_path(cache_dir: str, code: str) -> Path:
    return Path(cache_dir) / f"{code.replace('.', '_')}.json"


def load_cache(cache_dir: str, code: str) -> list[dict] | None:
    p = cache_path(cache_dir, code)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data.get("series") or []
    except (OSError, json.JSONDecodeError):
        return None


def save_cache(cache_dir: str, code: str, series: list[dict]) -> None:
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    p = cache_path(cache_dir, code)
    tmp = str(p) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"code": code, "updated_at": dt.date.today().isoformat(), "series": series}, fh)
    os.replace(tmp, p)


def refresh_universe(
    universe: list[str],
    cache_dir: str,
    token: str,
    full_days: int = 1500,
    min_bars: int = 60,
    end_date: str | None = None,
) -> dict:
    """对品种池增量刷新（缺库或不足 min_bars 时全量取近 full_days 自然日）。"""
    today = dt.date.today()
    end_str = end_date or today.strftime("%Y%m%d")
    end_d = parse_ymd(end_str) or today
    full_start = (end_d - dt.timedelta(days=full_days)).strftime("%Y%m%d")

    exchanges = set()
    for code in universe:
        suf = "." + code.split(".")[-1] if "." in code else ""
        if suf in SUFFIX_EXCHANGE:
            exchanges.add(SUFFIX_EXCHANGE[suf][0])
    basic_map = fetch_fut_basic(exchanges, token)

    ok, skipped, added_bars = 0, 0, 0
    failed: list[tuple[str, str]] = []

    for code in universe:
        if "." not in code or ("." + code.split(".")[-1]) not in SUFFIX_EXCHANGE:
            failed.append((code, "无法识别交易所后缀"))
            continue
        sym, suf_raw = code.split(".", 1)
        ex = SUFFIX_EXCHANGE["." + suf_raw][0]
        rows = basic_map.get((ex, sym), [])
        meta_by_ts = {r["ts_code"]: r for r in rows}

        prev = load_cache(cache_dir, code)
        need_full = (
            not prev
            or len(prev) < min_bars
            or prev[-1].get("carry_ann") is None and all(b.get("carry_ann") is None for b in prev[-10:])
        )

        try:
            if need_full:
                fetch_start = full_start
                prev_for_merge = None
            else:
                last_d = parse_ymd(prev[-1]["trade_date"]) or end_d
                # 已经是最新且 >= end_d 时仍校验近 3 天以防当日收盘新出
                inc_start_d = last_d - dt.timedelta(days=5)
                fetch_start = inc_start_d.strftime("%Y%m%d")
                prev_for_merge = prev

            mapping = fetch_mapping(code, fetch_start, end_str, token)
            if not mapping:
                if prev:
                    skipped += 1
                    continue
                failed.append((code, "fut_mapping 返回空"))
                continue

            # 仅拉取覆盖区间内活跃挂牌合约（增量时约 6~15 个合约，极快）
            contracts = []
            for r in rows:
                delist = r.get("delist_date") or "99999999"
                lst = r.get("list_date") or "00000000"
                if delist >= fetch_start and lst <= end_str:
                    contracts.append(r["ts_code"])
            contracts.extend(mapping.values())
            contracts = sorted(set(contracts))

            # 增量模式把 start_date 往前多留 10 天以便拿到衔接前一日各合约收盘价
            daily_start = (
                (parse_ymd(fetch_start) - dt.timedelta(days=10)).strftime("%Y%m%d")
                if not need_full and parse_ymd(fetch_start)
                else ""
            )
            contract_daily = fetch_contract_daily(
                contracts, token, start_date=daily_start, end_date=end_str if not need_full else ""
            )
            merged = build_series_with_carry(mapping, contract_daily, meta_by_ts, prev_for_merge)
            if not merged:
                failed.append((code, "拼接后序列为空"))
                continue

            old_len = len(prev) if prev else 0
            old_last = prev[-1]["trade_date"] if prev else ""
            new_last = merged[-1]["trade_date"]
            save_cache(cache_dir, code, merged)
            ok += 1
            if need_full or new_last > old_last or len(merged) != old_len:
                added_bars += max(0, len(merged) - old_len) if not need_full else len(merged)
            else:
                skipped += 1
        except Exception as exc:  # noqa: BLE001
            failed.append((code, str(exc)[:120]))

    return {
        "ok": ok,
        "skipped": skipped,
        "added_bars": added_bars,
        "failed": failed,
    }


# --------------------------------------------------------------------------- #
# 指标与三周期多空信号引擎（零前视）
# --------------------------------------------------------------------------- #

def calc_kama(prices: list[float], period: int = 10, fast: int = 2, slow: int = 30) -> list:
    n = len(prices)
    out: list = [None] * n
    if n <= period:
        return out
    fast_sc = 2.0 / (fast + 1)
    slow_sc = 2.0 / (slow + 1)
    out[period] = sum(prices[:period + 1]) / (period + 1)
    for t in range(period + 1, n):
        change = abs(prices[t] - prices[t - period])
        vol = sum(abs(prices[k] - prices[k - 1]) for k in range(t - period + 1, t + 1))
        er = (change / vol) if vol > 0 else 0.0
        sc = (er * (fast_sc - slow_sc) + slow_sc) ** 2
        out[t] = out[t - 1] + sc * (prices[t] - out[t - 1])
    return out


def calc_donchian_signal(prices: list[float], highs: list[float], lows: list[float],
                         entry: int = 20, exit_n: int = 10) -> list[int]:
    """唐奇安突破信号（20 日高/低突破开仓，10 日反向通道平仓）。"""
    n = len(prices)
    out = [0] * n
    pos = 0
    for i in range(max(entry, exit_n), n):
        up_en = max(highs[i - entry:i])
        dn_en = min(lows[i - entry:i])
        up_ex = max(highs[i - exit_n:i])
        dn_ex = min(lows[i - exit_n:i])
        p = prices[i]
        if pos == 0:
            if p > up_en:
                pos = 1
            elif p < dn_en:
                pos = -1
        elif pos == 1:
            if p < dn_en:
                pos = -1
            elif p < dn_ex:
                pos = 0
        else:
            if p > up_en:
                pos = 1
            elif p > up_ex:
                pos = 0
        out[i] = pos
    return out


def calc_kama_dual_signal(prices: list[float], fast_p: int = 10, slow_p: int = 40) -> list[int]:
    kf = calc_kama(prices, period=fast_p)
    ks = calc_kama(prices, period=slow_p)
    out = [0] * len(prices)
    for i in range(len(prices)):
        if kf[i] is None or ks[i] is None:
            continue
        out[i] = 1 if kf[i] > ks[i] else (-1 if kf[i] < ks[i] else 0)
    return out


def calc_goulding_state(rets: list[float], slow: int = 252, fast: int = 42) -> list[float]:
    """Goulding-Harvey-Mazzoleni (FAJ 2024) 双周期趋势状态机。"""
    n = len(rets)
    out = [0.0] * n
    for i in range(slow, n):
        s_mean = sum(rets[i - slow + 1:i + 1]) / slow
        f_mean = sum(rets[i - fast + 1:i + 1]) / fast
        s_sign = 1 if s_mean > 0 else (-1 if s_mean < 0 else 0)
        f_sign = 1 if f_mean > 0 else (-1 if f_mean < 0 else 0)
        if s_sign != 0 and s_sign == f_sign:
            out[i] = float(s_sign)
        elif s_sign != 0:
            out[i] = 0.5 * s_sign
        else:
            out[i] = 0.0
    return out


def calc_baltas_trend(rets: list[float], lookback: int = 252) -> list[float]:
    """Baltas-Kosowski (2017) TREND 连续 t 值仓位 clip([-1, +1])。"""
    n = len(rets)
    out = [0.0] * n
    for i in range(lookback, n):
        w = rets[i - lookback + 1:i + 1]
        sd = statistics.pstdev(w)
        if sd <= 1e-12:
            continue
        t_stat = statistics.mean(w) / (sd / math.sqrt(len(w)))
        out[i] = max(-1.0, min(1.0, t_stat))
    return out


def calc_ema_nullable(vals: list[float | None], span: int = 20) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    k = 2.0 / (span + 1.0)
    cur: float | None = None
    for i, v in enumerate(vals):
        if v is None:
            out[i] = cur
            continue
        cur = v if cur is None else (v * k + cur * (1.0 - k))
        out[i] = cur
    return out


def calc_realized_vol(rets: list[float], window: int = 20) -> float:
    if len(rets) < window:
        return float("nan")
    w = rets[-window:]
    return statistics.pstdev(w) * math.sqrt(252.0)


def percentile_rank(values: list[float], current: float) -> float | None:
    if not values:
        return None
    le = sum(1 for v in values if v <= current)
    return le / len(values) * 100.0


def rank_top_n_candidates(candidates: list[dict]) -> list[str]:
    """七大板块轮询：先板块内排序，再取各板块第1名、第2名…生成选品名次。"""
    groups: dict[str, list[dict]] = {}
    for item in candidates:
        if abs(float(item.get("composite", 0.0))) < 0.20:
            continue
        if float(item.get("uninflated_strength", 0.0)) < 0.20:
            continue
        groups.setdefault(str(item.get("sector", "其他")), []).append(item)
    for members in groups.values():
        members.sort(key=lambda x: (
            -int(bool(x.get("strong_resonance")) and float(x.get("uninflated_strength", 0.0)) >= 0.40),
            -float(x.get("uninflated_strength", 0.0)),
            -abs(float(x.get("composite", 0.0))),
            str(x.get("code", "")),
        ))
    sector_order = sorted(groups, key=lambda s: (-float(groups[s][0].get("uninflated_strength", 0.0)), s))
    ranked: list[str] = []
    layer = 0
    while True:
        added = False
        for sector in sector_order:
            if layer < len(groups[sector]):
                ranked.append(groups[sector][layer]["code"])
                added = True
        if not added:
            break
        layer += 1
    return ranked


def select_top_n(items: list[dict], prev_state: dict | None, top_n: int, hold_ratio: float) -> dict[str, str]:
    ranked = rank_top_n_candidates(items)
    rank_map = {code: i + 1 for i, code in enumerate(ranked)}
    by_code = {it["code"]: it for it in items}
    prev_map = {
        x["code"]: float(x.get("exec_weight_pct", x.get("weight_pct", 0.0)) or 0.0)
        for x in ((prev_state or {}).get("items") or [])
    }
    hold_limit = int(round(top_n * hold_ratio))
    selected: dict[str, str] = {}
    for code, prev_w in prev_map.items():
        if code in rank_map and abs(prev_w) > 1e-6 and code in by_code:
            comp = float(by_code[code].get("composite", 0.0))
            if prev_w * comp > 0 and rank_map[code] <= hold_limit:
                selected[code] = "老仓保持带"
    for code in ranked:
        if len(selected) >= top_n:
            break
        if code not in selected:
            selected[code] = "TopN入选"
    for it in items:
        code = it["code"]
        it["selection_rank"] = rank_map.get(code, 0)
        it["selected_in_top_n"] = code in selected
        it["selection_source"] = selected.get(code, "")
    return selected


def calc_portfolio_vol_multiplier(
    loaded: dict[str, list[dict]],
    items: list[dict] | None = None,
    portfolio_vol_target: float = 0.10,
    portfolio_vol_win: int = 60,
    portfolio_vol_cap: float = 4.0,
    vol_target: float = 0.15,
    vol_cap: float = 2.0,
    carry_span: int = 20,
    carry_scale: float = 0.10,
    profile: str = DEFAULT_PROFILE,
    seasonal_carry_filter: bool = True,
    min_bars: int = 60,
    top_n: int = 0,
    top_n_hold_ratio: float = 1.5,
    prev_state: dict | None = None,
) -> tuple[float, float | None, int]:
    """用前收盘可见的未缩放基础组合轨迹，计算当前组合二次波控乘数。

    全部子信号与 EMA 先在单品种全量缓存上计算，随后才截取尾部全局交易日；
    历史日收益使用前一全局交易日的信号、20 日波动率与 1/N 基础权重，避免前视。
    缺 bar 的既有持仓保持冻结权重，并计入当日有效品种数。
    """
    if portfolio_vol_target <= 0 or portfolio_vol_win <= 0 or not loaded:
        return 1.0, None, 0
    ordered_codes = [x["code"] for x in items] if items is not None else list(loaded)
    codes = [
        code for code in dict.fromkeys(ordered_codes)
        if code in loaded and len(loaded[code]) >= min_bars
    ]
    if not codes:
        return 1.0, None, 0

    all_dates = sorted({
        str(bar["trade_date"])
        for code in codes for bar in loaded[code]
        if bar.get("trade_date")
    })
    dates = all_dates[-(portfolio_vol_win + 5):]
    if len(dates) < 2:
        return 1.0, None, 0

    prepared: dict[str, dict] = {}
    for code in codes:
        series = loaded[code]
        prices = [float(s["price_adj"]) for s in series]
        highs = [float(s.get("high_adj") or s["price_adj"]) for s in series]
        lows = [float(s.get("low_adj") or s["price_adj"]) for s in series]
        rets = [float(s["ret"]) for s in series]
        carries = [s.get("carry_ann") for s in series]
        don_seq = calc_donchian_signal(prices, highs, lows, entry=20, exit_n=10)
        kama_seq = calc_kama_dual_signal(prices, fast_p=10, slow_p=40)
        gould_seq = calc_goulding_state(rets, slow=252, fast=42)
        baltas_seq = calc_baltas_trend(rets, lookback=252)
        carry_ema_seq = calc_ema_nullable(carries, span=carry_span)
        seasonal_excluded = bool(seasonal_carry_filter and code in SEASONAL_NO_CARRY_CODES)
        composites: list[float | None] = [None] * len(series)
        uninflateds: list[float | None] = [None] * len(series)
        vols: list[float | None] = [None] * len(series)
        orig_pw = PROFILES[profile][1]
        orig_sum = max(sum(orig_pw.values()), 1e-12)
        for i in range(len(series)):
            if i + 1 < min_bars:
                continue
            c_ema = carry_ema_seq[i]
            carry_missing = carries[i] is None or c_ema is None
            carry_sig = (
                max(-1.0, min(1.0, c_ema / carry_scale))
                if not carry_missing and c_ema is not None else 0.0
            )
            long_available = i + 1 >= LONG_HISTORY_BARS
            gould = float(gould_seq[i]) if long_available else 0.0
            baltas = float(baltas_seq[i]) if long_available else 0.0
            pw = dict(PROFILES[profile][1])
            if carry_missing or seasonal_excluded:
                pw["carry"] = 0.0
            if not long_available:
                pw["goulding"] = 0.0
                pw["baltas"] = 0.0
            pw_sum = sum(pw.values())
            if pw_sum <= 1e-12:
                pw = dict(PROFILES[profile][1])
                pw.update({"donchian": 0.0, "kama_dual": 1.0, "goulding": 0.0,
                           "carry": 0.0, "baltas": 0.0})
                pw_sum = 1.0
            composites[i] = (
                pw["donchian"] * float(don_seq[i])
                + pw["kama_dual"] * float(kama_seq[i])
                + pw["goulding"] * gould
                + pw["carry"] * carry_sig
                + pw["baltas"] * baltas
            ) / pw_sum
            uninflateds[i] = (
                orig_pw["donchian"] * float(don_seq[i])
                + orig_pw["kama_dual"] * float(kama_seq[i])
                + orig_pw["goulding"] * (gould if long_available else 0.0)
                + orig_pw["carry"] * (carry_sig if not (carry_missing or seasonal_excluded) else 0.0)
                + orig_pw["baltas"] * (baltas if (long_available and baltas is not None) else 0.0)
            ) / orig_sum
            if i >= 19:
                vol20 = statistics.pstdev(rets[i - 19:i + 1]) * math.sqrt(252.0)
                if math.isfinite(vol20) and vol20 > 1e-8:
                    vols[i] = vol20
        prepared[code] = {
            "index_by_date": {str(bar["trade_date"]): i for i, bar in enumerate(series)},
            "rets": rets,
            "composites": composites,
            "uninflateds": uninflateds,
            "vols": vols,
        }

    samples: list[float] = []
    prev_weights: dict[str, float] = {}
    for k in range(1, len(dates)):
        prev_date, curr_date = dates[k - 1], dates[k]
        candidates: dict[str, tuple[float, float]] = {}
        for code in codes:
            data = prepared[code]
            i = data["index_by_date"].get(prev_date)
            if i is None:
                continue
            comp, vol20 = data["composites"][i], data["vols"][i]
            if comp is not None and vol20 is not None:
                candidates[code] = (comp, vol20)
        frozen = {
            code: weight for code, weight in prev_weights.items()
            if abs(weight) > 1e-12 and prev_date not in prepared[code]["index_by_date"]
        }
        weights: dict[str, float] = dict(frozen)
        if top_n > 0:
            selection_inputs = [
                {
                    "code": code, "sector": UNIVERSE_META.get(code, ("", "其他"))[1],
                    "composite": comp,
                    "uninflated_strength": float(data["uninflateds"][data["index_by_date"][prev_date]] or 0.0),
                    "strong_resonance": abs(comp) >= 0.40,
                }
                for code, (comp, vol20) in candidates.items()
                for data in [prepared[code]]
                if data["uninflateds"][data["index_by_date"][prev_date]] is not None
            ]
            ranked = rank_top_n_candidates(selection_inputs)
            rank_map = {code: i + 1 for i, code in enumerate(ranked)}
            hold_limit = int(round(top_n * top_n_hold_ratio))
            selected: list[str] = []
            for code, prev_w in prev_weights.items():
                if (code in rank_map and abs(prev_w) > 1e-6
                        and prev_w * candidates[code][0] > 0 and rank_map[code] <= hold_limit):
                    selected.append(code)
            for code in ranked:
                if len(selected) >= top_n:
                    break
                if code not in selected:
                    selected.append(code)
            denom = max(top_n, len(selected) + len(frozen))
            for code in selected:
                comp, vol20 = candidates[code]
                raw_lev = comp * min(vol_target / vol20, vol_cap)
                weights[code] = raw_lev / denom
        elif len(candidates) + len(frozen):
            n_active = len(candidates) + len(frozen)
            for code, (comp, vol20) in candidates.items():
                raw_lev = comp * min(vol_target / vol20, vol_cap)
                weights[code] = raw_lev / n_active

        contributions: list[float] = []
        for code, weight in weights.items():
            data = prepared[code]
            i = data["index_by_date"].get(curr_date)
            if i is not None and abs(weight) > 1e-15:
                contributions.append(weight * data["rets"][i])
        if contributions:
            samples.append(sum(contributions))
        prev_weights = weights

    if len(samples) < portfolio_vol_win:
        return 1.0, None, len(samples)
    recent = samples[-portfolio_vol_win:]
    sigma_base = statistics.pstdev(recent) * math.sqrt(252.0)
    if sigma_base <= 1e-6:
        return 1.0, sigma_base, len(samples)
    multiplier = min(portfolio_vol_cap, portfolio_vol_target / sigma_base)
    return multiplier, sigma_base, len(samples)


def dir_label(score: float, thr: float = 0.20) -> str:
    if score >= thr:
        return "多"
    if score <= -thr:
        return "空"
    return "中性"


def classify_bucket(
    short_dir: str,
    mid_dir: str,
    long_dir: str,
    short_score: float,
    mid_score: float,
    long_score: float | None,
    composite: float,
    gould_score: float | None = None,
) -> tuple[str, str]:
    """将三周期方向与综合分映射为共振分桶与简短动作建议。"""
    if long_dir == "新上市":
        if short_dir == "多" and mid_dir == "多":
            return "新上市·短中偏多", "远期历史不足；仅按近期趋势与有效 Carry 轻仓跟踪"
        if short_dir == "空" and mid_dir == "空":
            return "新上市·短中偏空", "远期历史不足；仅按近期趋势与有效 Carry 轻仓跟踪"
        return "新上市·震荡观察", "远期历史不足，不伪造三期共振；等待更多历史或短中周期共振"
    if long_score is None:
        raise ValueError("非新上市品种缺少远期分数")
    if long_dir == "多" and mid_dir == "多" and short_dir == "多" and composite >= 0.40:
        return "三期共振强多", "顺势主多，忌短期过热追高"
    if long_dir == "空" and mid_dir == "空" and short_dir == "空" and composite <= -0.40:
        return "三期共振强空", "顺势主空，防低仓单逼空"
    if mid_score >= 0.20 and long_score >= 0.0 and short_dir != "多":
        if composite <= -0.20:
            return "多头回调·短空占优", "远中偏多但近期/期限结构偏空，当前执行轻仓短空"
        return "顺大逆小·多头回调窗", "远中偏多但近期休整，等企稳切入"
    if mid_score <= -0.20 and long_score <= 0.0 and short_dir != "空":
        if composite >= 0.20:
            return "空头反弹·短多占优", "远中偏空但近期突破转强，当前执行轻仓试多"
        return "顺大逆小·空头反弹窗", "远中偏空但近期反弹，等转弱切入"
    if abs(composite) < 0.20:
        return "中性震荡观望", "多空信号抵消，暂观望"
    if (long_dir == "多" and mid_dir == "空") or (long_dir == "空" and mid_dir == "多"):
        return "周期错配·警惕左侧", "远中方向冲突，勿盲目重仓扛单"
    if (
        composite >= 0.20 and short_dir == "空" and long_dir == "空"
        and (gould_score is None or gould_score <= 0)
    ):
        return "趋势偏空·贴水对冲多", "趋势向下但现货深度升水保护，轻仓对冲勿追涨"
    if (
        composite <= -0.20 and short_dir == "多" and long_dir == "多"
        and (gould_score is None or gould_score >= 0)
    ):
        return "趋势偏多·升水对冲空", "趋势向上但远月深度升水压制，轻仓对冲防逼空"
    if composite > 0:
        return "偏多（非全共振）", "多头占优但非三期一致，轻仓顺势"
    return "偏空（非全共振）", "空头占优但非三期一致，轻仓顺势"


def evaluate_instrument(
    code: str,
    series: list[dict],
    vol_target: float = 0.15,
    vol_cap: float = 2.0,
    carry_span: int = 20,
    carry_scale: float = 0.10,
    wsr_info: dict | None = None,
    profile: str = DEFAULT_PROFILE,
    seasonal_carry_filter: bool = True,
) -> dict:
    """对单个品种计算近/中/远期完整多空指标、档位综合仓位分与风控字段。"""
    if profile not in PROFILES:
        raise ValueError(f"未知权重档位 {profile}，可选：{', '.join(PROFILES)}")
    cn_name, sector = meta_of(code)
    prices = [float(s["price_adj"]) for s in series]
    highs = [float(s.get("high_adj") or s["price_adj"]) for s in series]
    lows = [float(s.get("low_adj") or s["price_adj"]) for s in series]
    rets = [float(s["ret"]) for s in series]
    carries = [s.get("carry_ann") for s in series]

    don_seq = calc_donchian_signal(prices, highs, lows, entry=20, exit_n=10)
    kama_seq = calc_kama_dual_signal(prices, fast_p=10, slow_p=40)
    gould_seq = calc_goulding_state(rets, slow=252, fast=42)
    baltas_seq = calc_baltas_trend(rets, lookback=252)
    carry_ema_seq = calc_ema_nullable(carries, span=carry_span)

    don = float(don_seq[-1])
    kd = float(kama_seq[-1])
    long_available = len(series) >= LONG_HISTORY_BARS
    short_history = not long_available
    gould = float(gould_seq[-1]) if long_available else None
    baltas = float(baltas_seq[-1]) if long_available else None
    c_ema = carry_ema_seq[-1]
    # 当日原始 Carry 缺失时不得让旧 EMA 继续伪装成有效信号。
    carry_missing = carries[-1] is None or c_ema is None
    carry_sig = (
        max(-1.0, min(1.0, c_ema / carry_scale))
        if not carry_missing and c_ema is not None else 0.0
    )
    carry_seasonal_excluded = bool(seasonal_carry_filter and code in SEASONAL_NO_CARRY_CODES)

    # 1) 三周期投研视角：短史剔除长周期腿后重归一，而非把缺口当成数值中性。
    # 生鲜/跨作农副品种仍完整展示 Carry，但不允许其参与中期合成或实际仓位。
    hw = dict(HORIZON_WEIGHTS)
    if carry_missing or carry_seasonal_excluded:
        hw["carry"] = 0.0
    if short_history:
        hw["goulding"] = 0.0
        hw["baltas"] = 0.0
    short_score = (
        hw["donchian"] * don + hw["kama_dual"] * kd
    ) / (hw["donchian"] + hw["kama_dual"])
    mid_denom = hw["goulding"] + hw["carry"]
    gould_value = gould if gould is not None else 0.0
    mid_score = (
        (hw["goulding"] * gould_value + hw["carry"] * carry_sig) / mid_denom
        if mid_denom > 0 else 0.0
    )
    long_score = baltas

    # 2) 仓位权重引擎（按 --profile 决定综合得分与目标波动率仓位）
    pw = dict(PROFILES[profile][1])
    if carry_missing or carry_seasonal_excluded:
        pw["carry"] = 0.0
    if short_history:
        pw["goulding"] = 0.0
        pw["baltas"] = 0.0
    pw_sum = sum(pw.values())
    if pw_sum <= 1e-12:
        # 极端兜底：退回 KAMA 双线
        pw = {"donchian": 0.0, "kama_dual": 1.0, "goulding": 0.0, "carry": 0.0, "baltas": 0.0}
        pw_sum = 1.0
    composite = (
        pw["donchian"] * don
        + pw["kama_dual"] * kd
        + pw["goulding"] * gould_value
        + pw["carry"] * carry_sig
        + pw["baltas"] * (baltas if baltas is not None else 0.0)
    ) / pw_sum
    orig_pw = PROFILES[profile][1]
    weighted_uninflated = (
        orig_pw["donchian"] * don
        + orig_pw["kama_dual"] * kd
        + orig_pw["goulding"] * (gould_value if not short_history else 0.0)
        + orig_pw["carry"] * (carry_sig if not (carry_missing or carry_seasonal_excluded) else 0.0)
        + orig_pw["baltas"] * ((baltas if baltas is not None else 0.0) if not short_history else 0.0)
    ) / max(sum(orig_pw.values()), 1e-12)

    short_dir = dir_label(short_score, 0.25)
    mid_dir = dir_label(mid_score, 0.20)
    long_dir = dir_label(long_score, 0.20) if long_score is not None else "新上市"
    bucket, advice = classify_bucket(
        short_dir, mid_dir, long_dir, short_score, mid_score, long_score, composite, gould
    )

    # 期限结构标签与趋势一致性
    if carry_missing:
        carry_label = "缺口"
    elif c_ema >= 0.03:
        carry_label = "现货升水(Back)"
    elif c_ema <= -0.03:
        carry_label = "期货升水(Contango)"
    else:
        carry_label = "近远平水"
    if carry_seasonal_excluded and not carry_missing:
        carry_label = f"{carry_label}(季节性禁入)"

    mid_divergence = bool(
        not short_history and not carry_missing and not carry_seasonal_excluded and gould is not None
        and ((gould >= 0.5 and carry_sig <= -0.3) or (gould <= -0.5 and carry_sig >= 0.3))
    )

    # 波动率与仓位缩放（单品种名义杠杆，后续在组合层除以有效品种数得到组合权重）
    vol20 = calc_realized_vol(rets, 20)
    if math.isnan(vol20) or vol20 <= 1e-8:
        raw_lev = 0.0
    else:
        raw_lev = composite * min(vol_target / vol20, vol_cap)

    # 辅助指标：20 日涨跌、近 5/20 日持仓变化、近 3 年复权价/Carry 历史分位
    ret20 = (prices[-1] / prices[-21] - 1.0) * 100.0 if len(prices) >= 21 else float("nan")
    ois = [s.get("oi") for s in series]
    oi_now = ois[-1]
    oi_chg5 = (
        ((oi_now / ois[-6]) - 1.0) * 100.0
        if oi_now and len(ois) >= 6 and ois[-6] and ois[-6] > 0
        else None
    )
    oi_chg20 = (
        ((oi_now / ois[-21]) - 1.0) * 100.0
        if oi_now and len(ois) >= 21 and ois[-21] and ois[-21] > 0
        else None
    )

    hist_win = prices[-756:] if len(prices) >= 756 else prices
    price_pct = percentile_rank(hist_win, prices[-1])
    if price_pct is None:
        pos_zone = "未知"
    elif price_pct <= 20.0:
        pos_zone = "低位(高多头赔率)"
    elif price_pct >= 80.0:
        pos_zone = "高位(防拥挤追高)"
    else:
        pos_zone = "中枢"
    if short_history:
        pos_zone += "(上市以来短史)"

    valid_carries = [v for v in carries[-756:] if v is not None]
    carry_pct = (
        percentile_rank(valid_carries, c_ema)
        if not carry_missing and c_ema is not None and valid_carries else None
    )

    # 换月预警
    last_bar = series[-1]
    as_of = last_bar["trade_date"]
    delist = last_bar.get("delist_date")
    days_to_delist = None
    roll_alert = ""
    if delist:
        d_now = parse_ymd(as_of)
        d_end = parse_ymd(delist)
        if d_now and d_end:
            days_to_delist = (d_end - d_now).days
            if days_to_delist <= 30:
                roll_alert = f"距交割{days_to_delist}天(临近换月)"
    recent_roll = any(b.get("roll") for b in series[-5:])
    if recent_roll:
        roll_alert = (roll_alert + "；" if roll_alert else "") + "近5日已换月"

    return {
        "code": code,
        "name": cn_name,
        "sector": sector,
        "as_of": as_of,
        "bars": len(series),
        "long_available": long_available,
        "short_history": short_history,
        "price_pct_basis": "近3年" if long_available else "上市以来短史",
        "contract": last_bar["contract"],
        "delist_date": delist,
        "days_to_delist": days_to_delist,
        "roll_alert": roll_alert,
        "raw_close": last_bar["raw_close"],
        "ret1_pct": last_bar["ret"] * 100.0,
        "ret20_pct": ret20,
        "vol20_pct": vol20 * 100.0 if not math.isnan(vol20) else None,
        "oi": oi_now,
        "oi_chg5_pct": oi_chg5,
        "oi_chg20_pct": oi_chg20,
        # 三周期核心分数与子信号
        "donchian": don,
        "kama_dual": kd,
        "goulding": gould,
        "carry_raw_pct": (last_bar["carry_ann"] * 100.0) if last_bar.get("carry_ann") is not None else None,
        "carry_ema20_pct": (c_ema * 100.0) if not carry_missing and c_ema is not None else None,
        "carry_sig": carry_sig,
        "carry_label": carry_label,
        "carry_near": last_bar.get("carry_near"),
        "carry_far": last_bar.get("carry_far"),
        "carry_near_close": last_bar.get("carry_near_close"),
        "carry_far_close": last_bar.get("carry_far_close"),
        "carry_dt_months": last_bar.get("carry_dt_months"),
        "carry_missing": carry_missing,
        "carry_seasonal_excluded": carry_seasonal_excluded,
        "baltas": baltas,
        "short_score": short_score,
        "mid_score": mid_score,
        "long_score": long_score,
        "short_dir": short_dir,
        "mid_dir": mid_dir,
        "long_dir": long_dir,
        "mid_divergence": mid_divergence,
        "composite": composite,
        "uninflated_strength": weighted_uninflated,
        "strong_resonance": bucket in {"三期共振强多", "三期共振强空"},
        "composite_dir": dir_label(composite, 0.20),
        "bucket": bucket,
        "advice": advice,
        "raw_lev": raw_lev,
        "target_weight_pct": 0.0,  # 组合层归一化后的理论目标权重
        "exec_weight_pct": 0.0,  # 经换手缓冲带过滤后的实际执行权重
        "weight_pct": 0.0,  # 等同 exec_weight_pct（兼容读取）
        "rebalance_action": "首建",
        "profile": profile,
        "price_pct": price_pct,
        "pos_zone": pos_zone,
        "carry_pct": carry_pct,
        "wsr": wsr_info,
    }


# --------------------------------------------------------------------------- #
# 状态对比与报告生成
# --------------------------------------------------------------------------- #

def load_state(path: str) -> dict | None:
    p = Path(path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_state(path: str, payload: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(p) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def state_config_changed(
    prev_state: dict | None,
    universe_signature: str,
    profile: str,
    seasonal_carry_filter: bool = True,
    portfolio_vol_target: float = 0.10,
    top_n: int = 0,
    top_n_hold_ratio: float = 1.5,
) -> bool:
    """品种范围、权重或波控配置改变时重置缓冲带，禁止沿用不兼容旧仓位。"""
    if not prev_state:
        return False
    prev_params = prev_state.get("params") or {}
    return (
        prev_params.get("universe_signature") != universe_signature
        or prev_params.get("profile") != profile
        or bool(prev_params.get("seasonal_carry_filter", seasonal_carry_filter))
        != seasonal_carry_filter
        or not math.isclose(
            float(prev_params.get("portfolio_vol_target", portfolio_vol_target)),
            portfolio_vol_target,
            rel_tol=0.0,
            abs_tol=1e-12,
        )
        or int(prev_params.get("top_n", 0)) != int(top_n)
        or not math.isclose(
            float(prev_params.get("top_n_hold_ratio", top_n_hold_ratio)),
            top_n_hold_ratio,
            rel_tol=0.0,
            abs_tol=1e-12,
        )
    )


def apply_rebalance_buffer(
    items: list[dict],
    prev_state: dict | None,
    buffer_pct: float = 0.20,
    vol_target: float = 0.15,
    port_vol_mult: float = 1.0,
    top_n: int = 0,
    top_n_hold_ratio: float = 1.5,
) -> dict[str, int]:
    """对组合目标权重施加换手缓冲带（Carver 经典降换手规则）。

    当与上期同向、未换月且目标权重变动 < buffer_pct * max(|上期权重|, 基准参考权重) 时，
    保持上期生效权重不变并标记「缓冲带免动」；否则执行调仓。
    返回动作计数统计字典。
    """
    n_active = len(items)
    prev_map = {x["code"]: x for x in (prev_state.get("items") or [])} if prev_state else {}
    min_ref_pct = (vol_target / n_active) * port_vol_mult * 100.0 if n_active else 0.0
    counts = {"rebalance": 0, "roll": 0, "hold": 0, "init": 0}
    selected_codes = set(select_top_n(items, prev_state, top_n, top_n_hold_ratio)) if top_n > 0 else set()
    denom = max(top_n, len(selected_codes)) if top_n > 0 else n_active

    for it in items:
        chosen = top_n <= 0 or it["code"] in selected_codes
        it["base_weight_pct"] = (it["raw_lev"] / denom) * 100.0 if denom and chosen else 0.0
        tgt = (it["raw_lev"] / denom) * port_vol_mult * 100.0 if denom and chosen else 0.0
        it["target_weight_pct"] = tgt
        old = prev_map.get(it["code"])
        if top_n > 0 and not chosen:
            prev_w = float(old.get("exec_weight_pct", old.get("weight_pct", 0.0))) if old else 0.0
            it["exec_weight_pct"] = 0.0
            it["weight_pct"] = 0.0
            if abs(prev_w) > 1e-6:
                it["rebalance_action"] = "需调仓(轮出)"
                counts["rebalance"] += 1
            else:
                it["rebalance_action"] = "未入精选池"
            continue
        if not old:
            it["exec_weight_pct"] = tgt
            it["weight_pct"] = tgt
            it["rebalance_action"] = "首建"
            counts["init"] += 1
            continue

        prev_w = float(old.get("exec_weight_pct", old.get("weight_pct", 0.0)))
        prev_contract = old.get("contract")

        if prev_contract and prev_contract != it["contract"]:
            it["exec_weight_pct"] = tgt
            it["weight_pct"] = tgt
            it["rebalance_action"] = "换月移仓"
            counts["roll"] += 1
            continue

        if buffer_pct <= 0.0:
            it["exec_weight_pct"] = tgt
            it["weight_pct"] = tgt
            it["rebalance_action"] = "需调仓" if abs(tgt - prev_w) > 1e-6 else "无变化"
            counts["rebalance" if abs(tgt - prev_w) > 1e-6 else "hold"] += 1
            continue

        # 方向翻转或开关仓直接执行
        if prev_w * tgt <= 0.0:
            if abs(prev_w) < 1e-6 and abs(tgt) < 1e-6:
                it["exec_weight_pct"] = 0.0
                it["weight_pct"] = 0.0
                it["rebalance_action"] = "空仓观望"
                counts["hold"] += 1
            else:
                it["exec_weight_pct"] = tgt
                it["weight_pct"] = tgt
                it["rebalance_action"] = "需调仓(转向)"
                counts["rebalance"] += 1
            continue

        ref_w = max(abs(prev_w), min_ref_pct)
        drift = abs(tgt - prev_w)
        if drift <= 1e-4:
            it["exec_weight_pct"] = prev_w
            it["weight_pct"] = prev_w
            it["rebalance_action"] = "持仓一致"
            counts["hold"] += 1
        elif drift < buffer_pct * ref_w:
            it["exec_weight_pct"] = prev_w
            it["weight_pct"] = prev_w
            it["rebalance_action"] = "缓冲带免动"
            counts["hold"] += 1
        else:
            it["exec_weight_pct"] = tgt
            it["weight_pct"] = tgt
            it["rebalance_action"] = "需调仓"
            counts["rebalance"] += 1

    return counts


def diff_states(prev_state: dict | None, items: list[dict]) -> list[str]:
    if not prev_state or not prev_state.get("items"):
        return ["首次运行，无历史状态可比对。"]
    prev_map = {x["code"]: x for x in prev_state["items"]}
    changes: list[str] = []
    for it in items:
        c = it["code"]
        old = prev_map.get(c)
        if not old:
            changes.append(f"+ 新增品种 {it['name']}({c})：{it['bucket']}（综合分 {it['composite']:+.2f}）")
            continue
        notes = []
        if old.get("contract") and old["contract"] != it["contract"]:
            notes.append(f"主力换月 {old['contract']}→{it['contract']}")
        if old.get("composite_dir") != it["composite_dir"]:
            notes.append(f"综合方向 {old.get('composite_dir')}→{it['composite_dir']}")
        elif old.get("bucket") != it["bucket"]:
            notes.append(f"分桶 {old.get('bucket')}→{it['bucket']}")
        dw = it["weight_pct"] - float(old.get("weight_pct", 0.0))
        if abs(dw) >= 1.5:
            notes.append(f"权重 {old.get('weight_pct', 0.0):+.1f}%→{it['weight_pct']:+.1f}%")
        if notes:
            changes.append(f"- {it['name']}({c})：{'；'.join(notes)}")
    return changes or ["较上期无显著方向或仓位变动。"]


def build_sector_summary(items: list[dict]) -> list[dict]:
    """按七大板块汇总多空计数、均值综合分与均值 Carry_EMA20（%）。"""
    order = ["贵金属", "有色", "黑色", "能化", "新能源", "农产品", "航运"]
    grouped: dict[str, list[dict]] = {name: [] for name in order}
    for item in items:
        grouped.setdefault(item.get("sector", "其他"), []).append(item)
    rows: list[dict] = []
    for sector in order + [name for name in grouped if name not in order]:
        members = grouped.get(sector) or []
        if not members and sector not in order:
            continue
        carries = [
            float(item["carry_ema20_pct"])
            for item in members
            if item.get("carry_ema20_pct") is not None
        ]
        scores = [float(item.get("composite") or 0.0) for item in members]
        rows.append({
            "sector": sector,
            "count": len(members),
            "long_count": sum(1 for item in members if item.get("composite_dir") == "多"),
            "short_count": sum(1 for item in members if item.get("composite_dir") == "空"),
            "neutral_count": sum(1 for item in members if item.get("composite_dir") == "中性"),
            "mean_composite": round(statistics.mean(scores), 4) if scores else None,
            "mean_carry_ema20": round(statistics.mean(carries), 4) if carries else None,
        })
    return rows


def _fmt(v: float | None, fmt_str: str = "{:+.2f}", na: str = "—") -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return na
    return fmt_str.format(v)


def build_markdown_report(
    items: list[dict],
    skipped: list[tuple[str, str]],
    changes: list[str],
    prev_as_of: str | None,
    wsr_date: str | None,
    params: dict,
) -> tuple[str, str]:
    """生成 (终端精简摘要, 落盘完整 Markdown 报告)。"""
    as_of_dates = sorted({it["as_of"] for it in items})
    latest_as_of = as_of_dates[-1] if as_of_dates else "N/A"
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    # 按综合得分绝对值 / 方向排序（强多在前，强空在后）
    ranked = sorted(items, key=lambda x: (-x["composite"], x["code"]))

    # 分桶归集
    strong_long = [x for x in ranked if x["bucket"] == "三期共振强多"]
    strong_short = [x for x in ranked if x["bucket"] == "三期共振强空"]
    pullback_long = [x for x in ranked if x["bucket"] == "顺大逆小·多头回调窗"]
    rebound_short = [x for x in ranked if x["bucket"] == "顺大逆小·空头反弹窗"]
    mismatch = [x for x in ranked if x["bucket"] == "周期错配·警惕左侧"]
    short_items = [x for x in ranked if x["short_history"]]
    high_vol_items = [
        x for x in ranked if x["vol20_pct"] is not None and x["vol20_pct"] >= HIGH_VOLATILITY_PCT
    ]

    # 板块汇总
    sec_map: dict[str, list[dict]] = {}
    for it in items:
        sec_map.setdefault(it["sector"], []).append(it)
    sec_rows = []
    for sec, arr in sec_map.items():
        avg_c = statistics.mean(x["composite"] for x in arr)
        avg_carry = [x["carry_ema20_pct"] for x in arr if x["carry_ema20_pct"] is not None]
        mc = statistics.mean(avg_carry) if avg_carry else None
        n_l = sum(1 for x in arr if x["composite_dir"] == "多")
        n_s = sum(1 for x in arr if x["composite_dir"] == "空")
        sec_rows.append((sec, len(arr), avg_c, mc, n_l, n_s))
    sec_rows.sort(key=lambda x: -x[2])

    # 总名义多空敞口
    gross_long = sum(x["weight_pct"] for x in items if x["weight_pct"] > 0)
    gross_short = sum(-x["weight_pct"] for x in items if x["weight_pct"] < 0)
    net_exp = gross_long - gross_short
    profile_key = params.get("profile", DEFAULT_PROFILE)
    profile_label = PROFILES.get(profile_key, (profile_key, {}))[0]
    buf_pct = float(params.get("rebalance_buffer", 0.20))
    buf_counts = params.get("buffer_counts") or {}
    port_target = float(params.get("portfolio_vol_target", 0.0))
    port_win = int(params.get("portfolio_vol_win", 60))
    port_mult = float(params.get("portfolio_vol_multiplier", 1.0))
    port_base_vol = params.get("portfolio_base_vol")
    port_samples = int(params.get("portfolio_vol_samples", 0))
    if port_target <= 0:
        port_status = "组合波控：已关闭（纯 1/N 等分基础权重）"
        if params.get("portfolio_vol_auto_disabled"):
            port_status += "；自定义有效品种 <5，默认防放大"
    elif port_base_vol is None:
        port_status = (
            f"组合波控：目标 {port_target:.1%} / {port_win}日基础样本不足"
            f"（{port_samples}/{port_win}），二次缩放降级 1.00x"
        )
    else:
        port_status = (
            f"组合波控：目标 {port_target:.1%} / {port_win}日基础波动 "
            f"{port_base_vol:.2%} → 二次缩放 {port_mult:.2f}x"
        )
    seasonal_status = (
        f"季节性Carry过滤：{'开' if params.get('seasonal_carry_filter', True) else '关'}"
        "（LH/C/JD/AP/PK/A/RM 禁用Carry入仓，保留客观展示）"
        if params.get("seasonal_carry_filter", True) else
        "季节性Carry过滤：关（所有有效Carry均可入仓）"
    )

    # --- 1) 终端摘要（精简、可直接呈现给用户） ---
    s_lines: list[str] = []
    s_lines.append(f"=== 商品期货三周期多空信号（数据截至 {latest_as_of}｜生成 {now_str}）===")
    s_lines.append(f"品种池：{params.get('universe_display', '未标注')}")
    s_lines.append(port_status + "｜" + seasonal_status)
    s_lines.append(
        f"仓位引擎：{profile_key}（{profile_label}）｜换手缓冲带：{buf_pct*100:.0f}%"
        + (
            f"（调仓 {buf_counts.get('rebalance', 0)} / 换月 {buf_counts.get('roll', 0)} / "
            f"免动 {buf_counts.get('hold', 0)} / 首建 {buf_counts.get('init', 0)}）"
            if buf_counts
            else ""
        )
    )
    s_lines.append(
        f"覆盖品种：{len(items)} 个（缺口/跳过 {len(skipped)} 个）｜"
        f"组合执行敞口：多头 +{gross_long:.1f}% / 空头 -{gross_short:.1f}% / 净敞口 {net_exp:+.1f}%"
        + ("｜只读快照(--dry-run)" if params.get("dry_run") else "")
    )
    if wsr_date:
        s_lines.append(f"仓单快照日期：{wsr_date}")

    s_lines.append("\n【重点共振清单】")
    s_lines.append(
        "  • 三期共振强多："
        + ("、".join(f"{x['name']}({x['code']} {x['composite']:+.2f} 权{x['weight_pct']:+.1f}%)" for x in strong_long)
           if strong_long else "无")
    )
    s_lines.append(
        "  • 三期共振强空："
        + ("、".join(f"{x['name']}({x['code']} {x['composite']:+.2f} 权{x['weight_pct']:+.1f}%)" for x in strong_short)
           if strong_short else "无")
    )
    if pullback_long:
        s_lines.append(
            "  • 多头回调观察窗："
            + "、".join(f"{x['name']}({x['code']})" for x in pullback_long)
        )
    if rebound_short:
        s_lines.append(
            "  • 空头反弹观察窗："
            + "、".join(f"{x['name']}({x['code']})" for x in rebound_short)
        )
    if mismatch:
        s_lines.append(
            "  • 周期错配警惕左侧："
            + "、".join(f"{x['name']}({x['code']} 远{x['long_dir']}/中{x['mid_dir']})" for x in mismatch)
        )

    s_lines.append("\n【全品种三周期多空总表】（按综合得分降序）")
    s_lines.append(
        f"{'品种':<12s} {'板块':<5s} {'主力':<10s} {'现价':>8s} {'近':>3s} {'中':>3s} {'远':>3s} "
        f"{'Carry20':>8s} {'综合':>6s} {'权%':>6s} {'分位':>5s} {'调仓':<8s} {'共振结论'}"
    )
    s_lines.append("-" * 112)
    for x in ranked:
        tag = f"{x['name']}({x['code'].split('.')[0]})"
        div_mark = "*" if x["mid_divergence"] else ""
        s_lines.append(
            f"{tag:<12s} {x['sector']:<5s} {x['contract'].split('.')[0]:<10s} "
            f"{x['raw_close']:8.1f} {x['short_dir']:>3s} {x['mid_dir']+div_mark:>3s} {x['long_dir']:>3s} "
            f"{_fmt(x['carry_ema20_pct'], '{:+6.1f}%'):>8s} {x['composite']:+6.2f} "
            f"{x['weight_pct']:+5.1f}% {_fmt(x['price_pct'], '{:4.0f}%'):>5s} "
            f"{x.get('rebalance_action', '首建'):<8s} {x['bucket']}"
        )

    # 换月预警
    roll_items = [x for x in ranked if x["roll_alert"]]
    if roll_items:
        s_lines.append("\n【换月/交割提醒】")
        for x in roll_items:
            s_lines.append(f"  - {x['name']}({x['contract']})：{x['roll_alert']}")

    if short_items:
        s_lines.append(
            "\n【新上市短史】"
            + "、".join(f"{x['name']}({x['code']} {x['bars']}根)" for x in short_items)
            + "；远期不伪造趋势，长周期权重已剔除并重归一。"
        )
    if high_vol_items:
        s_lines.append(
            "\n【高波动风控】"
            + "、".join(f"{x['name']}({x['vol20_pct']:.1f}%)" for x in high_vol_items)
            + "；高波动品种须严格执行波动率缩放，忌等手数重仓。"
        )

    # 变动
    s_lines.append(f"\n【较上期变化】（上期：{prev_as_of or '无'}）")
    for ch in changes[:12]:
        s_lines.append(f"  {ch}")
    if len(changes) > 12:
        s_lines.append(f"  ...（共 {len(changes)} 条变动，完整见报告文件）")

    if skipped:
        s_lines.append("\n【跳过/缺口品种】")
        for c, why in skipped:
            s_lines.append(f"  - {c}：{why}")

    summary = "\n".join(s_lines)

    # --- 2) 完整 Markdown 报告 ---
    m: list[str] = []
    m.append(f"# 商品期货近/中/远期多空信号报告（{latest_as_of}）\n")
    m.append("> 仅供研究参考，不构成投资建议。所有信号严格按前收盘无前视口径计算；"
             "量化分位仅作赔率/过热提示，远期产能与产业基本面需结合人工或 Agent 专项核查。\n")
    m.append(f"- **生成时间**：{now_str}")
    m.append(f"- **品种池**：{params.get('universe_display', '未标注')}")
    m.append(f"- **{port_status}**；{seasonal_status}")
    m.append(f"- **数据截止交易日**：{latest_as_of}（仓单日报：{wsr_date or '未获取/降级'}）")
    m.append(f"- **覆盖品种**：{len(items)} 个（缺口/跳过 {len(skipped)} 个）")
    m.append(
        f"- **波动率目标口径**：单品种年化波动率目标 {params['vol_target']*100:.0f}%（杠杆上限 {params['vol_cap']:.1f}x），"
        f"组合执行名义敞口：多头 **+{gross_long:.1f}%** / 空头 **-{gross_short:.1f}%** / 净敞口 **{net_exp:+.1f}%**"
    )
    m.append(
        f"- **仓位权重引擎**：`{profile_key}`（{profile_label}）；换手缓冲带 `{buf_pct*100:.0f}%`"
        "（同向、未换月且目标仓位变动小于缓冲带时维持原仓免动）；"
        "三周期投研视角（近期 Donchian+KAMA / 中期 Goulding+Carry / 远期 Baltas+3年分位）始终完整展示。\n"
    )

    m.append("## 一、三周期共振分桶（先看结论）\n")
    m.append(
        f"- **三期共振强多（{len(strong_long)}）**："
        + ("、".join(f"**{x['name']}**（{x['code']}，综合 `{x['composite']:+.2f}`，权 `{x['weight_pct']:+.1f}%`）" for x in strong_long)
           if strong_long else "无")
    )
    m.append(
        f"- **三期共振强空（{len(strong_short)}）**："
        + ("、".join(f"**{x['name']}**（{x['code']}，综合 `{x['composite']:+.2f}`，权 `{x['weight_pct']:+.1f}%`）" for x in strong_short)
           if strong_short else "无")
    )
    m.append(
        f"- **顺大逆小·多头回调窗（{len(pullback_long)}）**："
        + ("、".join(f"{x['name']}({x['code']})" for x in pullback_long) if pullback_long else "无")
    )
    m.append(
        f"- **顺大逆小·空头反弹窗（{len(rebound_short)}）**："
        + ("、".join(f"{x['name']}({x['code']})" for x in rebound_short) if rebound_short else "无")
    )
    m.append(
        f"- **周期错配·警惕左侧（{len(mismatch)}）**："
        + ("、".join(f"{x['name']}({x['code']}，远{x['long_dir']}/中{x['mid_dir']})" for x in mismatch)
           if mismatch else "无")
    )
    m.append("")

    m.append("## 二、板块多空强弱概览\n")
    m.append("| 板块 | 品种数 | 平均综合得分 | 平均 Carry(EMA20) | 偏多 | 偏空 |")
    m.append("|---|---:|---:|---:|---:|---:|")
    for sec, cnt, avg_c, mc, nl, ns in sec_rows:
        m.append(f"| {sec} | {cnt} | {avg_c:+.2f} | {_fmt(mc, '{:+.1f}%')} | {nl} | {ns} |")
    m.append("")

    m.append("## 三、全品种三周期多空全景表\n")
    m.append("> 注：中期方向带 `*` 表示「中期趋势（Goulding）与期限结构（Carry）方向背离」，建议提高警惕。\n")
    m.append(
        "| 品种 | 板块 | 主力合约 | 现价 | 近期 | 中期 | 远期 | Carry(EMA20) | 期限结构 | "
        "综合分 | 目标权% | 执行权% | 调仓动作 | 3年价分位 | 20日波动 | 共振结论 | 动作提示 |"
    )
    m.append("|---|---|---|---:|:---:|:---:|:---:|---:|---|---:|---:|---:|---|---:|---:|---|---|")
    for x in ranked:
        div_mark = "*" if x["mid_divergence"] else ""
        long_text = (
            "新上市" if x["short_history"] else f"{x['long_dir']}({x['long_score']:+.2f})"
        )
        m.append(
            f"| {x['name']}({x['code']}) | {x['sector']} | {x['contract']} | {x['raw_close']:.1f} "
            f"| {x['short_dir']}({x['short_score']:+.2f}) | {x['mid_dir']}{div_mark}({x['mid_score']:+.2f}) "
            f"| {long_text} | {_fmt(x['carry_ema20_pct'], '{:+.1f}%')} "
            f"| {x['carry_label']} | **{x['composite']:+.2f}** | {x.get('target_weight_pct', x['weight_pct']):+.1f}% "
            f"| {x['weight_pct']:+.1f}% | {x.get('rebalance_action', '首建')} "
            f"| {_fmt(x['price_pct'], '{:.0f}%')}({x['pos_zone']}) | {_fmt(x['vol20_pct'], '{:.1f}%')} "
            f"| {x['bucket']} | {x['advice']} |"
        )
    m.append("")

    m.append("## 四、各品种子信号、期限结构与仓单明细\n")
    m.append(
        "| 品种 | Donchian | KAMA双线 | Goulding | Carry信号 | Baltas | 近月/远月配对 | "
        "原始年化Carry | 20日涨跌 | OI 5日/20日 | 注册仓单(增减) | 换月提醒 |"
    )
    m.append("|---|---:|---:|---:|---:|---:|---|---:|---:|---|---|---|")
    for x in ranked:
        pair = (
            f"{x['carry_near'].split('.')[0]}({x['carry_near_close']:.0f})/"
            f"{x['carry_far'].split('.')[0]}({x['carry_far_close']:.0f}) [{x['carry_dt_months']}M]"
            if x["carry_near"] and x["carry_far"]
            else "缺配对"
        )
        oi_txt = f"{_fmt(x['oi_chg5_pct'], '{:+.1f}%')} / {_fmt(x['oi_chg20_pct'], '{:+.1f}%')}"
        wsr = x.get("wsr")
        wsr_txt = (
            f"{wsr['vol']:.0f}({wsr['vol_chg']:+.0f}){wsr.get('unit', '')}"
            if wsr
            else "—"
        )
        m.append(
            f"| {x['name']}({x['code'].split('.')[0]}) | {x['donchian']:+.0f} | {x['kama_dual']:+.0f} "
            f"| {_fmt(x['goulding'], '{:+.1f}')} | {x['carry_sig']:+.2f} "
            f"| {_fmt(x['baltas'], '{:+.2f}')} | {pair} "
            f"| {_fmt(x['carry_raw_pct'], '{:+.1f}%')} | {_fmt(x['ret20_pct'], '{:+.1f}%')} "
            f"| {oi_txt} | {wsr_txt} | {x['roll_alert'] or '正常'} |"
        )
    m.append("")

    m.append(f"## 五、较上期状态变动（上期：{prev_as_of or '首次运行'}）\n")
    m.extend(changes)
    m.append("")

    if skipped:
        m.append("## 六、数据缺口与跳过品种\n")
        for c, why in skipped:
            m.append(f"- `{c}`：{why}")
        m.append("")

    m.append("## 七、短史与高波动风控\n")
    if short_items:
        m.append(
            "- **新上市**："
            + "、".join(f"{x['name']}({x['bars']}根)" for x in short_items)
            + "。远期标 `新上市`，Goulding/Baltas 不参与加权；价格分位仅基于上市以来短史。"
        )
    else:
        m.append("- 无 253 根以下的短史品种。")
    if high_vol_items:
        m.append(
            "- **高波动**："
            + "、".join(f"{x['name']}({x['vol20_pct']:.1f}%)" for x in high_vol_items)
            + "。**高波动品种须严格执行波动率缩放，忌等手数重仓。**"
        )
    else:
        m.append("- 无 20 日年化波动率达到 35% 的品种。\n")

    m.append("## 八、下一步（混合型基本面复核提示）\n")
    m.append("上述结论为纯客观量化三周期信号（趋势 + 期限结构 Carry + 波动率仓位）。"
             "对于拟实盘跟踪的「三期共振强多 / 强空」品种，建议进一步核查："
             "① **远期**：产能投放周期与行业现金成本位置；"
             "② **中期**：周度显性库存斜率、开工率与现货基差；"
             "③ **近期**：交割月仓单虚实盘比与宏观事件催化。\n")

    return summary, "\n".join(m)


# --------------------------------------------------------------------------- #
# 诊断模式 & CLI 入口
# --------------------------------------------------------------------------- #

def do_plan(universe: list[str], cache_dir: str) -> int:
    today = dt.date.today()
    print(f"=== 期货缓存诊断（目录：{cache_dir}）===")
    print(f"{'代码':<10s} {'品种':<8s} {'根数':>6s} {'首日':<10s} {'末日':<10s} {'距今天':>6s} {'Carry覆盖':>9s} {'状态'}")
    print("-" * 78)
    for code in universe:
        cn, _ = meta_of(code)
        ser = load_cache(cache_dir, code)
        if not ser:
            print(f"{code:<10s} {cn:<8s} {'0':>6s} {'—':<10s} {'—':<10s} {'—':>6s} {'—':>9s} 缺失(需刷库)")
            continue
        last_d = parse_ymd(ser[-1]["trade_date"])
        gap = (today - last_d).days if last_d else 999
        c_ok = sum(1 for b in ser if b.get("carry_ann") is not None)
        cov = c_ok / len(ser) * 100.0
        if len(ser) >= 260 and gap <= 10 and cov >= 50:
            status = "正常"
        elif 60 <= len(ser) < 260 and gap <= 10:
            status = "正常(短史)"
        else:
            status = "需刷新"
        print(
            f"{code:<10s} {cn:<8s} {len(ser):>6d} {ser[0]['trade_date']:<10s} "
            f"{ser[-1]['trade_date']:<10s} {gap:>5d}天 {cov:>8.1f}% {status}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="商品期货近/中/远期多空信号引擎（趋势 + 期限结构 Carry + 波动率仓位）"
    )
    ap.add_argument(
        "--universe",
        default=DEFAULT_UNIVERSE_NAME,
        choices=list(UNIVERSE_PRESETS.keys()),
        help="品种池档位：standard(默认38) / core20 / emerging(16) / all_active(59)",
    )
    ap.add_argument(
        "--codes",
        default="",
        help="指定品种代码（逗号分隔，支持 LC,SI,PS,EC 等简写；填写则覆盖 --universe）",
    )
    ap.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR, help="本地行情+Carry 缓存目录")
    ap.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="报告与状态输出目录")
    ap.add_argument("--state", default="", help="状态文件路径（默认 <out-dir>/state.json）")
    ap.add_argument("--token", default=None, help="Tushare Pro token（覆盖环境变量/.env）")
    ap.add_argument("--full-days", type=int, default=1500, help="首次全量刷库回看自然日数（默认 1500≈4年）")
    ap.add_argument("--min-bars", type=int, default=60, help="计算所需最少交易日根数（默认 60，短史自动降级）")
    ap.add_argument("--top-n", type=int, default=0, help="Top-N 跨板块浓缩持仓数；0=全池覆盖（默认）")
    ap.add_argument("--top-n-hold-ratio", type=float, default=1.5, help="Top-N 老仓排名保持缓冲倍数（默认 1.5）")
    ap.add_argument("--max-stale-days", type=int, default=10, help="缓存过期门禁自然天数（默认 10）")
    ap.add_argument("--vol-target", type=float, default=0.15, help="单品种年化波动率目标（默认 0.15）")
    ap.add_argument("--vol-cap", type=float, default=2.0, help="单品种杠杆上限（默认 2.0）")
    ap.add_argument(
        "--profile",
        default=DEFAULT_PROFILE,
        choices=list(PROFILES.keys()),
        help="仓位权重引擎档位：core2_rp(默认,KAMA35+Carry65) / core2_eq(50/50) / core3(三腿) / full(四维)",
    )
    ap.add_argument(
        "--rebalance-buffer",
        type=float,
        default=0.20,
        help="换手缓冲带阈值（默认 0.20，即同向变动 <20%% 免动；0 关闭）",
    )
    ap.add_argument(
        "--seasonal-carry-filter",
        choices=["true", "false"],
        default="true",
        help="对生鲜/跨作农副品种(LH/C/JD/AP/PK/A/RM)禁用Carry入仓，仅按趋势定仓（默认 true）",
    )
    ap.add_argument(
        "--portfolio-vol-target",
        type=float,
        default=0.10,
        help="组合层目标年化波动率（默认 0.10=10%%；0 关闭二次缩放）",
    )
    ap.add_argument("--portfolio-vol-win", type=int, default=60, help="组合基础轨迹波动窗口（默认 60）")
    ap.add_argument("--portfolio-vol-cap", type=float, default=4.0, help="组合二次缩放上限（默认 4.0x）")
    ap.add_argument("--carry-span", type=int, default=20, help="Carry EMA 平滑窗口（默认 20）")
    ap.add_argument("--carry-scale", type=float, default=0.10, help="Carry 连续信号封顶年化率（默认 0.10）")
    ap.add_argument("--fetch-only", action="store_true", help="仅增量刷库，不生成信号报告")
    ap.add_argument("--no-fetch", action="store_true", help="跳过刷库，直接读本地缓存计算")
    ap.add_argument("--plan", action="store_true", help="仅诊断本地缓存状态，不取数不计算")
    ap.add_argument("--dry-run", action="store_true", help="只读快照：出报告但不回写 state.json")
    ap.add_argument("--allow-stale", action="store_true", help="允许使用超过 max-stale-days 的历史缓存")
    ap.add_argument("--no-wsr", action="store_true", help="跳过仓单日报查询")
    ap.add_argument("--json", default="", help="将完整结构化结果写入指定 JSON 文件")
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    portfolio_target_explicit = any(
        arg == "--portfolio-vol-target" or arg.startswith("--portfolio-vol-target=")
        for arg in raw_argv
    )
    args = ap.parse_args(raw_argv)

    universe_key, universe_label, universe = resolve_universe(args.codes, args.universe)
    universe_display = f"{universe_key} · {universe_label}({len(universe)})"
    if not universe:
        print("品种列表为空，请检查 --codes 参数。", file=sys.stderr)
        return 2

    if args.plan:
        return do_plan(universe, args.cache_dir)

    state_file = args.state or os.path.join(args.out_dir, "state.json")
    token = resolve_token(args.token)

    # 第 1 步：增量刷库（除非 --no-fetch）
    if not args.no_fetch:
        if not token:
            print(
                "缺少 TUSHARE_TOKEN：请通过 --token 参数、环境变量 TUSHARE_TOKEN 或工作区 .env 配置后再运行；"
                "若已有本地最新缓存可加 --no-fetch。",
                file=sys.stderr,
            )
            return 2
        try:
            ref = refresh_universe(
                universe,
                cache_dir=args.cache_dir,
                token=token,
                full_days=args.full_days,
                min_bars=args.min_bars,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"刷库网络/接口异常：{exc}", file=sys.stderr)
            return 3
        print(
            f"[刷库汇总] 成功 {ref['ok']}/{len(universe)}（无新增跳过 {ref['skipped']}），"
            f"新增/回补 {ref['added_bars']} 根，失败 {len(ref['failed'])}。"
        )
        for c, why in ref["failed"]:
            print(f"  ⚠ 刷库失败 {c}：{why}")
        if ref["ok"] == 0 and ref["skipped"] == 0:
            return 3
        if args.fetch_only:
            return 0 if not ref["failed"] else 1

    # 第 2 步：读库与数据门禁（fail-closed）
    today = dt.date.today()
    loaded: dict[str, list[dict]] = {}
    skipped: list[tuple[str, str]] = []
    for code in universe:
        ser = load_cache(args.cache_dir, code)
        if not ser:
            skipped.append((code, "本地缓存缺失（请先刷库）"))
            continue
        if len(ser) < args.min_bars:
            skipped.append((code, f"历史根数不足（{len(ser)} < {args.min_bars}）"))
            continue
        last_d = parse_ymd(ser[-1]["trade_date"])
        if last_d and not args.allow_stale and (today - last_d).days > args.max_stale_days:
            skipped.append((code, f"缓存过期（末日 {ser[-1]['trade_date']} 距今 > {args.max_stale_days} 天）"))
            continue
        loaded[code] = ser

    if not loaded:
        print(
            "数据门禁拦截（fail-closed）：没有任何满足条件的有效品种缓存，请先执行刷库。",
            file=sys.stderr,
        )
        for c, why in skipped:
            print(f"  - {c}：{why}", file=sys.stderr)
        return 2

    # 可选仓单日报（单次请求，失败降级）
    latest_td = max(ser[-1]["trade_date"] for ser in loaded.values())
    wsr_map: dict[str, dict] = {}
    wsr_date: str | None = None
    if not args.no_wsr and not args.no_fetch and token:
        wsr_map, wsr_date = fetch_warehouse_receipts(latest_td, token)

    # 第 3 步：逐品种算三周期多空信号 + 组合层等权波动率仓位
    seasonal_carry_filter = args.seasonal_carry_filter == "true"
    items: list[dict] = []
    for code in universe:
        if code not in loaded:
            continue
        sym = code.split(".")[0]
        it = evaluate_instrument(
            code,
            loaded[code],
            vol_target=args.vol_target,
            vol_cap=args.vol_cap,
            carry_span=args.carry_span,
            carry_scale=args.carry_scale,
            wsr_info=wsr_map.get(sym),
            profile=args.profile,
            seasonal_carry_filter=seasonal_carry_filter,
        )
        items.append(it)

    portfolio_vol_auto_disabled = bool(
        universe_key == "codes" and len(loaded) < 5 and not portfolio_target_explicit
        and args.portfolio_vol_target > 0
    )
    portfolio_vol_target = 0.0 if portfolio_vol_auto_disabled else args.portfolio_vol_target
    prev_state = load_state(state_file)
    prev_as_of = prev_state.get("as_of") if prev_state else None
    universe_signature = f"{universe_key}:" + ",".join(sorted(universe))
    config_changed = state_config_changed(
        prev_state, universe_signature, args.profile,
        seasonal_carry_filter=seasonal_carry_filter,
        portfolio_vol_target=portfolio_vol_target,
        top_n=args.top_n,
        top_n_hold_ratio=args.top_n_hold_ratio,
    )
    effective_prev = None if config_changed else prev_state
    port_vol_mult, portfolio_base_vol, portfolio_vol_samples = calc_portfolio_vol_multiplier(
        loaded,
        items,
        portfolio_vol_target=portfolio_vol_target,
        portfolio_vol_win=args.portfolio_vol_win,
        portfolio_vol_cap=args.portfolio_vol_cap,
        vol_target=args.vol_target,
        vol_cap=args.vol_cap,
        carry_span=args.carry_span,
        carry_scale=args.carry_scale,
        profile=args.profile,
        seasonal_carry_filter=seasonal_carry_filter,
        min_bars=args.min_bars,
        top_n=args.top_n,
        top_n_hold_ratio=args.top_n_hold_ratio,
        prev_state=effective_prev,
    )

    # 第 4 步：施加换手缓冲带 + 对比历史状态 + 写报告
    buffer_counts = apply_rebalance_buffer(
        items, effective_prev,
        buffer_pct=args.rebalance_buffer, vol_target=args.vol_target,
        port_vol_mult=port_vol_mult,
        top_n=args.top_n, top_n_hold_ratio=args.top_n_hold_ratio,
    )
    changes = diff_states(prev_state, items)
    if config_changed:
        changes.insert(0, "品种范围/profile 已变化，缓冲带已重置；请将本轮目标权重与旧仓逐项对账。")
        prev_codes = {x.get("code") for x in (prev_state.get("items") or [])}
        removed_codes = sorted(c for c in prev_codes if c and c not in set(universe))
        if removed_codes:
            changes.insert(1, "- 旧池退出品种（需人工平仓核查）：" + ", ".join(removed_codes))
        changes.insert(0, "【配置变更提醒】")

    params = {
        "profile": args.profile,
        "rebalance_buffer": args.rebalance_buffer,
        "buffer_counts": buffer_counts,
        "vol_target": args.vol_target,
        "vol_cap": args.vol_cap,
        "carry_span": args.carry_span,
        "carry_scale": args.carry_scale,
        "universe": universe_key,
        "universe_signature": universe_signature,
        "universe_display": universe_display,
        "min_bars": args.min_bars,
        "top_n": args.top_n,
        "top_n_hold_ratio": args.top_n_hold_ratio,
        "dry_run": args.dry_run,
        "seasonal_carry_filter": seasonal_carry_filter,
        "portfolio_vol_target": portfolio_vol_target,
        "portfolio_vol_win": args.portfolio_vol_win,
        "portfolio_vol_cap": args.portfolio_vol_cap,
        "portfolio_vol_multiplier": port_vol_mult,
        "portfolio_base_vol": portfolio_base_vol,
        "portfolio_vol_samples": portfolio_vol_samples,
        "portfolio_vol_auto_disabled": portfolio_vol_auto_disabled,
    }
    summary, report_md = build_markdown_report(
        items, skipped, changes, prev_as_of, wsr_date, params
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = out_dir / f"report_{ts}.md"
    report_path.write_text(report_md, encoding="utf-8")

    state_payload = {
        "as_of": latest_td,
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "wsr_date": wsr_date,
        "params": params,
        "report_path": str(report_path),
        "items": items,
        "skipped": [{"code": code, "reason": why} for code, why in skipped],
        "changes": changes,
        "sector_summary": build_sector_summary(items),
    }
    if not args.dry_run:
        save_state(state_file, state_payload)

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(
            json.dumps(state_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    print(summary)
    print(f"\n完整报告已落盘：{report_path}")
    if args.dry_run:
        print(f"只读快照模式（--dry-run），未回写状态文件 {state_file}。")
    else:
        print(f"状态已更新：{state_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
