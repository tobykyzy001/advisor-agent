import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.quantify.theme_catalyst.hub_runtime import (
    FrozenStageInvalid,
    HubRuntimeError,
    get_state,
    import_replay_fixture,
    load_fixture,
    payload_hash,
    resolve_or_synthesize_plan,
    sandbox_replay,
    verify_stage1,
)

FIXTURE = Path("src/research-hub/replays/2026-12-21.json")


class TestResearchHubReplay(unittest.TestCase):
    def test_real_fixture_has_complete_cross_section_and_no_anchor_diagnostics(self) -> None:
        fixture = load_fixture(FIXTURE)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = import_replay_fixture(root, FIXTURE)
            self.assertEqual(result["action"], "ANCHOR_OK_NO_COMFORT_TARGET")
            self.assertEqual(result["picks"], [])
            diagnostics = result["candidate_diagnostics"]
            self.assertEqual(len(diagnostics), 4)
            self.assertEqual([item["rank"] for item in diagnostics], [1, 2, 3, 4])
            self.assertEqual(
                {item["ts_code"] for item in diagnostics},
                {"003029.SZ", "603232.SH", "688489.SH", "002268.SZ"},
            )
            self.assertEqual(result["diagnostic_summary"]["pool_size"], 4)
            for item in diagnostics:
                self.assertFalse(item["eligible_for_pick"])
                self.assertEqual(len(item["checks"]), 6)
                self.assertIsNotNone(item["composite_score"])
            self.assertTrue(result["anchors"])
            anchor_types = {item["anchor_type"] for item in result["anchors"]}
            self.assertIn("elastic_20cm_leader", anchor_types)
            self.assertIn("tier_resonance", anchor_types)
            self.assertIn("过热超出舒适区", result["reason"])
            self.assertIn("中军高开未达右侧阈值", result["reason"])

            by_code = {item["ts_code"]: item for item in diagnostics}
            # 真实09:25截面：格尔软件高开4.59%但竞价额/昨额仅2.47%，未达8%的锚点量能线。
            self.assertAlmostEqual(by_code["603232.SH"]["open_pct"], 4.59, places=2)
            self.assertAlmostEqual(
                by_code["603232.SH"]["auc_to_prev_ratio"], 0.0247, places=4
            )
            self.assertTrue(
                by_code["603232.SH"]["checks"]["anchor_confirmed"]["passed"]
            )
            self.assertTrue(
                by_code["002268.SZ"]["checks"]["auction_volume"]["passed"]
            )
            self.assertAlmostEqual(by_code["002268.SZ"]["robust_auc_ratio"], 0.0567, places=4)
            self.assertFalse(
                by_code["688489.SH"]["checks"]["open_in_comfort_range"]["passed"]
            )
            self.assertTrue(
                by_code["003029.SZ"]["checks"]["open_in_comfort_range"]["passed"]
            )
            self.assertFalse(
                by_code["003029.SZ"]["checks"]["auction_volume"]["passed"]
            )
            self.assertFalse(by_code["003029.SZ"]["checks"]["cooled"]["passed"])
            self.assertFalse(by_code["603232.SH"]["checks"]["cooled"]["passed"])

            state = get_state(
                root, fixture_dir=FIXTURE.parent, trade_date="2026-12-21"
            )
            self.assertEqual(state["active"]["mode"], "replay")
            self.assertEqual(state["active"]["result"]["action"], "ANCHOR_OK_NO_COMFORT_TARGET")
            self.assertEqual(state["active"]["status"]["stages"]["stage1"]["state"], "done")
            self.assertEqual(state["active"]["status"]["stages"]["stage2"]["state"], "done")
            self.assertEqual(fixture["trade_date"], "2026-12-21")
            self.assertEqual(
                fixture["auction_snapshot"]["stage1_payload_sha256"],
                fixture["stage1"]["payload_sha256"],
            )

    def test_frozen_stage_tampering_is_blocked(self) -> None:
        fixture = load_fixture(FIXTURE)
        tampered = copy.deepcopy(fixture["stage1"])
        first_code = next(iter(tampered["payload"]["market_context"]))
        tampered["payload"]["market_context"][first_code]["prev_close"] += 0.01
        with self.assertRaises(FrozenStageInvalid):
            verify_stage1(tampered, "2026-12-21")

    def test_snapshot_from_wrong_frozen_hash_is_rejected(self) -> None:
        fixture = load_fixture(FIXTURE)
        tampered_snapshot = copy.deepcopy(fixture["auction_snapshot"])
        tampered_snapshot["stage1_payload_sha256"] = "0" * 64
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            import_replay_fixture(root, FIXTURE)
            (root / "output/research-hub/runs/2026-12-21/auction_snapshot.json").write_text(
                json.dumps(tampered_snapshot, ensure_ascii=False), encoding="utf-8"
            )
            data = get_state(root, fixture_dir=FIXTURE.parent, trade_date="2026-12-21")
            self.assertEqual(data["active"]["mode"], "invalid")
            self.assertTrue(data["errors"])

    def test_sandbox_override_recomputes_without_touching_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline = import_replay_fixture(root, FIXTURE)
            self.assertEqual(baseline["action"], "ANCHOR_OK_NO_COMFORT_TARGET")
            directory = root / "output/research-hub/runs/2026-12-21"
            before = {
                name: payload_hash(json.loads((directory / name).read_text(encoding="utf-8")))
                for name in ("result.json", "stage1.json", "auction_snapshot.json", "status.json")
            }
            sandbox = sandbox_replay(
                root,
                "2026-12-21",
                config_override={
                    "anchor_high_open_min": 4.0,
                    "anchor_auc_prev_ratio_min": 0.01,
                    "min_entry_auc_prev_ratio": 0.01,
                    "min_cooldown_days": 0,
                    "core_10cm_open_range": [0.5, 6.3],
                },
            )
            self.assertTrue(sandbox["sandbox"])
            self.assertEqual(sandbox["result"]["action"], "TRIGGER_ENTRY")
            self.assertIn("603232.SH", [p["ts_code"] for p in sandbox["result"]["picks"]])
            after = {
                name: payload_hash(json.loads((directory / name).read_text(encoding="utf-8")))
                for name in ("result.json", "stage1.json", "auction_snapshot.json", "status.json")
            }
            self.assertEqual(before, after)
            state = get_state(root, fixture_dir=FIXTURE.parent)
            self.assertEqual(state["active"]["result"]["action"], "ANCHOR_OK_NO_COMFORT_TARGET")
            self.assertEqual(state["active"]["result"]["picks"], [])

    def test_builtin_fixture_is_available_read_only_before_runtime_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = get_state(root, fixture_dir=FIXTURE.parent)
            self.assertEqual(state["selected_date"], "2026-12-21")
            self.assertEqual(state["active"]["mode"], "builtin_replay")
            self.assertEqual(state["active"]["result"]["action"], "ANCHOR_OK_NO_COMFORT_TARGET")
            self.assertFalse((root / "output/research-hub").exists())

    def test_stage1_plan_resolves_from_existing_stage1_without_plan_file(self) -> None:
        fixture = load_fixture(FIXTURE)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "output/research-hub/runs/2026-12-21"
            run.mkdir(parents=True)
            (run / "stage1.json").write_text(
                json.dumps(fixture["stage1"], ensure_ascii=False), encoding="utf-8"
            )
            plan = resolve_or_synthesize_plan(root, "2026-12-21")
            self.assertEqual(plan["event"]["theme_id"], "post_quantum_security")
            self.assertEqual(len(plan["theme_meta"]["members"]), 4)
            self.assertFalse((root / "output/research-hub/plans").exists())
        with tempfile.TemporaryDirectory() as empty, self.assertRaisesRegex(
            HubRuntimeError, "尚未生成 2026-12-21 的盘前题材计划"
        ):
            resolve_or_synthesize_plan(empty, "2026-12-21")


if __name__ == "__main__":
    unittest.main()
