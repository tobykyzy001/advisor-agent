# -*- coding: utf-8 -*-
"""
A股哑铃框架（进攻动量 ↔ 价值/防守腿）动态择时标准化回测脚本（聚宽版）

配套研究报告：《docs/dumbbell_value_timing.md》
设计目标：
  1) 延续仓库「回撤管理靠哑铃结构，不靠砍仓变现金」的实证结论；
  2) 验证两大核心问题：
     A. 防守腿升级：单一红利(510880) vs 红利低波(512890) vs 铁三角(红利低波+国债+黄金)
        vs A股季频自由现金流个股价值策略(fcf_value)；
     B. 动态择时切换（进攻权重在 [W_MIN, W_MAX] 之间移动，永不空仓躺现金，
        撤出的进攻仓位全部交给价值/防守腿）：
        - static          : 静态哑铃基线（如 70/30 或 50/50）
        - uncertainty     : 不确定性/避险状态（波动率分位 + 股债金避险相对强弱）
        - valuation_trend : 估值回归 + 趋势确认（防 2023–2024 低估值接飞刀）
        - rel_momentum    : 月频风格相对动量（进攻/防守相对 60/120 日均线）
        - combo           : 双因子合成（50% 不确定性 + 50% 估值趋势确认）

使用方法（聚宽标准化口径）：
  聚宽「我的策略」→ 新建策略 → 粘贴本代码 →
  回测区间：2016-01-04 ~ 2026-06-30（或 2019-02-01 ~ 2026-06-30 测红利低波纯区间）
  基准：000300.XSHG | 初始资金：1,000,000（fcf_value 建议 1,000,000+）| 频率：天

⚠️ 诚实声明：
  - 全部信号严格使用 T-1 收盘及之前数据（avoid_future_data=True），T 日 14:50 执行；
  - fcf_value 季频财务数据通过 get_fundamentals(..., date=T-1) 获取聚宽 PIT 财报口径；
  - 仅供研究参考，不构成投资建议。
"""

import math
import datetime as dt

import numpy as np
import pandas as pd
from jqdata import *

# ==================== 参数配置区 ★ 单变量消融只改这里 ====================

# 1. 进攻腿模式：
#   'etf_a_mom'      : 纯A股6只核心风格ETF动量轮动（2014前上市，零前瞻偏差，对齐本地预研）
#   'etf_v7'         : 仓库 v7 51池ETF动量轮动（K=4，强进攻腿测试；注：51池含事后上市品种）
#   'growth_500_cyb' : 50% 创业板ETF + 50% 中证500ETF（高波动成长代理）
OFFENSE_MODE_DEF = 'etf_v7'

# 2. 防守腿模式：
#   'dividend'        : 红利ETF (510880.XSHG) —— 对齐 v2.11 基线
#   'dividend_lowvol' : 红利低波ETF (512890.XSHG，2019-02前自动衔接 510880)
#   'trinity'         : 铁三角（40% 红利低波 + 40% 国债511010 + 20% 黄金518880）
#   'fcf_value'       : A股季频自由现金流 + 质量过滤 20只个股价值组合
#   'pb_roe'          : A股季频质量价值（行业内 PB-ROE 错配 + 剔除6-1动量垫底10%防落刀）
DEFENSIVE_MODE_DEF = 'trinity'

# 3. 哑铃择时切换模式：
#   'static'          : 固定权重（由 OFFENSE_BASE_W_DEF 决定，★ 实测冠军基线：J3a 70/30）
#   'uncertainty'     : 不确定性/避险状态（波动率分位 + 避险资产相对沪深300强弱）
#   'valuation_trend' : 估值回归 + MA60趋势确认（高估破线重防守，低估站稳重进攻）
#   'rel_momentum'    : 月频风格相对动量（进攻代理 vs 防守代理 60/120日均线）
#   'combo'           : 双因子合成（50% uncertainty + 50% valuation_trend）
TIMING_MODE_DEF = 'static'

# 4. 权重边界与调仓频率：
OFFENSE_BASE_W_DEF = 0.70     # static 模式下的进攻权重（如 0.70 或 0.50）
OFFENSE_MIN_W_DEF = 0.25      # 动态模式进攻权重下限（最低 25% 进攻 / 75% 防守）
OFFENSE_MAX_W_DEF = 0.85      # 动态模式进攻权重上限（最高 85% 进攻 / 15% 防守）
TIMING_FREQ_DEF = 'monthly'   # 权重切换频率：'monthly'（推荐，防震荡打脸）或 'weekly'
DRIFT_TOL_DEF = 0.03          # 目标市值偏离 < 总资产 3% 不折腾，压低换手

# 5. FCF 价值选股腿参数（仅 DEFENSIVE_MODE_DEF == 'fcf_value' 生效）
FCF_TOP_N_DEF = 20            # 持仓只数
FCF_MAX_PER_IND_DEF = 4       # 单申万一级行业最多持仓数（4/20 = 20% 行业上限）
FCF_MIN_ROE_DEF = 8.0         # 最低 ROE_TTM (%)
FCF_MAX_DEBT_RATIO_DEF = 70.0 # 最高资产负债率 (%)
FCF_MIN_AVG_AMT_DEF = 3e7     # 近 20 日均成交额下限（3000 万）
FCF_MIN_LIST_DAYS_DEF = 730   # 上市满 2 年（避免次新财报粉饰）

# 6. 公共资产代码
DIV_CODE = '510880.XSHG'
DIV_LV_CODE = '512890.XSHG'
BOND_CODE = '511010.XSHG'     # 5年国债ETF（2013上市，覆盖2016全区间）
GOLD_CODE = '518880.XSHG'     # 黄金ETF（2013上市）
CASH_CODE = '511880.XSHG'     # 货币ETF
BENCH_IDX = '000300.XSHG'

# 纯 A 股 6 只核心风格 ETF 池（2014 前均已上市，无前瞻偏差）
ETF_A_POOL = [
    '510300.XSHG',  # 沪深300
    '510500.XSHG',  # 中证500
    '159915.XSHE',  # 创业板
    '510050.XSHG',  # 上证50
    '159928.XSHE',  # 中证消费
    '512010.XSHG',  # 医药ETF
]

# 仓库 v7 51 池（供强进攻腿对照测试）
ETF_V7_POOL = [
    '159941.XSHE', '159509.XSHE', '513500.XSHG', '513520.XSHG', '513030.XSHG',
    '513080.XSHG', '159100.XSHE', '159329.XSHE', '518880.XSHG', '159980.XSHE',
    '161226.XSHE', '159985.XSHE', '159981.XSHE', '501018.XSHG', '511090.XSHG',
    '513130.XSHG', '520500.XSHG', '513970.XSHG', '513690.XSHG', '159915.XSHE',
    '563300.XSHG', '563360.XSHG', '510410.XSHG', '515210.XSHG', '562800.XSHG',
    '159928.XSHE', '512690.XSHG', '159992.XSHE', '588220.XSHG', '159819.XSHE',
    '159851.XSHE', '159326.XSHE', '515030.XSHG', '516160.XSHG', '512710.XSHG',
    '515220.XSHG', '512880.XSHG', '159378.XSHE', '159206.XSHE', '516510.XSHG',
    '515050.XSHG', '512170.XSHG', '159870.XSHG', '159611.XSHG', '159995.XSHE',
    '515790.XSHG', '159755.XSHE', '515000.XSHG', '562500.XSHG',
]

# 金融/地产申万一级行业代码（FCF 口径剔除）
FIN_REALTY_IND = set(['801780', '801790', '801180'])  # 银行、非银金融、房地产

# =====================================================================


def initialize(context):
    set_benchmark(BENCH_IDX)
    set_option('use_real_price', True)
    set_option('avoid_future_data', True)

    # 统一现代费率口径（对齐仓库 stock_momentum_v2 & etf_v7）
    set_order_cost(OrderCost(open_tax=0, close_tax=0.001,
                             open_commission=0.0003, close_commission=0.0003,
                             close_today_commission=0, min_commission=5), type='stock')
    set_slippage(PriceRelatedSlippage(0.002), type='stock')
    set_order_cost(OrderCost(open_tax=0, close_tax=0,
                             open_commission=0.0001, close_commission=0.0001,
                             close_today_commission=0, min_commission=0), type='fund')
    set_slippage(PriceRelatedSlippage(0.0005), type='fund')
    log.set_level('order', 'error')
    log.set_level('system', 'error')

    g.offense_mode = OFFENSE_MODE_DEF
    g.defensive_mode = DEFENSIVE_MODE_DEF
    g.timing_mode = TIMING_MODE_DEF
    g.offense_w = OFFENSE_BASE_W_DEF
    g.offense_held = []          # 动量 ETF 进攻腿当前持仓记忆（用于排名缓冲）
    g.fcf_stocks = []            # FCF 价值防守腿当前选股名单
    g.last_timing_tag = None     # 月频/周频择时刷新水印
    g.last_fcf_quarter = None    # FCF 季频选股刷新水印
    g.pe_hist = []               # 在线累积沪深300估值分位历史（零未来函数）

    # 每日 14:50 检查：进攻腿按需轮动，择时权重按月/周刷新，FCF 腿按财报季刷新
    run_daily(on_trade_day, time='14:50')


# ==================== 工具函数：标的可用性与动量打分 ====================

def is_listed_and_ready(code, today, min_days=30):
    try:
        info = get_security_info(code)
        if info is None:
            return False
        if (today - info.start_date).days < min_days:
            return False
        if info.end_date and (info.end_date - today).days <= 10:
            return False
        return True
    except Exception:
        return False


def get_div_code(today):
    """红利低波 512890 上市并满 30 日后用 512890，之前自动衔接 510880"""
    if g.defensive_mode == 'dividend':
        return DIV_CODE
    if is_listed_and_ready(DIV_LV_CODE, today, min_days=30):
        return DIV_LV_CODE
    return DIV_CODE


def score_etf_v7(pool, today, lookback=24):
    """仓库 v7 同款动量打分：24 日线性加权对数斜率年化 × R²（严格用 T-1 收盘）"""
    valid = [c for c in pool if is_listed_and_ready(c, today, min_days=lookback + 10)]
    if not valid:
        return {}
    weights = np.linspace(1.0, 2.0, lookback)
    x = np.arange(lookback, dtype=float)
    scores = {}
    for c in valid:
        try:
            df = attribute_history(c, lookback + 1, '1d', ['close'], skip_paused=True, df=True)
            if df is None or len(df) < lookback:
                continue
            closes = df['close'].values[-lookback:]
            if np.any(np.isnan(closes)) or np.any(closes <= 0):
                continue
            # 近 3 日单日跌幅过滤（>3.5% 剔除）
            r3 = closes[-4:]
            if np.min(r3[1:] / r3[:-1]) < 0.965:
                continue
            y = np.log(closes)
            slope, intercept = np.polyfit(x, y, 1, w=weights)
            y_pred = slope * x + intercept
            ss_res = np.sum(weights * (y - y_pred) ** 2)
            ss_tot = np.sum(weights * (y - np.average(y, weights=weights)) ** 2)
            r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
            ann = math.exp(slope * 250.0) - 1.0
            sc = ann * r2
            if r2 >= 0.4 and 0.0 < sc < 5.0:
                scores[c] = sc
        except Exception:
            continue
    return scores


# ==================== 模块一：进攻腿目标权重生成 ====================

def build_offense_weights(today):
    """返回归一化后的进攻腿内部目标权重 dict[code -> weight]"""
    if g.offense_mode == 'growth_500_cyb':
        return {'159915.XSHE': 0.50, '510500.XSHG': 0.50}

    if g.offense_mode == 'etf_a_mom':
        pool, k = ETF_A_POOL, 2
    else:
        pool, k = ETF_V7_POOL, 4

    keep_rank = int(math.ceil(k * 1.5))
    scores = score_etf_v7(pool, today, lookback=24)
    ranked = [c for c, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)]

    # 排名缓冲：老仓仍在前 keep_rank 名内则保留
    new_held = [c for c in g.offense_held if c in ranked[:keep_rank]]
    for c in ranked:
        if len(new_held) >= k:
            break
        if c not in new_held:
            new_held.append(c)
    g.offense_held = new_held

    w = {}
    for c in new_held:
        w[c] = 1.0 / k
    if len(new_held) < k:
        w[CASH_CODE] = (k - len(new_held)) / k
    return w


# ==================== 模块二：防守腿目标权重生成 ====================

def select_fcf_value_stocks(context):
    """
    A股季频自由现金流 + 质量过滤选股（聚宽 PIT 财报口径，无未来函数）
    标准：
      1) 清洗：剔除北交所/ST/停牌/上市<2年/近20日均成交额<3000万/金融地产；
      2) 质量：TTM 经营现金流 > 0、TTM 自由现金流 FCF > 0、ROE_TTM >= 8%、资产负债率 <= 70%；
      3) 估值：按 FCF Yield = FCF_TTM / 总市值 降序；
      4) 分散：单申万一级行业最多 FCF_MAX_PER_IND_DEF 只（默认 4/20 = 20%）。
    """
    today = context.current_dt.date()
    prev_day = context.previous_date
    cd = get_current_data()

    all_sec = get_all_securities(['stock'], date=today)
    cand = []
    for code, row in all_sec.iterrows():
        if code.startswith(('4', '8', '9')):
            continue
        if (today - row['start_date']).days < FCF_MIN_LIST_DAYS_DEF:
            continue
        if row['end_date'] and (row['end_date'] - today).days <= 30:
            continue
        d = cd[code]
        if d.is_st or d.paused:
            continue
        cand.append(code)

    if not cand:
        return g.fcf_stocks

    # 行业过滤（剔除银行/非银/地产，且保留一级行业用于分散上限）
    ind_map = get_industry(cand, date=today)
    code_to_ind = {}
    non_fin = []
    for c in cand:
        sw1 = ind_map.get(c, {}).get('sw_l1', {})
        ic = sw1.get('industry_code', '')
        if ic in FIN_REALTY_IND or not ic:
            continue
        code_to_ind[c] = ic
        non_fin.append(c)

    # 批量取近 20 日均成交额过滤流动性
    money_df = get_price(non_fin, end_date=prev_day, count=20, fields=['money'], panel=False)
    avg_amt = money_df.groupby('code')['money'].mean()
    liquid = [c for c in non_fin if avg_amt.get(c, 0.0) >= FCF_MIN_AVG_AMT_DEF]
    if not liquid:
        return g.fcf_stocks

    # 取聚宽 PIT 财务指标（估值 + 盈利质量 + 偿债 + 现金流）
    q = query(
        valuation.code,
        valuation.market_cap,  # 亿元
        indicator.roe,         # 单季/年化口径，配合下述现金流做过滤
        balance.total_liability,
        balance.total_assets,
        cash_flow.net_operate_cash_flow,
        cash_flow.fix_intan_other_asset_acqui_cash,
    ).filter(
        valuation.code.in_(liquid),
        valuation.market_cap > 30,  # 剔除 30 亿以下极小壳股
        valuation.pe_ratio > 0,
        valuation.pe_ratio < 40,
    )
    df = get_fundamentals(q, date=prev_day)
    if df is None or df.empty:
        return g.fcf_stocks

    # 用过去 4 个报告期拼接 TTM 自由现金流与 ROE（更稳健，消除季节性）
    # 为控制聚宽运行耗时，先对当期经营现金流>0的候选再做 4 季校验
    df = df.dropna(subset=['market_cap', 'total_assets', 'net_operate_cash_flow'])
    df['debt_ratio'] = df['total_liability'].fillna(0.0) / df['total_assets'].replace(0, np.nan) * 100.0
    df['capex'] = df['fix_intan_other_asset_acqui_cash'].fillna(0.0)
    df['fcf_raw'] = df['net_operate_cash_flow'] - df['capex']
    df = df[
        (df['net_operate_cash_flow'] > 0)
        & (df['fcf_raw'] > 0)
        & (df['debt_ratio'] <= FCF_MAX_DEBT_RATIO_DEF)
    ].copy()

    if df.empty:
        return g.fcf_stocks

    # 补取近 4 季滚动指标（ROE 均值与 4 季累计 FCF）
    sub_codes = df['code'].tolist()
    q_ttm = query(
        valuation.code,
        valuation.market_cap,
        indicator.roe,
        cash_flow.net_operate_cash_flow,
        cash_flow.fix_intan_other_asset_acqui_cash,
    ).filter(valuation.code.in_(sub_codes))

    # 利用 get_fundamentals_continuously 取近 4 个季度快照计算 TTM（简化且无未来函数）
    # 为防止单季口径差异，直接取最近 4 期 statDate 汇总
    hist_list = []
    for lag in range(4):
        d_lag = prev_day - dt.timedelta(days=92 * lag)
        tmp = get_fundamentals(q_ttm, date=d_lag)
        if tmp is not None and not tmp.empty:
            hist_list.append(tmp)

    if len(hist_list) >= 4:
        h = pd.concat(hist_list, ignore_index=True)
        h['capex'] = h['fix_intan_other_asset_acqui_cash'].fillna(0.0)
        h['fcf_q'] = h['net_operate_cash_flow'].fillna(0.0) - h['capex']
        grp = h.groupby('code')
        agg = pd.DataFrame({
            'ocf_min': grp['net_operate_cash_flow'].min(),
            'fcf_sum': grp['fcf_q'].sum(),
            'roe_sum': grp['roe'].sum(),
        }).reset_index()
        df = df[['code', 'market_cap']].merge(agg, on='code', how='inner')
        df = df[(df['ocf_min'] > 0) & (df['fcf_sum'] > 0) & (df['roe_sum'] >= FCF_MIN_ROE_DEF)].copy()
        df['fcf_yield'] = (df['fcf_sum'] / 1e8) / df['market_cap']
    else:
        df['fcf_yield'] = (df['fcf_raw'] / 1e8) / df['market_cap']

    df = df.sort_values('fcf_yield', ascending=False)

    picked = []
    ind_cnt = {}
    for code in df['code'].tolist():
        ic = code_to_ind.get(code, 'OTHER')
        if ind_cnt.get(ic, 0) >= FCF_MAX_PER_IND_DEF:
            continue
        picked.append(code)
        ind_cnt[ic] = ind_cnt.get(ic, 0) + 1
        if len(picked) >= FCF_TOP_N_DEF:
            break

    return picked if picked else g.fcf_stocks


def select_pb_roe_stocks(context):
    """
    A股季频质量价值（PB-ROE 错配 + 防落刀）选股（聚宽 PIT 财报口径，无未来函数）
    标准：
      1) 清洗：剔除北交所/ST/停牌/上市<2年/近20日均成交额<3000万/市值<50亿；
      2) 质量与估值：PB > 0、PE > 0 且 < 35、ROE_TTM >= 10%、经营现金流 > 0；
      3) 防落刀过滤：剔除近 6-1 月动量(t-21/t-126) 处于候选池垫底 10% 的价值陷阱；
      4) 截面打分：50% ROE 行业内分位 + 50% (-PB) 行业内分位（即同行业内高ROE+低PB）；
      5) 分散：取前 20 只等权，单申万一级行业最多 4 只（20%）。
    """
    today = context.current_dt.date()
    prev_day = context.previous_date
    cd = get_current_data()

    all_sec = get_all_securities(['stock'], date=today)
    cand = []
    for code, row in all_sec.iterrows():
        if code.startswith(('4', '8', '9')):
            continue
        if (today - row['start_date']).days < FCF_MIN_LIST_DAYS_DEF:
            continue
        if row['end_date'] and (row['end_date'] - today).days <= 30:
            continue
        d = cd[code]
        if d.is_st or d.paused:
            continue
        cand.append(code)

    if not cand:
        return g.fcf_stocks

    ind_map = get_industry(cand, date=today)
    code_to_ind = {}
    valid = []
    for c in cand:
        ic = ind_map.get(c, {}).get('sw_l1', {}).get('industry_code', '')
        if not ic:
            continue
        code_to_ind[c] = ic
        valid.append(c)

    money_df = get_price(valid, end_date=prev_day, count=20, fields=['money'], panel=False)
    avg_amt = money_df.groupby('code')['money'].mean()
    liquid = [c for c in valid if avg_amt.get(c, 0.0) >= FCF_MIN_AVG_AMT_DEF]
    if not liquid:
        return g.fcf_stocks

    q = query(
        valuation.code,
        valuation.pb_ratio,
        valuation.pe_ratio,
        valuation.market_cap,
        indicator.roe,
        cash_flow.net_operate_cash_flow,
    ).filter(
        valuation.code.in_(liquid),
        valuation.market_cap > 50,
        valuation.pb_ratio > 0,
        valuation.pe_ratio > 0,
        valuation.pe_ratio < 35,
    )
    df = get_fundamentals(q, date=prev_day)
    if df is None or df.empty:
        return g.fcf_stocks

    df = df.dropna(subset=['pb_ratio', 'roe', 'net_operate_cash_flow'])
    df = df[(df['net_operate_cash_flow'] > 0) & (df['roe'] >= 2.5)].copy()  # 单季ROE>=2.5%粗筛
    if df.empty:
        return g.fcf_stocks

    # 补取近 4 季 ROE 求和得 ROE_TTM
    sub_codes = df['code'].tolist()
    q_roe = query(valuation.code, indicator.roe).filter(valuation.code.in_(sub_codes))
    hist_list = []
    for lag in range(4):
        tmp = get_fundamentals(q_roe, date=prev_day - dt.timedelta(days=92 * lag))
        if tmp is not None and not tmp.empty:
            hist_list.append(tmp)
    if len(hist_list) >= 4:
        roe_ttm = pd.concat(hist_list, ignore_index=True).groupby('code')['roe'].sum()
        df['roe_ttm'] = df['code'].map(roe_ttm)
        df = df[df['roe_ttm'] >= 10.0].copy()
    else:
        df['roe_ttm'] = df['roe'] * 4.0

    if df.empty:
        return g.fcf_stocks

    # 防落刀：剔除 6-1 动量垫底 10%
    p_df = get_price(df['code'].tolist(), end_date=prev_day, count=127, fields=['close'], panel=False)
    mom_map = {}
    for code, grp in p_df.groupby('code'):
        arr = grp['close'].values
        if len(arr) >= 127 and arr[0] > 0:
            mom_map[code] = arr[-21] / arr[0] - 1.0
    df['mom6_1'] = df['code'].map(mom_map)
    df = df.dropna(subset=['mom6_1']).copy()
    if len(df) > 20:
        cut = df['mom6_1'].quantile(0.10)
        df = df[df['mom6_1'] >= cut].copy()

    # 行业内 PB-ROE 错配打分：高 ROE 分位 + 低 PB 分位
    df['ind'] = df['code'].map(code_to_ind)
    df['roe_rank'] = df.groupby('ind')['roe_ttm'].rank(pct=True)
    df['pb_rank'] = df.groupby('ind')['pb_ratio'].rank(pct=True, ascending=False)
    df['score'] = 0.5 * df['roe_rank'] + 0.5 * df['pb_rank']
    df = df.sort_values('score', ascending=False)

    picked, ind_cnt = [], {}
    for code in df['code'].tolist():
        ic = code_to_ind.get(code, 'OTHER')
        if ind_cnt.get(ic, 0) >= FCF_MAX_PER_IND_DEF:
            continue
        picked.append(code)
        ind_cnt[ic] = ind_cnt.get(ic, 0) + 1
        if len(picked) >= FCF_TOP_N_DEF:
            break
    return picked if picked else g.fcf_stocks


def build_defensive_weights(context):
    """返回归一化后的防守腿内部目标权重 dict[code -> weight]"""
    today = context.current_dt.date()
    div_c = get_div_code(today)

    if g.defensive_mode in ('dividend', 'dividend_lowvol'):
        return {div_c: 1.0}

    if g.defensive_mode == 'trinity':
        return {div_c: 0.40, BOND_CODE: 0.40, GOLD_CODE: 0.20}

    if g.defensive_mode in ('fcf_value', 'pb_roe'):
        # 财报季后刷新：每年 1/5/9/11 月首个交易日刷新，其余时间保持名单不动（极低换手）
        q_tag = '%d-M%02d' % (today.year, today.month)
        need_refresh = (not g.fcf_stocks) or (today.month in (1, 5, 9, 11) and g.last_fcf_quarter != q_tag)
        if need_refresh:
            if g.defensive_mode == 'pb_roe':
                g.fcf_stocks = select_pb_roe_stocks(context)
            else:
                g.fcf_stocks = select_fcf_value_stocks(context)
            g.last_fcf_quarter = q_tag
            log.info('%s [%s防守腿刷新] 入选 %d 只：%s' % (
                today, g.defensive_mode, len(g.fcf_stocks), ' '.join(c[:6] for c in g.fcf_stocks[:8])))
        if not g.fcf_stocks:
            return {div_c: 1.0}
        w_each = 1.0 / len(g.fcf_stocks)
        return {c: w_each for c in g.fcf_stocks}

    return {div_c: 1.0}


# ==================== 模块三：动态择时权重引擎（全部 T-1 无未来函数） ====================

def calc_uncertainty_weight():
    """
    不确定性/避险状态信号：
      1) 沪深300 60日实现波动率处于近3年滚动分位；
      2) 避险资产（国债511010 + 黄金518880 等权）近 60 日相对沪深300 收益差。
    波动收敛且风险资产占优 → 切向 OFFENSE_MAX_W_DEF；
    高波恐慌或避险资产显著占优 → 切向 OFFENSE_MIN_W_DEF。
    """
    h300 = attribute_history(BENCH_IDX, 820, '1d', ['close'], skip_paused=True, df=True)
    hb = attribute_history(BOND_CODE, 65, '1d', ['close'], skip_paused=True, df=True)
    hg = attribute_history(GOLD_CODE, 65, '1d', ['close'], skip_paused=True, df=True)
    if h300 is None or len(h300) < 260 or hb is None or len(hb) < 61 or hg is None or len(hg) < 61:
        return OFFENSE_BASE_W_DEF, '数据预热'

    rets = h300['close'].pct_change().dropna()
    roll_vol = rets.rolling(60).std() * math.sqrt(252)
    roll_vol = roll_vol.dropna()
    cur_vol = roll_vol.iloc[-1]
    win_vol = roll_vol.iloc[-min(len(roll_vol), 750):]
    vol_pct = float((win_vol <= cur_vol).mean())

    r_idx = h300['close'].iloc[-1] / h300['close'].iloc[-61] - 1.0
    r_safe = 0.5 * (hb['close'].iloc[-1] / hb['close'].iloc[-61] - 1.0) \
        + 0.5 * (hg['close'].iloc[-1] / hg['close'].iloc[-61] - 1.0)
    spread = r_idx - r_safe

    mid_w = 0.5 * (OFFENSE_MIN_W_DEF + OFFENSE_MAX_W_DEF)
    if vol_pct > 0.75 or spread < -0.05:
        w = OFFENSE_MIN_W_DEF
        desc = '避险防守(波分位%.0f%%,股-避险%.1f%%)' % (vol_pct * 100, spread * 100)
    elif vol_pct < 0.60 and spread > 0.0:
        w = OFFENSE_MAX_W_DEF
        desc = '风险偏好进攻(波分位%.0f%%,股-避险+%.1f%%)' % (vol_pct * 100, spread * 100)
    else:
        w = mid_w
        desc = '中性平衡(波分位%.0f%%,股-避险%.1f%%)' % (vol_pct * 100, spread * 100)
    return w, desc


def calc_valuation_trend_weight(context):
    """
    估值回归 + 趋势确认信号（修正纯估值分位“低估接飞刀”缺陷）：
      用沪深300成分股当日 PE_TTM 中位数构建在线滚动分位（只用 T-1 及之前数据）；
      - 高估(>65%) 且 沪深300 跌破 MA60（或极度泡沫 >80%）→ 切重防守 OFFENSE_MIN_W_DEF；
      - 低估(<35%) 且 沪深300 站稳 MA60（确认止跌、不接飞刀）→ 切重进攻 OFFENSE_MAX_W_DEF；
      - 其余区间 → 维持中性偏攻（OFFENSE_BASE_W_DEF）。
    """
    prev_day = context.previous_date
    stocks = get_index_stocks(BENCH_IDX, date=prev_day)
    q = query(valuation.pe_ratio).filter(
        valuation.code.in_(stocks),
        valuation.pe_ratio > 0,
        valuation.pe_ratio < 200,
    )
    df = get_fundamentals(q, date=prev_day)
    if df is not None and not df.empty:
        pe_med = float(df['pe_ratio'].median())
        g.pe_hist.append(pe_med)
        if len(g.pe_hist) > 60:  # 保留最近 ~5 年（按月频约 60 期；按周频约 250 期）
            max_len = 250 if TIMING_FREQ_DEF == 'weekly' else 60
            g.pe_hist = g.pe_hist[-max_len:]

    h300 = attribute_history(BENCH_IDX, 65, '1d', ['close'], skip_paused=True, df=True)
    if len(g.pe_hist) < 12 or h300 is None or len(h300) < 60:
        return OFFENSE_BASE_W_DEF, '估值窗口预热'

    arr = np.array(g.pe_hist)
    val_pct = float((arr <= arr[-1]).mean())
    c_now = float(h300['close'].iloc[-1])
    ma60 = float(h300['close'].iloc[-60:].mean())
    above_ma60 = c_now >= ma60

    if val_pct > 0.80 or (val_pct > 0.65 and not above_ma60):
        w = OFFENSE_MIN_W_DEF
        desc = '估值回归防守(PE分位%.0f%%,%sMA60)' % (val_pct * 100, '≥' if above_ma60 else '<')
    elif val_pct < 0.35 and above_ma60:
        w = OFFENSE_MAX_W_DEF
        desc = '低估企稳进攻(PE分位%.0f%%,≥MA60)' % (val_pct * 100)
    else:
        w = OFFENSE_BASE_W_DEF if above_ma60 else 0.5 * (OFFENSE_MIN_W_DEF + OFFENSE_BASE_W_DEF)
        desc = '估值中性(PE分位%.0f%%,%sMA60)' % (val_pct * 100, '≥' if above_ma60 else '<')
    return w, desc


def calc_rel_momentum_weight(today):
    """风格相对动量：进攻代表(50%创业板+50%中证500) / 防守代表(红利低波) 比值相对 60/120 日均线"""
    div_c = get_div_code(today)
    h_cyb = attribute_history('159915.XSHE', 130, '1d', ['close'], skip_paused=True, df=True)
    h_500 = attribute_history('510500.XSHG', 130, '1d', ['close'], skip_paused=True, df=True)
    h_def = attribute_history(div_c, 130, '1d', ['close'], skip_paused=True, df=True)
    if h_cyb is None or h_500 is None or h_def is None or min(len(h_cyb), len(h_500), len(h_def)) < 125:
        return OFFENSE_BASE_W_DEF, '数据预热'

    off_proxy = 0.5 * (h_cyb['close'].values / h_cyb['close'].values[0]) \
        + 0.5 * (h_500['close'].values / h_500['close'].values[0])
    def_proxy = h_def['close'].values / h_def['close'].values[0]
    ratio = off_proxy / np.maximum(def_proxy, 1e-6)

    a60 = 1 if ratio[-1] > np.mean(ratio[-60:]) else 0
    a120 = 1 if ratio[-1] > np.mean(ratio[-120:]) else 0
    mid_w = 0.5 * (OFFENSE_MIN_W_DEF + OFFENSE_MAX_W_DEF)
    if a60 + a120 == 2:
        return OFFENSE_MAX_W_DEF, '风格进攻占优(60/120双强)'
    if a60 + a120 == 0:
        return OFFENSE_MIN_W_DEF, '风格防守占优(60/120双弱)'
    return mid_w, '风格过渡平衡(60/120分歧)'


def update_timing_weight(context):
    today = context.current_dt.date()
    if g.timing_mode == 'static':
        g.offense_w = OFFENSE_BASE_W_DEF
        return False, '静态%.0f/%.0f' % (g.offense_w * 100, (1 - g.offense_w) * 100)

    if TIMING_FREQ_DEF == 'weekly':
        tag = '%d-W%02d' % (today.isocalendar()[0], today.isocalendar()[1])
    else:
        tag = '%d-M%02d' % (today.year, today.month)

    if g.last_timing_tag == tag:
        return False, ''
    g.last_timing_tag = tag

    if g.timing_mode == 'uncertainty':
        w, desc = calc_uncertainty_weight()
    elif g.timing_mode == 'valuation_trend':
        w, desc = calc_valuation_trend_weight(context)
    elif g.timing_mode == 'rel_momentum':
        w, desc = calc_rel_momentum_weight(today)
    elif g.timing_mode == 'combo':
        w1, d1 = calc_uncertainty_weight()
        w2, d2 = calc_valuation_trend_weight(context)
        w = 0.5 * w1 + 0.5 * w2
        desc = '合成[%s | %s]' % (d1, d2)
    else:
        w, desc = OFFENSE_BASE_W_DEF, '默认'

    g.offense_w = float(np.clip(w, OFFENSE_MIN_W_DEF, OFFENSE_MAX_W_DEF))
    return True, desc


# ==================== 主交易循环：合并双腿目标权重并先卖后买执行 ====================

def on_trade_day(context):
    today = context.current_dt.date()
    cd = get_current_data()

    # 1. 按周期刷新哑铃择时权重
    timing_updated, timing_desc = update_timing_weight(context)

    # 2. 分别计算进攻腿与防守腿内部权重，并按哑铃比例合成总目标权重
    off_internal = build_offense_weights(today)
    def_internal = build_defensive_weights(context)

    total_target_w = {}
    for c, w in off_internal.items():
        total_target_w[c] = total_target_w.get(c, 0.0) + w * g.offense_w
    def_w = 1.0 - g.offense_w
    for c, w in def_internal.items():
        total_target_w[c] = total_target_w.get(c, 0.0) + w * def_w

    total_val = context.portfolio.total_value
    positions = context.portfolio.positions

    # 3. 先卖出：不在目标中的持仓，或超配超过漂移容忍度的减仓
    for code, pos in list(positions.items()):
        if pos.total_amount <= 0:
            continue
        tgt_w = total_target_w.get(code, 0.0)
        tgt_val = total_val * tgt_w
        cur_val = pos.total_amount * pos.price
        d = cd[code]
        if d.paused or d.last_price <= d.low_limit:
            continue
        if tgt_w == 0.0:
            order_target_value(code, 0)
        elif cur_val - tgt_val > total_val * DRIFT_TOL_DEF:
            order_target_value(code, tgt_val)

    # 4. 后买入：新开仓或低配超过漂移容忍度的补仓
    for code, tgt_w in sorted(total_target_w.items(), key=lambda kv: kv[1], reverse=True):
        if tgt_w <= 0:
            continue
        d = cd[code]
        if d.paused or d.is_st or d.last_price >= d.high_limit:
            continue
        tgt_val = total_val * tgt_w
        cur_val = positions[code].total_amount * positions[code].price if code in positions else 0.0
        # 若为全新目标标的，至少买够一手且金额达标；老仓看漂移阈值
        if cur_val == 0.0:
            if tgt_val >= max(5000.0, 100.0 * d.last_price):
                order_target_value(code, tgt_val)
        elif tgt_val - cur_val > total_val * DRIFT_TOL_DEF:
            order_target_value(code, tgt_val)

    if timing_updated:
        log.info('%s [哑铃切换] 进攻 %.0f%% / 防守 %.0f%% | %s | 进攻标的:%s' % (
            today, g.offense_w * 100, (1 - g.offense_w) * 100, timing_desc,
            ','.join(c[:6] for c in off_internal.keys())))

    record(进攻权重=round(g.offense_w * 100, 1), 防守权重=round((1.0 - g.offense_w) * 100, 1))
