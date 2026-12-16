"""Train Mekina Value on collected Ethiopian asking prices and print error and coverage.

    python -m app.listings.train            # uses data/listings_raw.csv + config/listings.yaml
"""
from __future__ import annotations

import json

from ..valuation.model import Valuer
from .clean import load

MIN_ROWS = 200

if __name__ == "__main__":
    df = load()
    print(df.groupby("family").size().rename("rows").to_string())
    print("new price basis:", df["new_price_basis"].value_counts().to_dict())
    if len(df) < MIN_ROWS:
        raise SystemExit(f"only {len(df)} clean rows; collect at least {MIN_ROWS} before trusting error or coverage")
    report = Valuer().fit(df)
    report["note"] = "Ethiopian ASKING prices from public listings, not sale prices"
    print(json.dumps(report, indent=2))
