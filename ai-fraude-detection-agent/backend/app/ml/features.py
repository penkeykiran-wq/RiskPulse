from datetime import datetime, timezone
from math import atan2, cos, radians, sin, sqrt
from pathlib import Path

FEATURE_NAMES: list[str] = [
    "amount",
    "amount_to_avg_ratio",
    "txn_count_10m",
    "txn_count_1h",
    "is_new_device",
    "distance_from_home_km",
    "travel_speed_kmh",
    "failed_attempts_10m",
    "hour_of_day",
]

ARTIFACTS_DIR: Path = Path(__file__).resolve().parent / "artifacts"
IMPOSSIBLE_TRAVEL_SPEED_KMH: float = 800.0
EARTH_RADIUS_KM: float = 6371.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two (lat, lon) coordinates in kilometers."""
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = (
        sin(d_lat / 2.0) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2.0) ** 2
    )
    c = 2.0 * atan2(sqrt(a), sqrt(max(1.0 - a, 0.0)))
    return EARTH_RADIUS_KM * c


def ensure_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes to UTC and convert aware datetimes to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
