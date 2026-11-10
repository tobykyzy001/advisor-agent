"""ETF 池代码规范化测试：目录沿用聚宽后缀，共享行情库使用 tushare 后缀。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "src" / "workspace-init" / "etf_rotation_strategy.py"
spec = importlib.util.spec_from_file_location("etf_rotation_strategy", SCRIPT)
mod = importlib.util.module_from_spec(spec)
sys.modules["etf_rotation_strategy"] = mod
spec.loader.exec_module(mod)


def test_load_pool_normalizes_joinquant_suffixes(tmp_path):
    pool = tmp_path / "pool.yaml"
    pool.write_text(
        "- ts_code: 159915.XSHE\n  name: 创业板ETF\n"
        "- ts_code: 511090.XSHG\n  name: 30年国债ETF\n",
        encoding="utf-8",
    )
    assert [item.ts_code for item in mod.load_pool(pool)] == ["159915.SZ", "511090.SH"]
    assert mod.store_csv_path(tmp_path, "159915.SZ").name == "159915.SZ.csv"
