"""T5–T6: tracking events and delivery metrics."""
from __future__ import annotations

import json
import pathlib

import pandas as pd

from .parsing import parse_datetime

_REQUIRED_FIELDS = ("event_id", "shipment_id", "type", "ts")


def read_events(folder) -> tuple[pd.DataFrame, dict]:
    """T5. Read every *.jsonl file in folder -> (events DataFrame, stats dict)."""
    folder_path = pathlib.Path(folder)
    files = sorted(p for p in folder_path.iterdir() if p.is_file() and p.suffix == ".jsonl")

    seen_ids: set[str] = set()
    rows: list[dict] = []
    stats = {
        "files": len(files),
        "lines": 0,
        "bad_lines": 0,
        "duplicates": 0,
        "events": 0,
    }

    for fp in files:
        with fp.open("r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line:
                    continue
                stats["lines"] += 1
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    stats["bad_lines"] += 1
                    continue

                if not isinstance(obj, dict):
                    stats["bad_lines"] += 1
                    continue

                if any(k not in obj or obj[k] is None or str(obj[k]).strip() == "" for k in _REQUIRED_FIELDS):
                    stats["bad_lines"] += 1
                    continue

                try:
                    ts = parse_datetime(str(obj["ts"]))
                    if ts is None:
                        raise ValueError("empty ts")
                except ValueError:
                    stats["bad_lines"] += 1
                    continue

                event_id = str(obj["event_id"]).strip()
                if event_id in seen_ids:
                    stats["duplicates"] += 1
                    continue
                seen_ids.add(event_id)

                rows.append({
                    "event_id": event_id,
                    "shipment_id": str(obj["shipment_id"]).strip(),
                    "type": str(obj["type"]).strip(),
                    "ts": ts,
                })

    stats["events"] = len(rows)
    df = pd.DataFrame(rows, columns=["event_id", "shipment_id", "type", "ts"])
    if not df.empty:
        df = df.sort_values(["ts", "event_id"]).reset_index(drop=True)
    return df, stats


def delivery_metrics(clean: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """T6. One row per clean shipment: shipment_id, delivered_at, transit_hours, on_time."""
    delivered_by_sid: dict[str, list] = {}
    if not events.empty:
        deliv = events[events["type"] == "delivered"]
        for sid, ts in zip(deliv["shipment_id"], deliv["ts"]):
            delivered_by_sid.setdefault(sid, []).append(ts)
        for ts_list in delivered_by_sid.values():
            ts_list.sort()

    rows: list[dict] = []
    for rec in clean.to_dict("records"):
        sid = rec["shipment_id"]
        created_at = rec["created_at"]
        promised_date = rec["promised_date"]
        status = rec["status"]

        # Convert pandas Timestamp/NaT if present
        if pd.isna(created_at):
            created_at = None
        elif hasattr(created_at, "to_pydatetime"):
            created_at = created_at.to_pydatetime()

        if pd.isna(promised_date):
            promised_date = None

        delivered_at = None
        if status != "cancelled" and created_at is not None:
            for ts in delivered_by_sid.get(sid, ()):
                if hasattr(ts, "to_pydatetime"):
                    ts = ts.to_pydatetime()
                if ts >= created_at:
                    delivered_at = ts
                    break

        if delivered_at is not None and created_at is not None:
            transit_hours = round((delivered_at - created_at).total_seconds() / 3600.0, 2)
        else:
            transit_hours = None

        if delivered_at is not None and promised_date is not None:
            on_time = delivered_at.date() <= promised_date
        else:
            on_time = None

        rows.append({
            "shipment_id": sid,
            "delivered_at": delivered_at,
            "transit_hours": transit_hours,
            "on_time": on_time,
        })

    df = pd.DataFrame(rows, columns=["shipment_id", "delivered_at", "transit_hours", "on_time"])
    if not df.empty:
        df = df.sort_values("shipment_id").reset_index(drop=True)
    return df
