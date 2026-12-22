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

        meta = json.loads(json.dumps(self.theme_meta))
        next(m for m in meta["members"] if m["ts_code"] == "000158.SZ")["purity"] = "medium"
        res = evaluate_auction_dispatch(meta, event, histories, auctions, macro_sentiment_quantile=0.65)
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

    def test_no_anchor_still_ranks_all_four_candidates_with_thresholds(self) -> None:
        """无锚点分支仍应诊断池内全部四股，但不产生可买 picks。"""
        meta = {
            "name": "后量子密码",
            "members": [
                {
                    "ts_code": "603232.SH",
                    "name": "格尔软件",
                    "tier": "leader_10cm",
                    "board_limit": 10.0,
                    "purity": "high",
                },
                {
                    "ts_code": "688489.SH",
                    "name": "三未信安",
                    "tier": "elastic_20cm",
                    "board_limit": 20.0,
                    "purity": "high",
                },
                {
                    "ts_code": "002268.SZ",
                    "name": "电科网安",
                    "tier": "capacity_core",
                    "board_limit": 10.0,
                    "purity": "high",
                },
                {
                    "ts_code": "300579.SZ",
                    "name": "数字认证",
                    "tier": "elastic_20cm",
                    "board_limit": 20.0,
                    "purity": "medium",
                },
            ],
            "blacklist": [],
        }
        event = CatalystEvent(
            theme_id="post_quantum_cryptography",
            catalyst_level="A",
            pub_time="2026-12-19T08:00:00",
            decision_time="2026-12-21T09:25:00",
        )
        histories = {
            "603232.SH": HistoricalMemoryInput(
                "603232.SH", limit_up_days_ago=[1, 3, 30], max_streak_250d=3
            ),
            "688489.SH": HistoricalMemoryInput(
                "688489.SH", limit_up_days_ago=[2, 4, 9], max_streak_250d=4
            ),
            "002268.SZ": HistoricalMemoryInput(
                "002268.SZ", limit_up_days_ago=[3], max_streak_250d=2
            ),
            "300579.SZ": HistoricalMemoryInput(
                "300579.SZ", limit_up_days_ago=[4, 40], max_streak_250d=2
            ),
        }
        auctions = {
            "603232.SH": AuctionBar(
                "603232.SH", 3.00, 2000.0, 100000.0
            ),
            "688489.SH": AuctionBar(
                "688489.SH", 2.00, 3000.0, 100000.0
            ),
            "002268.SZ": AuctionBar(
                "002268.SZ", 1.10, 10000.0, 300000.0
            ),
            "300579.SZ": AuctionBar(
                "300579.SZ", 2.61, 500.0, 40000.0
            ),
        }

        res = evaluate_auction_dispatch(
            meta, event, histories, auctions, macro_sentiment_quantile=0.55
        )

        self.assertEqual(res["action"], "NO_ANCHOR_CONSENSUS")
        self.assertEqual(res["anchors"], [])
        self.assertEqual(res["picks"], [])
        diagnostics = res["candidate_diagnostics"]
        self.assertEqual(len(diagnostics), 4)
        self.assertEqual([d["rank"] for d in diagnostics], [1, 2, 3, 4])
        self.assertEqual(
            {d["ts_code"] for d in diagnostics},
            {"603232.SH", "688489.SH", "002268.SZ", "300579.SZ"},
        )
        scores = [d["composite_score"] for d in diagnostics]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for item in diagnostics:
            self.assertFalse(item["eligible_for_pick"])
            self.assertEqual(item["primary_blocking_reason"], "ANCHOR_CONFIRMED")
            self.assertEqual(
                set(item["checks"]),
                {
                    "anchor_confirmed",
                    "auction_data",
                    "buyable",
                    "cooled",
                    "auction_volume",
                    "open_in_comfort_range",
                },
            )
            self.assertIsNotNone(item["composite_score"])
            self.assertIsNotNone(item["score_components"])
            for check in item["checks"].values():
                self.assertIn("passed", check)
                self.assertIn("actual", check)
                self.assertIn("threshold", check)

        by_code = {d["ts_code"]: d for d in diagnostics}
        self.assertFalse(by_code["603232.SH"]["checks"]["anchor_confirmed"]["passed"])
        self.assertFalse(by_code["688489.SH"]["checks"]["open_in_comfort_range"]["passed"])
        self.assertTrue(by_code["300579.SZ"]["checks"]["open_in_comfort_range"]["passed"])
        self.assertFalse(by_code["300579.SZ"]["checks"]["auction_volume"]["passed"])
        self.assertEqual(res["diagnostic_summary"]["diagnosed"], 4)
        self.assertEqual(res["diagnostic_summary"]["eligible_for_pick"], 0)

    def test_diagnostics_keep_missing_auction_member_visible(self) -> None:
        """池内成员缺竞价截面时仍应进入诊断表，并明确标成缺失而非静默消失。"""
        meta = json.loads(json.dumps(self.theme_meta))
        meta["members"] = meta["members"][:4]
        event = CatalystEvent(
            theme_id="huawei_ascend_harmony",
            catalyst_level="A",
            pub_time="2026-12-01T08:00:00",
            decision_time="2026-12-01T09:25:00",
        )
        res = evaluate_auction_dispatch(
            meta, event, {}, {"000158.SZ": AuctionBar("000158.SZ", 3.0, 10000, 300000)}
        )
        self.assertEqual(res["action"], "NO_ANCHOR_CONSENSUS")
        self.assertEqual(len(res["candidate_diagnostics"]), 4)
        missing = [
            d for d in res["candidate_diagnostics"] if d["ts_code"] != "000158.SZ"
        ]
        self.assertEqual(len(missing), 3)
        for item in missing:
            self.assertIsNone(item["composite_score"])
            self.assertFalse(item["checks"]["auction_data"]["passed"])
            self.assertIn("AUCTION_DATA", item["blocking_reasons"])

    def test_robust_ref_amount_unlocks_large_auction_and_elastic_anchor(self) -> None:
        """稳健分母避免天量昨额错杀，并允许合规20cm先锋独立确认锚点。"""
        meta = {
            "name": "微观结构测试",
            "members": [
                {"ts_code": "000001.SZ", "name": "10cm观察", "tier": "leader_10cm", "board_limit": 10.0, "purity": "medium"},
                {"ts_code": "688001.SH", "name": "弹性先锋", "tier": "elastic_20cm", "board_limit": 20.0, "purity": "high"},
                {"ts_code": "002001.SZ", "name": "容量中军", "tier": "capacity_core", "board_limit": 10.0, "purity": "medium"},
            ],
            "blacklist": [],
        }
        event = CatalystEvent("微观结构", "A", "2026-12-19T08:00:00", "2026-12-21T09:25:00")
        auctions = {
            "000001.SZ": AuctionBar("000001.SZ", 3.0, 1500.0, 100000.0, ref_day_amt=70000.0),
            "688001.SH": AuctionBar("688001.SH", 14.47, 3738.0, 71455.0, ref_day_amt=71455.0),
            "002001.SZ": AuctionBar("002001.SZ", 1.12, 17930.0, 532780.0, ref_day_amt=316136.0),
        }
        res = evaluate_auction_dispatch(meta, event, {}, auctions, macro_sentiment_quantile=0.55)
        self.assertEqual(res["action"], "ANCHOR_OK_NO_COMFORT_TARGET")
        self.assertEqual(res["picks"], [])
        self.assertEqual(res["anchors"][0]["ts_code"], "688001.SH")
        self.assertEqual(res["anchors"][0]["anchor_type"], "elastic_20cm_leader")
        by_code = {d["ts_code"]: d for d in res["candidate_diagnostics"]}
        self.assertTrue(by_code["002001.SZ"]["checks"]["auction_volume"]["passed"])
        self.assertAlmostEqual(by_code["002001.SZ"]["robust_auc_ratio"], 0.0567, places=4)
        self.assertIn("稳健量比", by_code["002001.SZ"]["checks"]["auction_volume"]["actual"])
        self.assertIn("17930万", by_code["002001.SZ"]["checks"]["auction_volume"]["actual"])
        self.assertIn("过热超出舒适区", res["reason"])
        self.assertIn("中军高开未达右侧阈值", res["reason"])


if __name__ == "__main__":
    unittest.main()
