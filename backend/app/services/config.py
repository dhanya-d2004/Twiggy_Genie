from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env", encoding="utf-8-sig")

try:
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30))

# Centre coordinates computed from dataset restaurants per city
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.96801, 77.58710),
    "bangalore": (12.96801, 77.58710),
    "chennai": (13.06893, 80.27467),
    "delhi": (28.62248, 77.21457),
    "hyderabad": (17.38923, 78.48036),
    "mumbai": (19.05897, 72.87822),
    "pune": (18.51159, 73.87447),
}

CANONICAL_CITIES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "chennai": "Chennai",
    "delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "pune": "Pune",
}


def normalize_city(city: str | None) -> str:
    if not city:
        return "Bengaluru"
    key = city.strip().lower()
    return CANONICAL_CITIES.get(key, city.strip().title())


def city_coords(city: str | None) -> tuple[float, float]:
    if not city:
        return CITY_CENTERS["bengaluru"]
    key = city.strip().lower()
    return CITY_CENTERS.get(key, CITY_CENTERS["bengaluru"])


def build_async_db_url_and_args(raw_url: str) -> tuple[str, dict[str, Any]]:
    """Convert any postgres:// / postgresql:// URL to asyncpg-compatible URL + connect_args."""
    url = raw_url.strip()
    if not url:
        return "", {}

    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]
    elif url.startswith("postgresql+psycopg2://"):
        url = "postgresql+asyncpg://" + url[len("postgresql+psycopg2://") :]

    connect_args: dict[str, Any] = {}
    parsed = urlparse(url)
    if parsed.scheme.startswith("postgresql+asyncpg"):
        params = dict(parse_qsl(parsed.query, keep_blank_values=True))
        sslmode = params.pop("sslmode", None)
        ssl_param = params.pop("ssl", None)
        # asyncpg does not accept libpq's channel_binding parameter in URL query
        params.pop("channel_binding", None)
        if sslmode and sslmode.lower() in {"require", "verify-ca", "verify-full", "prefer"}:
            connect_args["ssl"] = "require"
        elif ssl_param and ssl_param.lower() in {"true", "1", "require"}:
            connect_args["ssl"] = "require"
        new_query = urlencode(params)
        url = urlunparse(parsed._replace(query=new_query))
    return url, connect_args


class Settings:
    def __init__(self) -> None:
        raw_db = os.getenv("DATABASE_URL") or os.getenv("database_url") or ""
        raw_test_db = os.getenv("TEST_DATABASE_URL") or ""
        self.raw_database_url: str = raw_db.strip()
        self.database_url, self.db_connect_args = build_async_db_url_and_args(self.raw_database_url)
        self.test_database_url, self.test_db_connect_args = build_async_db_url_and_args(raw_test_db.strip())
        self.base_url: str = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
        self.gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
        self.llm_model: str = os.getenv("LLM_MODEL", "gemini-2.5-flash").strip()
        self.llm_fallback_model: str = os.getenv("LLM_FALLBACK_MODEL", "gemini-2.5-flash-lite").strip()
        self.sim_speed: float = float(os.getenv("SIM_SPEED", "10"))
        self.test_clock: str = os.getenv("TEST_CLOCK", "").strip()
        self.confirm_ttl_seconds: int = int(os.getenv("CONFIRM_TTL_SECONDS", "300"))
        self.avg_speed_kmph: float = float(os.getenv("AVG_SPEED_KMPH", "20"))
        self.high_value_threshold_paise: int = int(os.getenv("HIGH_VALUE_THRESHOLD_PAISE", "200000"))
        self.eval_rate_limit_per_min: int = int(os.getenv("EVAL_RATE_LIMIT_PER_MIN", "30"))
        self.token_ttl_days: int = int(os.getenv("TOKEN_TTL_DAYS", "30"))
        self.env: str = os.getenv("ENV", "development").strip().lower()
        self.max_tool_calls_per_turn: int = int(os.getenv("MAX_TOOL_CALLS_PER_TURN", "8"))
        self.use_pg_notify: bool = os.getenv("USE_PG_NOTIFY", "true").strip().lower() in {"1", "true", "yes"}


@lru_cache
def get_settings() -> Settings:
    return Settings()


def utc_now() -> datetime:
    """Return current UTC time, or fixed TEST_CLOCK when configured outside production."""
    settings = get_settings()
    tc = settings.test_clock
    if tc and settings.env != "production":
        dt = datetime.fromisoformat(tc.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def to_ist(dt: datetime | None = None) -> datetime:
    base = dt if dt is not None else utc_now()
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base.astimezone(IST)
