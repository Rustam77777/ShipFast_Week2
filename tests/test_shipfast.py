"""Unit tests for ShipFast Week 2 tasks (T1-T8)."""
import datetime as dt
import json
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from shipfast.api import ApiClient, ApiError
from shipfast.cleaning import CLEAN_COLUMNS, clean_shipments, load_reference, read_shipments
from shipfast.events import delivery_metrics, read_events
from shipfast.parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight
from shipfast.report import REPORT_COLUMNS, carrier_report


# --- T1: parse_amount ---
@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("-", None),
        ("N/A", None),
        ("na", None),
        ("NULL", None),
        ("none", None),
        (100, Decimal("100.00")),
        (Decimal("12.5"), Decimal("12.50")),
        ("125 000", Decimal("125000.00")),
        ("125\u00a0000", Decimal("125000.00")),
        ("125\u202f000", Decimal("125000.00")),
        ("1,250.50", Decimal("1250.50")),
        ("1.250,50", Decimal("1250.50")),
        ("1 250,50", Decimal("1250.50")),
        ("$12.50", Decimal("12.50")),
        ("98 000 so'm", Decimal("98000.00")),
        ("12,5", Decimal("12.50")),
        ("125,000", Decimal("125000.00")),
        ("1.250.000", Decimal("1250000.00")),
        ("-45.60", Decimal("-45.60")),
        ("1000 UZS", Decimal("1000.00")),
    ],
)
def test_parse_amount_valid(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize("raw", ["12.3456", "1,250.505", "abc", "1,23,456", "12.", "USD", True])
def test_parse_amount_invalid(raw):
    with pytest.raises(ValueError):
        parse_amount(raw)


# --- T2: parse_datetime / parse_date ---
def test_parse_datetime_valid():
    assert parse_datetime(None) is None
    assert parse_datetime("  ") is None
    assert parse_datetime("2026-11-03 14:22:05") == dt.datetime(2026, 11, 3, 14, 22, 5)
    assert parse_datetime("2026-11-03T14:22") == dt.datetime(2026, 11, 3, 14, 22)
    assert parse_datetime("03.11.2026 14:22") == dt.datetime(2026, 11, 3, 14, 22)
    assert parse_datetime("11/03/2026 14:22:00") == dt.datetime(2026, 11, 3, 14, 22, 0)
    assert parse_datetime("2026-11-03T09:22:05Z") == dt.datetime(2026, 11, 3, 14, 22, 5)
    assert parse_datetime("2026-11-03T12:22:05+03:00") == dt.datetime(2026, 11, 3, 14, 22, 5)
    assert parse_datetime("1793697725") == dt.datetime(2026, 11, 3, 14, 22, 5)
    assert parse_datetime("2026-11-03T09:22:05Z").tzinfo is None


@pytest.mark.parametrize("raw", ["2026-11-03", "31.11.2026 10:00", "not-a-date"])
def test_parse_datetime_invalid(raw):
    with pytest.raises(ValueError):
        parse_datetime(raw)


def test_parse_date_valid():
    assert parse_date("") is None
    assert parse_date("2026-11-05") == dt.date(2026, 11, 5)
    assert parse_date("05.11.2026") == dt.date(2026, 11, 5)
    assert parse_date("11/05/2026") == dt.date(2026, 11, 5)


# --- T3: parse_weight / normalize_phone ---
def test_parse_weight_and_phone():
    assert parse_weight("") is None
    assert parse_weight("1.5") == 1.5
    assert parse_weight("1,5") == 1.5
    assert parse_weight("2.25 kg") == 2.25
    assert parse_weight("1500g") == 1.5
    assert parse_weight("0.7KG") == 0.7
    assert normalize_phone("+998 90 123 45 67") == "+998901234567"
    assert normalize_phone("90-123-45-67") == "+998901234567"
    assert normalize_phone("8 90 123-45-67") == "+998901234567"
    assert normalize_phone("n/a") is None
    assert normalize_phone("12345") is None


# --- T5: read_events ---
def test_read_events(tmp_path):
    f1 = tmp_path / "2026-11-01.jsonl"
    f1.write_text(
        "\n".join([
            json.dumps({"event_id": "E2", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-01T10:00:00+05:00"}),
            "",
            "{bad json",
            json.dumps(["not", "a", "dict"]),
            json.dumps({"event_id": "E3", "shipment_id": "SF-1", "type": "delivered"}),  # missing ts
            json.dumps({"event_id": "E1", "shipment_id": "SF-1", "type": "picked_up", "ts": "2026-11-01T04:00:00Z"}),
        ]),
        encoding="utf-8",
    )
    f2 = tmp_path / "2026-11-02.jsonl"
    f2.write_text(
        json.dumps({"event_id": "E2", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-02T10:00:00+05:00"}),
        encoding="utf-8",
    )
    (tmp_path / "ignore.txt").write_text("ignored", encoding="utf-8")

    df, stats = read_events(tmp_path)
    assert stats == {"files": 2, "lines": 6, "bad_lines": 3, "duplicates": 1, "events": 2}
    assert list(df["event_id"]) == ["E1", "E2"]
    assert df.iloc[0]["ts"] == dt.datetime(2026, 11, 1, 9, 0, 0)


# --- T7: ApiClient ---
def test_api_client_retry_and_cache():
    sleeps = []
    client = ApiClient("http://example.test", "k", backoff=0.5, sleep=sleeps.append)

    r_429 = MagicMock(status_code=429, headers={"Retry-After": "1.5"}, text="slow down")
    r_503 = MagicMock(status_code=503, headers={}, text="unavailable")
    r_200 = MagicMock(status_code=200, headers={}, json=lambda: {"rates": {"UZS": 12500.0}})

    with patch("shipfast.api.requests.get", side_effect=[r_429, r_503, r_200]) as mock_get:
        assert client.get_rate(dt.date(2026, 11, 3), "USD") == 1.0
        assert mock_get.call_count == 0
        assert client.get_rate(dt.date(2026, 11, 3), "UZS") == 12500.0
        assert client.get_rate(dt.date(2026, 11, 3), "UZS") == 12500.0  # cached
        assert mock_get.call_count == 3
        assert sleeps == [1.5, 1.0]


def test_api_client_404_no_retry_and_fallback():
    sleeps = []
    client = ApiClient("http://example.test", "k", sleep=sleeps.append)

    r_404 = MagicMock(status_code=404, headers={}, text="not found")
    r_200 = MagicMock(status_code=200, headers={}, json=lambda: {"rates": {"KZT": 500.0}})

    with patch("shipfast.api.requests.get", side_effect=[r_404, r_200]):
        assert client.get_rate(dt.date(2026, 11, 2), "KZT") == 500.0
    assert sleeps == []


# --- T8: carrier_report ---
def test_carrier_report_empty_carrier_and_cancelled():
    carriers = [{"code": "A", "name": "Alpha"}, {"code": "B", "name": "Beta"}]
    clean = pd.DataFrame([
        {
            "shipment_id": "S1", "customer_phone": None, "carrier_code": "A",
            "origin_city": "Tashkent", "dest_city": "Samarkand",
            "created_at": dt.datetime(2026, 11, 1, 10, 0),
            "promised_date": dt.date(2026, 11, 2), "weight_kg": 1.0,
            "cost": Decimal("100.00"), "currency": "USD", "status": "delivered",
            "updated_at": dt.datetime(2026, 11, 2, 10, 0),
        },
        {
            "shipment_id": "S2", "customer_phone": None, "carrier_code": "A",
            "origin_city": "Tashkent", "dest_city": "Samarkand",
            "created_at": dt.datetime(2026, 11, 1, 10, 0),
            "promised_date": dt.date(2026, 11, 2), "weight_kg": 1.0,
            "cost": Decimal("500.00"), "currency": "USD", "status": "cancelled",
            "updated_at": dt.datetime(2026, 11, 2, 10, 0),
        },
    ], columns=CLEAN_COLUMNS)
    metrics = pd.DataFrame([
        {"shipment_id": "S1", "delivered_at": dt.datetime(2026, 11, 2, 10, 0), "transit_hours": 24.0, "on_time": True},
        {"shipment_id": "S2", "delivered_at": None, "transit_hours": None, "on_time": None},
    ])
    rep = carrier_report(clean, metrics, carriers, lambda d, c: 1.0)
    assert list(rep.columns) == REPORT_COLUMNS
    assert list(rep["carrier_code"]) == ["A", "B"]
    assert rep.iloc[0]["shipments"] == 1
    assert rep.iloc[0]["revenue_usd"] == 100.0
    assert rep.iloc[1]["shipments"] == 0
    assert rep.iloc[1]["revenue_usd"] == 0.0
