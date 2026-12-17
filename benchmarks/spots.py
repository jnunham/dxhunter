"""From the repo root run python -m benchmarks.spots (no live feeds)."""

import csv
import json
from pathlib import Path
from statistics import median
from timeit import repeat

from app import core, odds


def main():
    assets = Path(core.__file__).parent
    with (assets / "cty.csv").open(encoding="utf8") as f:
        catalog = core.Catalog(json.loads((assets / "entities.json").read_text()), csv.reader(f))
    cfg = dict(call="N0CALL", grid="EN72", receivers={}, overrides={})
    filters = dict(core.DEFAULT, profile="All spots", modes=["CW"])
    spots = [
        dict(id=i, call="N0CALL" if i % 31 == 0 else f"EA8A{i % 500}",
             source="RBN", spotter=f"S{i % 100}", grid=f"IL{i % 100:02}",
             time=i / 10, khz=14025, mode="CW", snr=15)
        for i in range(12000)
    ]

    def refresh():
        rows, _, _ = core.evaluate(reversed(spots), cfg, filters, None, catalog, set(), 1200)
        idx = odds.build_index(reversed(spots), cfg, catalog, 1200)
        return [odds.chance(row, idx, catalog, 1200) for row in rows[:250]]

    scores = refresh()
    assert len(scores) == 250 and any(s["score"] for s in scores)
    seconds = median(repeat(refresh, number=1, repeat=7))
    print(f"12k spots, 250 scores, median warm refresh {seconds * 1000:.2f} ms")


if __name__ == "__main__":
    main()
