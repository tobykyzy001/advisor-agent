import json
import unittest
from pathlib import Path

from src.quantify.theme_catalyst.cli import merge_theme_registry
from src.quantify.theme_catalyst.engine import (
    AuctionBar,
    CatalystEvent,
    EngineConfig,
    HistoricalMemoryInput,
    compute_memory_score,
    evaluate_auction_dispatch,
)


class TestThemeCatalystEngine(unittest.TestCase):
    def setUp(self) -> None:
        reg_path = Path("skills/theme-catalyst/themes_registry.json")
        self.theme_meta = json.loads(reg_path.read_text(encoding="utf-8"))["themes"][
            "huawei_ascend_harmony"
        ]

    def test_10cm_locked_routes_to_20cm_and_core(self) -> None:
        """场景1：常山北明一字封死（锚点确认但不可买），系统应自动路由至放量高开的20cm先锋与整机中军"""
        event = CatalystEvent(
            theme_id="huawei_ascend_harmony",
            catalyst_level="S",
            pub_time="2026-12-01T08:10:00",
            decision_time="2026-12-01T09:25:00",
            summary="DeepSeek开源昇腾生产级推理代码DeepInfer",
        )
        histories = {
            "000158.SZ": HistoricalMemoryInput("000158.SZ", limit_up_days_ago=[1, 2, 3, 45, 48], max_streak_250d=6),
            "300339.SZ": HistoricalMemoryInput("300339.SZ", limit_up_days_ago=[40, 42, 95], max_streak_250d=3),
            "688629.SH": HistoricalMemoryInput("688629.SH", limit_up_days_ago=[25, 60], max_streak_250d=2),
            "000034.SZ": HistoricalMemoryInput("000034.SZ", limit_up_days_ago=[50, 110], max_streak_250d=2),
        }
        auctions = {
            "000158.SZ": AuctionBar("000158.SZ", open_pct=10.0, auction_amt=8500, prev_day_amt=320000, bid_lock_ratio=3.2),
            "300339.SZ": AuctionBar("300339.SZ", open_pct=5.4, auction_amt=42500, prev_day_amt=500000),
            "688629.SH": AuctionBar("688629.SH", open_pct=6.1, auction_amt=16500, prev_day_amt=150000),
            "000034.SZ": AuctionBar("000034.SZ", open_pct=3.8, auction_amt=18000, prev_day_amt=250000),
        }

        res = evaluate_auction_dispatch(self.theme_meta, event, histories, auctions, macro_sentiment_quantile=0.65)
        self.assertEqual(res["action"], "TRIGGER_ENTRY")
        self.assertEqual(res["anchors"][0]["ts_code"], "000158.SZ")
        pick_codes = [p["ts_code"] for p in res["picks"]]
        self.assertNotIn("000158.SZ", pick_codes)
        self.assertIn("688629.SH", pick_codes)
        self.assertIn("300339.SZ", pick_codes)

    def test_lookahead_timestamp_blocked(self) -> None:
        """场景2：10:30 盘中发布的快讯若被错误送入当日 09:25 竞价回测，必须被防穿越护栏直接拦截"""
        event = CatalystEvent(
            theme_id="huawei_ascend_harmony",
            catalyst_level="S",
            pub_time="2026-12-01T10:30:00",
            decision_time="2026-12-01T09:25:00",
        )
        res = evaluate_auction_dispatch(self.theme_meta, event, {}, {})
        self.assertEqual(res["action"], "REJECTED_LOOKAHEAD")

    def test_overheated_leader_triggers_high_low_switch(self) -> None:
        """场景3：常山北明刚见顶回落仅8天且换手未消化套牢盘，次级催化出现时应将其过滤并高低切至拓维信息"""
        event = CatalystEvent(
            theme_id="huawei_ascend_harmony",
            catalyst_level="A",
            pub_time="2026-12-18T08:00:00",
            decision_time="2026-12-18T09:25:00",
        )
        histories = {
            "000158.SZ": HistoricalMemoryInput(
                "000158.SZ", limit_up_days_ago=[9, 10, 11, 12], max_streak_250d=6,
                days_since_spike_peak=8, drawdown_from_peak=0.28, cum_turnover_since_peak=1.10
            ),
            "002261.SZ": HistoricalMemoryInput(
                "002261.SZ", limit_up_days_ago=[55, 56], max_streak_250d=3,
                days_since_spike_peak=52, drawdown_from_peak=0.22, cum_turnover_since_peak=3.60
            ),
        }
        auctions = {
            "002261.SZ": AuctionBar("002261.SZ", open_pct=5.2, auction_amt=35000, prev_day_amt=320000),
            "000158.SZ": AuctionBar("000158.SZ", open_pct=3.5, auction_amt=28000, prev_day_amt=400000),
        }
        res = evaluate_auction_dispatch(self.theme_meta, event, histories, auctions, macro_sentiment_quantile=0.55)
        self.assertEqual(res["action"], "TRIGGER_ENTRY")
        pick_codes = [p["ts_code"] for p in res["picks"]]
        self.assertIn("002261.SZ", pick_codes)
        self.assertNotIn("000158.SZ", pick_codes)
        filtered_reasons = {f["ts_code"]: f["reason"] for f in res["filtered_out"]}
        self.assertTrue(filtered_reasons["000158.SZ"].startswith("OVERHEATED"))

    def test_blacklist_point_in_time_filtering(self) -> None:
        """场景4：命中黑名单且在 decision_date 前已失效的标的（如高新发展）必须被自动剔除"""
        meta_copy = json.loads(json.dumps(self.theme_meta))
        meta_copy["members"].append(
            {"ts_code": "000628.SZ", "name": "高新发展", "tier": "leader_10cm", "board_limit": 10.0, "purity": "low"}
        )
        event = CatalystEvent(
            theme_id="huawei_ascend_harmony",
            catalyst_level="S",
            pub_time="2026-12-01T08:00:00",
            decision_time="2026-12-01T09:25:00",
        )
        auctions = {
            "000628.SZ": AuctionBar("000628.SZ", open_pct=5.5, auction_amt=50000, prev_day_amt=300000),
        }
        res = evaluate_auction_dispatch(meta_copy, event, {}, auctions, macro_sentiment_quantile=0.60)
        self.assertEqual(res["action"], "NO_ANCHOR_CONSENSUS")

    def test_lookahead_zero_day_limit_up_raises(self) -> None:
        """场景5：若记忆分输入中混入 d=0（当日涨停数据），立即抛出异常阻断回测"""
        bad_hist = HistoricalMemoryInput("000158.SZ", limit_up_days_ago=[0, 3])
        with self.assertRaises(ValueError):
            compute_memory_score(bad_hist, EngineConfig())

    def test_overlay_registers_new_hot_theme(self) -> None:
        """场景6：热点题材不在基础注册表时，可由工作区动态 overlay 入池并直接参与路由"""
        base_registry = {
            "version": "2026.12",
            "themes": {
                "base_theme": {
                    "name": "基础题材",
                    "keywords": ["基础"],
                    "members": [],
                    "blacklist": [],
                }
            },
        }
        overlay_registry = {
            "version": "workspace-dynamic",
            "themes": {
                "edge_ai_physical_ai": {
                    "name": "端侧AI与物理AI",
                    "keywords": ["端侧AI", "物理AI"],
                    "members": [
                        {
                            "ts_code": "000001.SZ",
                            "name": "测试锚点",
                            "tier": "leader_10cm",
                            "board_limit": 10.0,
                            "purity": "high",
                        },
                        {
                            "ts_code": "300001.SZ",
                            "name": "测试弹性",
                            "tier": "elastic_20cm",
                            "board_limit": 20.0,
                            "purity": "high",
                        },
                    ],
                    "blacklist": [],
                }
            },
        }
        merged = merge_theme_registry(base_registry, overlay_registry)
        self.assertIn("base_theme", merged["themes"])
        self.assertIn("edge_ai_physical_ai", merged["themes"])
        self.assertNotIn("edge_ai_physical_ai", base_registry["themes"])

        event = CatalystEvent(
            theme_id="edge_ai_physical_ai",
            catalyst_level="S",
            pub_time="2026-12-21T08:10:00",
            decision_time="2026-12-21T09:25:00",
        )
        histories = {
            "000001.SZ": HistoricalMemoryInput("000001.SZ", limit_up_days_ago=[2], max_streak_250d=2),
            "300001.SZ": HistoricalMemoryInput("300001.SZ", limit_up_days_ago=[30], max_streak_250d=2),
        }
        auctions = {
            "000001.SZ": AuctionBar(
                "000001.SZ", open_pct=10.0, auction_amt=9000, prev_day_amt=300000, bid_lock_ratio=2.0
            ),
            "300001.SZ": AuctionBar("300001.SZ", open_pct=4.5, auction_amt=30000, prev_day_amt=200000),
        }
        res = evaluate_auction_dispatch(
            merged["themes"]["edge_ai_physical_ai"],
            event,
            histories,
            auctions,
            macro_sentiment_quantile=0.65,
        )
        self.assertEqual(res["action"], "TRIGGER_ENTRY")
        self.assertEqual(res["anchors"][0]["ts_code"], "000001.SZ")
        self.assertEqual([p["ts_code"] for p in res["picks"]], ["300001.SZ"])


if __name__ == "__main__":
    unittest.main()
