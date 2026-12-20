"""T8: carrier report."""
from __future__ import annotations

import pandas as pd

REPORT_COLUMNS = ["carrier_code", "carrier_name", "shipments", "delivered", "on_time_rate",
                  "avg_transit_hours", "revenue_usd"]


def carrier_report(clean: pd.DataFrame, metrics: pd.DataFrame, carriers: list[dict], get_rate) -> pd.DataFrame:
    """T8. One row per carrier in carriers.json, sorted by carrier_code. get_rate(date, currency) -> float."""
    carrier_map = {c["code"].strip().upper(): c["name"] for c in carriers}

    if not clean.empty:
        active = clean[clean["status"] != "cancelled"].copy()
        merged = active.merge(metrics, on="shipment_id", how="left")
    else:
        merged = pd.DataFrame(columns=list(clean.columns) + ["delivered_at", "transit_hours", "on_time"])

    rows: list[dict] = []
    for code in sorted(carrier_map):
        name = carrier_map[code]
        sub = merged[merged["carrier_code"] == code] if not merged.empty else merged
        shipments_count = len(sub)
        if shipments_count == 0:
            rows.append({
                "carrier_code": code,
                "carrier_name": name,
                "shipments": 0,
                "delivered": 0,
                "on_time_rate": None,
                "avg_transit_hours": None,
                "revenue_usd": 0.0,
            })
            continue

        delivered_sub = sub[sub["delivered_at"].notna()]
        delivered_count = len(delivered_sub)

        on_time_sub = sub[sub["on_time"].notna()]
        if len(on_time_sub) > 0:
            on_time_rate = round(sum(1 for v in on_time_sub["on_time"] if bool(v)) / len(on_time_sub), 4)
        else:
            on_time_rate = None

        if delivered_count > 0:
            hours = [float(h) for h in delivered_sub["transit_hours"] if pd.notna(h)]
            avg_transit_hours = round(sum(hours) / len(hours), 2) if hours else None
        else:
            avg_transit_hours = None

        revenue = 0.0
        for rec in sub.to_dict("records"):
            created_at = rec["created_at"]
            day = created_at.to_pydatetime().date() if hasattr(created_at, "to_pydatetime") else created_at.date()
            rate = float(get_rate(day, rec["currency"]))
            revenue += float(rec["cost"]) / rate
        revenue_usd = round(revenue, 2)

        rows.append({
            "carrier_code": code,
            "carrier_name": name,
            "shipments": shipments_count,
            "delivered": delivered_count,
            "on_time_rate": on_time_rate,
            "avg_transit_hours": avg_transit_hours,
            "revenue_usd": revenue_usd,
        })

    return pd.DataFrame(rows, columns=REPORT_COLUMNS)
