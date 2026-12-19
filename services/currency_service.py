import json
import os
import time
import urllib.request
from decimal import Decimal, ROUND_HALF_UP
from flask import session

SUPPORTED_CURRENCIES = ("INR", "USD")
DEFAULT_CURRENCY = "INR"
FX_CACHE_TTL_SECONDS = 6 * 3600  # 6 hours
FX_CACHE_PATH = os.path.join(os.path.dirname(__file__), ".fx_cache.json")

_MEMORY_CACHE: dict = {
    "rate": None,
    "source": None,
    "fetched_at": 0.0,
}


def _fetch_live_inr_to_usd() -> tuple[Decimal, str]:
    """Fetch live INR -> USD exchange rate from public exchange-rate APIs."""
    providers = [
        ("ExchangeRate-API (open.er-api.com)", "https://open.er-api.com/v6/latest/INR"),
        ("Frankfurter ECB (api.frankfurter.app)", "https://api.frankfurter.app/latest?from=INR&to=USD"),
    ]
    last_err = None
    for source_name, url in providers:
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "VELORA-FX-Client/1.0"}
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                usd_val = data.get("rates", {}).get("USD")
                if usd_val and float(usd_val) > 0:
                    return Decimal(str(usd_val)), source_name
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"Unable to retrieve live exchange rate: {last_err}")


def get_inr_to_usd_info(force_refresh: bool = False) -> dict:
    """Return live cached INR -> USD rate metadata without hardcoding exchange rates."""
    now = time.time()
    if (
        not force_refresh
        and _MEMORY_CACHE["rate"] is not None
        and (now - _MEMORY_CACHE["fetched_at"]) < FX_CACHE_TTL_SECONDS
    ):
        return {
            "rate": float(_MEMORY_CACHE["rate"]),
            "rate_decimal": str(_MEMORY_CACHE["rate"]),
            "source": _MEMORY_CACHE["source"],
            "fetched_at": _MEMORY_CACHE["fetched_at"],
        }

    # Try disk cache if still fresh
    if not force_refresh and os.path.exists(FX_CACHE_PATH):
        try:
            with open(FX_CACHE_PATH, "r", encoding="utf-8") as f:
                disk = json.load(f)
            if (now - float(disk.get("fetched_at", 0))) < FX_CACHE_TTL_SECONDS and disk.get("rate"):
                _MEMORY_CACHE["rate"] = Decimal(str(disk["rate"]))
                _MEMORY_CACHE["source"] = disk.get("source", "Cached Live API")
                _MEMORY_CACHE["fetched_at"] = float(disk["fetched_at"])
                return {
                    "rate": float(_MEMORY_CACHE["rate"]),
                    "rate_decimal": str(_MEMORY_CACHE["rate"]),
                    "source": _MEMORY_CACHE["source"],
                    "fetched_at": _MEMORY_CACHE["fetched_at"],
                }
        except Exception:
            pass

    try:
        rate_dec, source_name = _fetch_live_inr_to_usd()
        _MEMORY_CACHE["rate"] = rate_dec
        _MEMORY_CACHE["source"] = source_name
        _MEMORY_CACHE["fetched_at"] = now
        try:
            with open(FX_CACHE_PATH, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "rate": str(rate_dec),
                        "source": source_name,
                        "fetched_at": now,
                    },
                    f,
                )
        except Exception:
            pass
        return {
            "rate": float(rate_dec),
            "rate_decimal": str(rate_dec),
            "source": source_name,
            "fetched_at": now,
        }
    except Exception:
        # If offline temporarily, reuse last fetched disk cache if available
        if os.path.exists(FX_CACHE_PATH):
            with open(FX_CACHE_PATH, "r", encoding="utf-8") as f:
                disk = json.load(f)
            rate_dec = Decimal(str(disk["rate"]))
            return {
                "rate": float(rate_dec),
                "rate_decimal": str(rate_dec),
                "source": f"{disk.get('source', 'Cached Live API')} (Offline Cache)",
                "fetched_at": float(disk.get("fetched_at", now)),
            }
        raise


def get_active_currency() -> str:
    cur = (session.get("currency") or DEFAULT_CURRENCY).upper()
    return cur if cur in SUPPORTED_CURRENCIES else DEFAULT_CURRENCY


def set_active_currency(currency_code: str) -> str:
    code = (currency_code or DEFAULT_CURRENCY).upper().strip()
    if code not in SUPPORTED_CURRENCIES:
        raise ValueError("Unsupported currency. Choose INR or USD.")
    session["currency"] = code
    session.modified = True
    return code


def convert_inr(amount_inr, target_currency: str | None = None) -> Decimal:
    """Convert base INR Decimal/float accurately into target currency using live rate."""
    cur = (target_currency or get_active_currency()).upper()
    base = Decimal(str(amount_inr or 0))
    if cur == "INR":
        return base.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    fx = get_inr_to_usd_info()
    rate_dec = Decimal(fx["rate_decimal"])
    return (base * rate_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_indian_number(value: Decimal) -> str:
    """Format a number using Indian grouping (e.g. 1,24,999 or 1,499)."""
    quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if quantized < 0 else ""
    abs_val = abs(quantized)
    int_part, frac_part = f"{abs_val:.2f}".split(".")

    if len(int_part) <= 3:
        grouped = int_part
    else:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        pairs = []
        while len(rest) > 2:
            pairs.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            pairs.insert(0, rest)
        grouped = ",".join(pairs) + "," + last3

    if frac_part == "00":
        return f"{sign}{grouped}"
    return f"{sign}{grouped}.{frac_part}"


def format_price(amount_inr, target_currency: str | None = None) -> str:
    """Format base INR amount into ₹ INR (Indian grouping) or $ USD."""
    cur = (target_currency or get_active_currency()).upper()
    converted = convert_inr(amount_inr, cur)
    if cur == "INR":
        return f"₹{format_indian_number(converted)}"
    return f"${converted:,.2f}"

