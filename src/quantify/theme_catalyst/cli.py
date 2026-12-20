from __future__ import annotations

import argparse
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Theme Catalyst 9:25 Auction Dispatcher")
    parser.add_argument(
        "--registry",
        default="skills/theme-catalyst/themes_registry.json",
        help="Path to themes_registry.json",
    )
    parser.add_argument(
        "--input-json",
        default="-",
        help="Path to auction snapshot payload JSON, or '-' for stdin",
    )
    args = parser.parse_args()

    registry_data = json.loads(Path(args.registry).read_text(encoding="utf-8"))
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
