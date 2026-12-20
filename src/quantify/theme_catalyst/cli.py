from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

from .engine import (
    AuctionBar,
    CatalystEvent,
    EngineConfig,
    HistoricalMemoryInput,
    evaluate_auction_dispatch,
)


def merge_theme_registry(
    base_registry: dict, overlay_registry: dict | None = None
) -> dict:
    """合并基础题材注册表与工作区动态扩展；同名题材以 overlay 的完整定义为准。"""
    merged = copy.deepcopy(base_registry)
    if not overlay_registry:
        return merged
    overlay_themes = overlay_registry.get("themes", {})
    if not isinstance(overlay_themes, dict):
        raise TypeError("overlay_registry['themes'] must be an object")
    themes = merged.setdefault("themes", {})
    if not isinstance(themes, dict):
        raise TypeError("base_registry['themes'] must be an object")
    themes.update(copy.deepcopy(overlay_themes))
    return merged


def main() -> int:
    parser = argparse.ArgumentParser(description="Theme Catalyst 9:25 Auction Dispatcher")
    parser.add_argument(
        "--registry",
        default="skills/theme-catalyst/themes_registry.json",
        help="Path to themes_registry.json",
    )
    parser.add_argument(
        "--overlay",
        default=None,
        help="工作区动态题材扩展 JSON；不存在时忽略，同名题材覆盖基础注册表",
    )
    parser.add_argument(
        "--input-json",
        default="-",
        help="Path to auction snapshot payload JSON, or '-' for stdin",
    )
    args = parser.parse_args()

    registry_data = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    if args.overlay:
        overlay_path = Path(args.overlay)
        if overlay_path.is_file():
            overlay_data = json.loads(overlay_path.read_text(encoding="utf-8"))
            registry_data = merge_theme_registry(registry_data, overlay_data)
    raw_payload = (
        sys.stdin.read()
        if args.input_json == "-"
        else Path(args.input_json).read_text(encoding="utf-8")
    )
    payload = json.loads(raw_payload)

    event = CatalystEvent(**payload["event"])
    themes = registry_data.get("themes", {})
    if event.theme_id not in themes:
        print(json.dumps({"error": f"Unknown theme_id: {event.theme_id}"}, ensure_ascii=False))
        return 1

    histories = {
        k: HistoricalMemoryInput(ts_code=k, **v)
        for k, v in payload.get("histories", {}).items()
    }
    auctions = {
        k: AuctionBar(ts_code=k, **v)
        for k, v in payload.get("auctions", {}).items()
    }
    cfg_dict = payload.get("config")
    if cfg_dict:
        if "elastic_20cm_open_range" in cfg_dict:
            cfg_dict["elastic_20cm_open_range"] = tuple(cfg_dict["elastic_20cm_open_range"])
        if "core_10cm_open_range" in cfg_dict:
            cfg_dict["core_10cm_open_range"] = tuple(cfg_dict["core_10cm_open_range"])
        cfg = EngineConfig(**cfg_dict)
    else:
        cfg = EngineConfig()

    result = evaluate_auction_dispatch(
        theme_meta=themes[event.theme_id],
        event=event,
        histories=histories,
        auctions=auctions,
        macro_sentiment_quantile=payload.get("macro_sentiment_quantile", 0.55),
        cfg=cfg,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
