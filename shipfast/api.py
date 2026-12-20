"""T7: client for the ShipFast partner API (mock_api/server.py)."""
from __future__ import annotations

import datetime as dt
import time

import requests  # noqa: F401


class ApiError(Exception):
    """Raised for API failures. `status` is the HTTP status code, or None for a timeout/connection error."""

    def __init__(self, status, message=""):
        super().__init__(f"API error {status}: {message}")
        self.status = status


_RETRY_STATUSES = {429, 500, 502, 503, 504}


class ApiClient:
    def __init__(self, base_url, api_key, timeout=2.0, max_retries=4, backoff=0.5, sleep=time.sleep):
        """Keep every argument. Always wait with self.sleep (never time.sleep directly): tests replace it."""
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.sleep = sleep
        self._rates_cache: dict[dt.date, dict] = {}

    def get_json(self, path, params=None):
        """GET base_url + path with retries. Returns the parsed JSON body."""
        url = f"{self.base_url}{path}"
        headers = {"X-API-Key": self.api_key}
        last_status = None
        last_msg = ""

        for attempt in range(self.max_retries + 1):
            retry_after = None
            try:
                resp = requests.get(url, headers=headers, params=params, timeout=self.timeout)
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
                last_status = None
                last_msg = str(exc)
            else:
                if resp.status_code == 200:
                    return resp.json()
                last_status = resp.status_code
                last_msg = getattr(resp, "text", "")
                if resp.status_code not in _RETRY_STATUSES:
                    raise ApiError(resp.status_code, last_msg)
                ra = resp.headers.get("Retry-After")
                if ra is not None:
                    try:
                        retry_after = float(ra)
                    except ValueError:
                        retry_after = None

            if attempt < self.max_retries:
                wait = retry_after if retry_after is not None else self.backoff * (2 ** attempt)
                self.sleep(wait)

        raise ApiError(last_status, last_msg)

    def get_rates(self, day: dt.date) -> dict:
        """Rates for `day` (or the closest earlier day that has rates, at most 7 days back). Cached."""
        if day in self._rates_cache:
            return self._rates_cache[day]

        last_err = None
        for offset in range(8):
            target = day - dt.timedelta(days=offset)
            if target in self._rates_cache:
                rates = self._rates_cache[target]
                self._rates_cache[day] = rates
                return rates
            try:
                data = self.get_json("/rates", params={"date": target.isoformat()})
            except ApiError as exc:
                if exc.status == 404:
                    last_err = exc
                    continue
                raise
            rates = data["rates"]
            self._rates_cache[target] = rates
            self._rates_cache[day] = rates
            return rates

        raise last_err if last_err is not None else ApiError(404, f"No rates found for {day}")

    def get_rate(self, day: dt.date, currency: str) -> float:
        """Units of `currency` per 1 USD on `day`. USD is always 1.0 (no request)."""
        cur = currency.strip().upper()
        if cur == "USD":
            return 1.0
        rates = self.get_rates(day)
        return float(rates[cur])

    def get_all_customers(self) -> list:
        """Every customer, following next_page until it is null."""
        customers: list = []
        page = 1
        while page is not None:
            data = self.get_json("/customers", params={"page": page})
            customers.extend(data.get("items", []))
            page = data.get("next_page")
        return customers
