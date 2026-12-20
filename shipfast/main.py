"""T10: the pipeline.

    python -m shipfast.main --data data --out out --api-url http://localhost:8000 --api-key dev-key [--dsn ...]
"""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import sys

import pandas as pd

from .api import ApiClient
from .cleaning import CLEAN_COLUMNS, clean_shipments, load_reference, read_shipments
from .events import delivery_metrics, read_events
from .load import load_shipments
from .report import REPORT_COLUMNS, carrier_report


def _fmt_dt(v) -> str:
    if v is None or pd.isna(v):
        return ""
    if hasattr(v, "to_pydatetime"):
        v = v.to_pydatetime()
    return v.strftime("%Y-%m-%d %H:%M:%S")


def _fmt_date(v) -> str:
    if v is None or pd.isna(v):
        return ""
    if hasattr(v, "date") and not hasattr(v, "strftime"):
        return str(v)
    return v.strftime("%Y-%m-%d")


def _fmt_num(v, decimals: int) -> str:
    if v is None or pd.isna(v):
        return ""
    return f"{float(v):.{decimals}f}"


def _fmt_bool(v) -> str:
    if v is None or pd.isna(v):
        return ""
    return "true" if bool(v) else "false"


def _write_csv(path: pathlib.Path, columns: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(columns)
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--dsn", help="optional: also load the clean shipments into PostgreSQL")
    a = ap.parse_args(argv)

    data_dir = pathlib.Path(a.data)
    out_dir = pathlib.Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Read reference data and shipments, and clean them (T4)
    carriers, cities = load_reference(data_dir)
    raw = read_shipments(data_dir / "shipments.csv")
    clean, rejects = clean_shipments(raw, carriers, cities)

    # 2. Read events (T5) and compute delivery metrics (T6)
    events_df, event_stats = read_events(data_dir / "events")
    metrics = delivery_metrics(clean, events_df)

    # 3. Build carrier report with rates from API (T7, T8)
    client = ApiClient(a.api_url, a.api_key)
    report = carrier_report(clean, metrics, carriers, client.get_rate)

    # 4. Download all customers (T7)
    customers = client.get_all_customers()

    # 5. Optional DB load (T9)
    if a.dsn:
        load_shipments(clean, a.dsn)

    # Write clean_shipments.csv
    clean_rows = [
        [
            r["shipment_id"],
            "" if r["customer_phone"] is None or pd.isna(r["customer_phone"]) else r["customer_phone"],
            r["carrier_code"],
            r["origin_city"],
            r["dest_city"],
            _fmt_dt(r["created_at"]),
            _fmt_date(r["promised_date"]),
            _fmt_num(r["weight_kg"], 3),
            _fmt_num(r["cost"], 2),
            r["currency"],
            r["status"],
            _fmt_dt(r["updated_at"]),
        ]
        for r in clean.to_dict("records")
    ]
    _write_csv(out_dir / "clean_shipments.csv", CLEAN_COLUMNS, clean_rows)

    # Write rejects.csv
    rejects_rows = [
        [int(r["row"]), r["shipment_id"], r["reason"]]
        for r in rejects.to_dict("records")
    ]
    _write_csv(out_dir / "rejects.csv", ["row", "shipment_id", "reason"], rejects_rows)

    # Write delivery_metrics.csv
    metrics_rows = [
        [
            r["shipment_id"],
            _fmt_dt(r["delivered_at"]),
            _fmt_num(r["transit_hours"], 2),
            _fmt_bool(r["on_time"]),
        ]
        for r in metrics.to_dict("records")
    ]
    _write_csv(
        out_dir / "delivery_metrics.csv",
        ["shipment_id", "delivered_at", "transit_hours", "on_time"],
        metrics_rows,
    )

    # Write carrier_report.csv
    report_rows = [
        [
            r["carrier_code"],
            r["carrier_name"],
            int(r["shipments"]),
            int(r["delivered"]),
            _fmt_num(r["on_time_rate"], 4),
            _fmt_num(r["avg_transit_hours"], 2),
            _fmt_num(r["revenue_usd"], 2),
        ]
        for r in report.to_dict("records")
    ]
    _write_csv(out_dir / "carrier_report.csv", REPORT_COLUMNS, report_rows)

    # Write summary.json
    rejects_by_reason = {
        str(k): int(v)
        for k, v in sorted(rejects["reason"].value_counts().items())
    } if not rejects.empty else {}

    summary = {
        "rows_read": int(len(raw)),
        "clean": int(len(clean)),
        "rejected": int(len(rejects)),
        "rejects_by_reason": rejects_by_reason,
        "events": event_stats,
        "customers": int(len(customers)),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
