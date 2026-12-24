"""Compare data/sector_map.json with Angel's contract file. Changes nothing.

    python data/generate_sector_map.py

Prints the F&O stocks that have no sector yet (the site shows them under "NEW")
and the ones that are not in F&O any more. Add or edit rows in sector_map.json.
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx

SCRIP_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"


def main() -> None:
    known = json.loads((Path(__file__).parent / "sector_map.json").read_text(encoding="utf-8"))
    resp = httpx.get(SCRIP_URL, timeout=60)
    resp.raise_for_status()
    live = {
        s["name"] for s in resp.json()
        if s.get("exch_seg") == "NFO" and s.get("instrumenttype") == "FUTSTK" and "NSETEST" not in s["name"]
    }
    print(f"{len(live)} F&O stocks today, {len(known)} in sector_map.json")
    print("No sector yet:", ", ".join(sorted(live - set(known))) or "none")
    print("Not in F&O today:", ", ".join(sorted(set(known) - live)) or "none")


if __name__ == "__main__":
    main()
