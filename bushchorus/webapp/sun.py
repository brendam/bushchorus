"""
sun.py — sun times, day parts and sky brightness for the review app, from the
standard library only.

Sun times use NOAA's simplified solar algorithm, computed in UTC and returned in the
timezone of the datetime passed in. A naive datetime, or a day with no sunrise or
sunset, gives None.
"""
from __future__ import annotations

import functools
import math
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import TypedDict

from . import settings

config = settings.config

ZENITH_OFFICIAL = 90.833   # sunrise and sunset: solar disc radius and refraction
ZENITH_CIVIL = 96.0        # civil twilight: sun 6° below horizon

PARTS = ("night", "dawn", "day", "dusk")


def _solar_events_utc(d: date, lat: float, lon: float,
                      zenith: float) -> tuple[datetime, datetime] | None:
    """The UTC times the sun rises and sets through zenith angle *zenith* on local day *d*.
    For eastern longitudes the rise can fall on the previous UTC day."""
    doy = d.timetuple().tm_yday
    # Fractional year at local solar noon. The -lon/360 term places it on the local
    # day at *lon*.
    gamma = 2 * math.pi / 365.25 * (doy - 1 + 0.5 - lon / 360)
    eqtime = 229.18 * (0.000075
                       + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                       - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918
            - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    lat_r = math.radians(lat)
    cos_ha = (math.cos(math.radians(zenith)) / (math.cos(lat_r) * math.cos(decl))
              - math.tan(lat_r) * math.tan(decl))
    if not -1.0 <= cos_ha <= 1.0:
        return None
    ha = math.degrees(math.acos(cos_ha))
    midnight = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    rise = midnight + timedelta(minutes=720 - 4 * (lon + ha) - eqtime)
    sett = midnight + timedelta(minutes=720 - 4 * (lon - ha) - eqtime)
    return rise, sett


class SunTimes(TypedDict):
    dawn: datetime
    sunrise: datetime
    sunset: datetime
    dusk: datetime


@functools.lru_cache(maxsize=4096)
def _sun_times_cached(d: date, lat: float, lon: float) -> SunTimes | None:
    official = _solar_events_utc(d, lat, lon, ZENITH_OFFICIAL)
    civil = _solar_events_utc(d, lat, lon, ZENITH_CIVIL)
    if official is None or civil is None:
        return None
    return {"dawn": civil[0], "sunrise": official[0],
            "sunset": official[1], "dusk": civil[1]}


def sun_times(d: date, lat: float, lon: float, tz: tzinfo) -> SunTimes | None:
    """The day's civil dawn, sunrise, sunset and civil dusk in *tz*, for local date *d*."""
    utc = _sun_times_cached(d, round(lat, 4), round(lon, 4))
    if utc is None:
        return None
    return {"dawn": utc["dawn"].astimezone(tz), "sunrise": utc["sunrise"].astimezone(tz),
            "sunset": utc["sunset"].astimezone(tz), "dusk": utc["dusk"].astimezone(tz)}


def _fmt_delta(td: timedelta) -> str:
    mins = round(td.total_seconds() / 60)
    if mins < 100:
        return f"{mins} min"
    return f"{mins // 60} h {mins % 60:02d} m"


def day_part(dt: datetime, lat: float, lon: float) -> dict | None:
    """The day part (PARTS) of an aware datetime, its time from sunrise or sunset as
    text, and the day's sun times."""
    if dt.tzinfo is None:
        return None
    t = sun_times(dt.date(), lat, lon, dt.tzinfo)
    if t is None:
        return None
    if dt < t["dawn"]:
        part, rel = "night", f"{_fmt_delta(t['sunrise'] - dt)} before sunrise"
    elif dt < t["sunrise"]:
        part, rel = "dawn", f"{_fmt_delta(t['sunrise'] - dt)} before sunrise"
    elif dt < t["sunset"]:
        part = "day"
        after, before = dt - t["sunrise"], t["sunset"] - dt
        rel = (f"{_fmt_delta(after)} after sunrise" if after <= before
               else f"{_fmt_delta(before)} before sunset")
    elif dt < t["dusk"]:
        part, rel = "dusk", f"{_fmt_delta(dt - t['sunset'])} after sunset"
    else:
        part, rel = "night", f"{_fmt_delta(dt - t['sunset'])} after sunset"
    return {"part": part, "rel": rel, **t}


def brightness(dt: datetime, lat: float, lon: float) -> float | None:
    """Sky brightness from 0 at night to 1 by day, linear across civil twilight."""
    if dt.tzinfo is None:
        return None
    t = sun_times(dt.date(), lat, lon, dt.tzinfo)
    if t is None:
        return None
    if dt <= t["dawn"] or dt >= t["dusk"]:
        return 0.0
    if dt < t["sunrise"]:
        return (dt - t["dawn"]) / (t["sunrise"] - t["dawn"])
    if dt <= t["sunset"]:
        return 1.0
    return (t["dusk"] - dt) / (t["dusk"] - t["sunset"])


def _clip_coords(c: dict) -> tuple[float, float] | None:
    """A clip row's own lat/lon, else its deployment's coordinates from config, which
    can be the coarse town fallback."""
    raw_lat, raw_lon = c.get("lat"), c.get("lon")
    if raw_lat is not None and raw_lon is not None:     # a sqlite NULL arrives as None
        try:
            lat, lon = float(raw_lat), float(raw_lon)
            if math.isfinite(lat) and math.isfinite(lon):   # a pandas NULL arrives as NaN
                return lat, lon
        except (TypeError, ValueError):
            pass
    dep_id = c.get("deployment_id")
    if dep_id is None:
        return None
    dep = config.find_deployment(dep_id)
    if dep is None or dep.get("lat") is None or dep.get("lon") is None:
        return None
    return float(dep["lat"]), float(dep["lon"])


def clip_sun(c: dict) -> dict | None:
    """The day part, relative position and sun-times tooltip for a detection-store clip row."""
    raw = c.get("detection_datetime")
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    coords = _clip_coords(c)
    if coords is None:
        return None
    info = day_part(dt, *coords)
    if info is None:
        return None
    tooltip = (f"civil dawn {info['dawn']:%H:%M} · sunrise {info['sunrise']:%H:%M}"
               f" · sunset {info['sunset']:%H:%M} · dusk {info['dusk']:%H:%M}"
               f" (local, this date + location)")
    return {"part": info["part"], "rel": info["rel"], "tooltip": tooltip}
