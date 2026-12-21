from __future__ import annotations

import math
from datetime import datetime, time, timedelta

from backend.app.services.config import get_settings, to_ist


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    speed = max(get_settings().avg_speed_kmph, 1.0)
    dist = haversine_km(lat1, lng1, lat2, lng2)
    return max(1, math.ceil((dist / speed) * 60.0))


def calculate_eta_minutes(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
) -> int:
    """ETA = prep time + haversine travel time at configured AVG_SPEED_KMPH."""
    return int(prep_minutes) + travel_minutes(rest_lat, rest_lng, user_lat, user_lng)


def parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    hour = int(parts[0]) % 24
    minute = int(parts[1]) if len(parts) > 1 else 0
    return time(hour=hour, minute=minute)


def is_within_open_hours(open_hours: str, now_utc: datetime | None = None) -> bool:
    """Evaluate HH:MM-HH:MM opening hours in IST, supporting spans crossing midnight."""
    if not open_hours or "-" not in open_hours:
        return False
    try:
        start_s, end_s = open_hours.split("-", 1)
        start_t = parse_hhmm(start_s)
        end_t = parse_hhmm(end_s)
    except Exception:
        return False

    ist_now = to_ist(now_utc)
    cur_t = ist_now.time().replace(second=0, microsecond=0)

    if start_t == end_t:
        return True
    if start_t < end_t:
        return start_t <= cur_t < end_t
    # Overnight window, e.g. 18:00-02:00
    return cur_t >= start_t or cur_t < end_t


def is_restaurant_open(is_open_flag: bool, open_hours: str, now_utc: datetime | None = None) -> bool:
    """Closed if either is_open flag is False OR current IST time is outside open_hours."""
    if not is_open_flag:
        return False
    return is_within_open_hours(open_hours, now_utc)


def compute_eta_at(now_utc: datetime, eta_minutes: int) -> datetime:
    return now_utc + timedelta(minutes=eta_minutes)

