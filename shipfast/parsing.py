"""T1–T3: parsing helpers. Rules: TASKS.md and DATASET.md."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

TASHKENT_TZ = dt.timezone(dt.timedelta(hours=5))
_EMPTY_TOKENS = {"", "-", "n/a", "na", "null", "none"}
_CURRENCY_RE = re.compile(r"(?:so['’]?m|uzs|usd|kzt|\$)", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_EPOCH_RE = re.compile(r"^\d{9,11}$")
_WEIGHT_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(kg|g)?$", re.IGNORECASE)

_DT_PATTERNS = (
    (re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}$"), "%Y-%m-%d %H:%M:%S"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}$"), "%Y-%m-%d %H:%M"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}$"), "%d.%m.%Y %H:%M:%S"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}$"), "%d.%m.%Y %H:%M"),
    (re.compile(r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}$"), "%m/%d/%Y %H:%M:%S"),
    (re.compile(r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}$"), "%m/%d/%Y %H:%M"),
)

_DATE_PATTERNS = (
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4}$"), "%d.%m.%Y"),
    (re.compile(r"^\d{2}/\d{2}/\d{4}$"), "%m/%d/%Y"),
)


def _is_empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in _EMPTY_TOKENS
    return False


def _validate_thousands(int_part: str, sep: str) -> str:
    groups = int_part.split(sep)
    if not (1 <= len(groups[0]) <= 3 and groups[0].isdigit()):
        raise ValueError(f"Invalid thousands grouping: {int_part!r}")
    for g in groups[1:]:
        if not (len(g) == 3 and g.isdigit()):
            raise ValueError(f"Invalid thousands grouping: {int_part!r}")
    return "".join(groups)


def parse_amount(value) -> Decimal | None:
    """T1. A money string (or int/Decimal) -> Decimal with exactly 2 decimals, None if empty, ValueError if invalid."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Invalid amount: {value!r}")
    if isinstance(value, int):
        return Decimal(value).quantize(Decimal("0.01"))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Invalid amount: {value!r}")
        q = value.quantize(Decimal("0.01"))
        if q != value:
            raise ValueError(f"Too many decimal places: {value!r}")
        return q
    if not isinstance(value, str):
        raise ValueError(f"Invalid amount type: {type(value).__name__}")

    s = value.strip()
    if s.lower() in _EMPTY_TOKENS:
        return None

    s = _CURRENCY_RE.sub("", s)
    s = _SPACE_RE.sub("", s)
    if not s:
        raise ValueError(f"Invalid amount: {value!r}")

    neg = False
    if s.startswith("-"):
        neg = True
        s = s[1:]
    if not s or not re.fullmatch(r"[\d.,]+", s):
        raise ValueError(f"Invalid amount: {value!r}")

    has_dot = "." in s
    has_comma = "," in s

    if has_dot and has_comma:
        if s.rfind(".") > s.rfind(","):
            dec_sep, thou_sep = ".", ","
        else:
            dec_sep, thou_sep = ",", "."
        if s.count(dec_sep) != 1:
            raise ValueError(f"Invalid amount: {value!r}")
        int_part, frac_part = s.split(dec_sep)
        if not int_part or not (1 <= len(frac_part) <= 2 and frac_part.isdigit()):
            raise ValueError(f"Invalid amount: {value!r}")
        int_digits = _validate_thousands(int_part, thou_sep)
        num_str = f"{int_digits}.{frac_part}"
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        count = s.count(sep)
        if count == 1:
            left, right = s.split(sep)
            if not left or not right or not left.isdigit() or not right.isdigit():
                raise ValueError(f"Invalid amount: {value!r}")
            if 1 <= len(right) <= 2:
                num_str = f"{left}.{right}"
            elif len(right) == 3:
                num_str = _validate_thousands(s, sep)
            else:
                raise ValueError(f"Invalid amount: {value!r}")
        else:
            num_str = _validate_thousands(s, sep)
    else:
        num_str = s

    try:
        dec = Decimal(f"-{num_str}" if neg else num_str).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid amount: {value!r}") from exc
    return dec


def parse_datetime(value) -> dt.datetime | None:
    """T2. Any supported timestamp -> NAIVE datetime in Tashkent local time (UTC+5). None if empty."""
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        raise ValueError(f"Invalid datetime type: {type(value).__name__}")

    s = value.strip()
    if _EPOCH_RE.match(s):
        return dt.datetime.fromtimestamp(int(s), tz=dt.timezone.utc).astimezone(TASHKENT_TZ).replace(tzinfo=None)

    # Timezone-aware ISO strings (ending with Z or +/-HH:MM)
    if s.endswith("Z") or re.search(r"[+-]\d{2}:\d{2}$", s):
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        try:
            parsed = dt.datetime.fromisoformat(iso)
        except ValueError as exc:
            raise ValueError(f"Invalid datetime: {value!r}") from exc
        if parsed.tzinfo is None:
            return parsed
        return parsed.astimezone(TASHKENT_TZ).replace(tzinfo=None)

    # Naive local Tashkent formats
    normalized = s.replace("T", " ")
    for pattern, fmt in _DT_PATTERNS:
        if pattern.match(s):
            return dt.datetime.strptime(normalized, fmt)

    raise ValueError(f"Invalid datetime: {value!r}")


def parse_date(value) -> dt.date | None:
    """T2. YYYY-MM-DD, DD.MM.YYYY or MM/DD/YYYY -> date. None if empty."""
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        raise ValueError(f"Invalid date type: {type(value).__name__}")

    s = value.strip()
    for pattern, fmt in _DATE_PATTERNS:
        if pattern.match(s):
            return dt.datetime.strptime(s, fmt).date()

    raise ValueError(f"Invalid date: {value!r}")


def parse_weight(value) -> float | None:
    """T3. '1.5', '1,5', '2.25 kg', '1500g' -> kilograms rounded to 3 decimals. None if empty."""
    if _is_empty(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"Invalid weight: {value!r}")
    if isinstance(value, (int, float)):
        return round(float(value), 3)
    if not isinstance(value, str):
        raise ValueError(f"Invalid weight type: {type(value).__name__}")

    s = value.strip()
    m = _WEIGHT_RE.match(s)
    if not m:
        raise ValueError(f"Invalid weight: {value!r}")

    num = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "kg").lower()
    kg = num / 1000.0 if unit == "g" else num
    return round(kg, 3)


def normalize_phone(value) -> str | None:
    """T3. Any Uzbek phone spelling -> '+998XXXXXXXXX', or None if it isn't a valid Uzbek number."""
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) == 12 and digits.startswith("998"):
        return f"+{digits}"
    if len(digits) == 9:
        return f"+998{digits}"
    if len(digits) == 10 and digits.startswith("8"):
        return f"+998{digits[1:]}"
    return None
