"""T4: shipment cleaning."""
from __future__ import annotations

import json
import pathlib

import pandas as pd

from .parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight  # noqa: F401

CLEAN_COLUMNS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at",
                 "promised_date", "weight_kg", "cost", "currency", "status", "updated_at"]


def load_reference(data_dir) -> tuple[list[dict], dict]:
    """Given: returns (carriers, cities) from carriers.json and cities.json."""
    d = pathlib.Path(data_dir)
    carriers = json.loads((d / "carriers.json").read_text(encoding="utf-8"))["carriers"]
    cities = json.loads((d / "cities.json").read_text(encoding="utf-8"))
    return carriers, cities


def read_shipments(path) -> pd.DataFrame:
    """Given: every column as a string, empty cells as "" (not NaN)."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")


_VALID_STATUSES = {"created", "in_transit", "delivered", "cancelled", "lost"}


def _normalize_status(value: str) -> str:
    s = value.strip().lower().replace("-", "_").replace(" ", "_")
    while "__" in s:
        s = s.replace("__", "_")
    if s == "canceled":
        s = "cancelled"
    return s


def clean_shipments(raw: pd.DataFrame, carriers: list[dict], cities: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """T4. Returns (clean, rejects). See TASKS.md for the exact rules, columns and order."""
    valid_carriers = {c["code"].strip().upper() for c in carriers}
    city_lookup: dict[str, str] = {}
    for canonical, aliases in cities.items():
        city_lookup[canonical.strip().casefold()] = canonical
        for alias in aliases:
            city_lookup[alias.strip().casefold()] = canonical

    rejects_rows: list[dict] = []
    # Map shipment_id -> (updated_at, row_num, record_dict)
    latest: dict[str, tuple] = {}

    records = raw.to_dict("records")
    for idx, rec in enumerate(records, start=1):
        sid = str(rec.get("shipment_id", "")).strip()
        if not sid:
            rejects_rows.append({"row": idx, "shipment_id": "", "reason": "MISSING_ID"})
            continue

        updated_at = parse_datetime(str(rec.get("updated_at", "")))
        prev = latest.get(sid)
        # Greater updated_at wins; ties go to the later row (>=)
        if prev is None or updated_at >= prev[0]:
            latest[sid] = (updated_at, idx, rec)

    clean_rows: list[dict] = []
    for sid, (updated_at, row_num, rec) in latest.items():
        # 1. BAD_DATE
        try:
            created_at = parse_datetime(rec.get("created_at", ""))
            if created_at is None:
                raise ValueError("empty created_at")
            promised_date = parse_date(rec.get("promised_date", ""))
        except ValueError:
            rejects_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_DATE"})
            continue

        # 2. BAD_WEIGHT
        try:
            weight_kg = parse_weight(rec.get("weight_kg", ""))
            if weight_kg is None or weight_kg <= 0:
                raise ValueError("invalid weight")
        except ValueError:
            rejects_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_WEIGHT"})
            continue

        # 3. BAD_COST
        try:
            cost = parse_amount(rec.get("cost", ""))
            if cost is None or cost <= 0:
                raise ValueError("invalid cost")
        except ValueError:
            rejects_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_COST"})
            continue

        # 4. UNKNOWN_CARRIER
        carrier_code = str(rec.get("carrier_code", "")).strip().upper()
        if carrier_code not in valid_carriers:
            rejects_rows.append({"row": row_num, "shipment_id": sid, "reason": "UNKNOWN_CARRIER"})
            continue

        # 5. UNKNOWN_CITY
        origin_city = city_lookup.get(str(rec.get("origin_city", "")).strip().casefold())
        dest_city = city_lookup.get(str(rec.get("dest_city", "")).strip().casefold())
        if origin_city is None or dest_city is None:
            rejects_rows.append({"row": row_num, "shipment_id": sid, "reason": "UNKNOWN_CITY"})
            continue

        # 6. BAD_STATUS
        status = _normalize_status(str(rec.get("status", "")))
        if status not in _VALID_STATUSES:
            rejects_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_STATUS"})
            continue

        clean_rows.append({
            "shipment_id": sid,
            "customer_phone": normalize_phone(rec.get("customer_phone", "")),
            "carrier_code": carrier_code,
            "origin_city": origin_city,
            "dest_city": dest_city,
            "created_at": created_at,
            "promised_date": promised_date,
            "weight_kg": weight_kg,
            "cost": cost,
            "currency": str(rec.get("currency", "")).strip().upper(),
            "status": status,
            "updated_at": updated_at,
        })

    clean_df = pd.DataFrame(clean_rows, columns=CLEAN_COLUMNS)
    if not clean_df.empty:
        clean_df = clean_df.sort_values("shipment_id").reset_index(drop=True)

    rejects_df = pd.DataFrame(rejects_rows, columns=["row", "shipment_id", "reason"])
    if not rejects_df.empty:
        rejects_df = rejects_df.sort_values("row").reset_index(drop=True)

    return clean_df, rejects_df
