"""
Running evolution analytics service.

Computes deterministic longitudinal running performance metrics over a
selected lookback period:
  - Per-session Aerobic Efficiency Factor (EF = GAP speed / HR, in m/beat)
    with a 5-session moving average trend
  - Monthly volume, average HR, cadence, Z1-Z2 % (using sport-specific running
    HR zones), and flat-terrain HR at the athlete's own cruising pace band
  - Grade-adjusted aerobic decoupling (Pa:Hr) to avoid elevation-profile bias
  - Recurring route clustering (by start coordinates + elevation profile) for
    apples-to-apples comparisons across months

Pure helpers are decoupled from database I/O so both the `/api/analysis/running-evolution`
endpoint and future Coach tools can reuse them directly.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from api.services.core_calculations import (
    classify_value_in_zones,
    is_running_sport,
    resolve_hr_zones_for_sport,
)
from api.services.threshold_detector import (
    compute_gap_speed,
    format_pace_ms,
    is_cadence_locked,
)

DATABASE_SCHEMA = "public"


def _median(values: list[float]) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 == 1 else (s[mid - 1] + s[mid]) / 2.0


def _clean_pace_str(speed_ms: Optional[float]) -> Optional[str]:
    if not speed_ms or speed_ms <= 0:
        return None
    return format_pace_ms(speed_ms).replace("/km", "")


def analyze_running_session(
    activity: dict,
    records: list[dict],
    run_hr_zones: list[dict],
) -> dict:
    """
    Computes clean running metrics for a single activity from its metadata
    and second-by-second records.
    """
    raw = activity.get("session_data")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    raw = raw or {}

    distance_m = float(activity.get("total_distance") or 0)
    moving_sec = float(activity.get("moving_time") or activity.get("total_elapsed_time") or 0)
    ascent_m = float(activity.get("total_ascent") or 0)
    name = raw.get("name") or raw.get("activityName") or "Carrera"

    avg_speed_ms = (distance_m / moving_sec) if (distance_m > 0 and moving_sec > 0) else float(activity.get("avg_speed") or 0)

    # Extract streams: GAP speed, flat segments, HR zones, decoupling, cadence
    gap_samples: list[tuple[float, float]] = []  # (gap_speed, hr)
    flat_samples: list[tuple[float, float]] = []  # (speed, hr) where |grade| < 2%
    hr_cad_pairs: list[tuple[float, float]] = []
    valid_hrs: list[float] = []
    z1_z2_count = 0
    hr_zone_total = 0

    prev_alt: Optional[float] = None
    prev_dist: Optional[float] = None

    for rec in records:
        spd = rec.get("speed")
        hr = rec.get("heart_rate")
        alt = rec.get("altitude")
        dist = rec.get("distance")
        cad = rec.get("cadence")

        valid_hr = hr is not None and 70 <= float(hr) <= 215
        hr_f = float(hr) if valid_hr else None

        if valid_hr and spd is not None and float(spd) >= 1.5:
            valid_hrs.append(hr_f)
            z_name = classify_value_in_zones(hr_f, run_hr_zones)
            if z_name:
                hr_zone_total += 1
                if z_name in ("Z1", "Z2"):
                    z1_z2_count += 1
            if cad is not None and float(cad) > 0:
                hr_cad_pairs.append((hr_f, float(cad)))

        grade = 0.0
        has_grade = False
        if (
            alt is not None and prev_alt is not None
            and dist is not None and prev_dist is not None
        ):
            d_dist = float(dist) - prev_dist
            if d_dist >= 2.0:
                grade = (float(alt) - prev_alt) / d_dist
                has_grade = True

        if spd is not None and float(spd) >= 1.5:
            spd_f = float(spd)
            gap_spd = compute_gap_speed(spd_f, grade) if has_grade else spd_f
            if valid_hr and hr_f >= 90:
                gap_samples.append((gap_spd, hr_f))
                if (not has_grade and ascent_m < 40) or (has_grade and abs(grade) < 0.02):
                    flat_samples.append((spd_f, hr_f))

        if alt is not None:
            prev_alt = float(alt)
        if dist is not None:
            prev_dist = float(dist)

    cadence_locked = is_cadence_locked(hr_cad_pairs)

    avg_hr = None
    if not cadence_locked:
        if valid_hrs:
            avg_hr = sum(valid_hrs) / len(valid_hrs)
        elif activity.get("avg_heart_rate"):
            avg_hr = float(activity["avg_heart_rate"])

    gap_speed_ms = None
    if gap_samples:
        gap_speed_ms = sum(g for g, _ in gap_samples) / len(gap_samples)
    elif avg_speed_ms > 0:
        gap_speed_ms = avg_speed_ms

    ef = None
    if not cadence_locked and gap_speed_ms and avg_hr and avg_hr >= 95:
        ef = round((gap_speed_ms * 60.0) / avg_hr, 3)

    # GAP-based aerobic decoupling (excluding first 10% warmup)
    decoupling_pct = None
    if not cadence_locked and len(gap_samples) >= 120 and moving_sec >= 1500:
        start_idx = int(len(gap_samples) * 0.10)
        steady = gap_samples[start_idx:]
        half = len(steady) // 2
        if half >= 50:
            first_half = steady[:half]
            second_half = steady[half:]
            hr1 = sum(h for _, h in first_half) / len(first_half)
            hr2 = sum(h for _, h in second_half) / len(second_half)
            spd1 = sum(g for g, _ in first_half) / len(first_half)
            spd2 = sum(g for g, _ in second_half) / len(second_half)
            if hr1 > 0 and hr2 > 0 and spd1 > 0:
                ef1 = spd1 / hr1
                ef2 = spd2 / hr2
                decoupling_pct = round(((ef1 - ef2) / ef1) * 100.0, 1)

    cadence_spm = None
    raw_cad = raw.get("averageRunCadence")
    if raw_cad is not None:
        try:
            c_val = float(raw_cad)
            if 110 <= c_val <= 230:
                cadence_spm = round(c_val, 1)
            elif 55 <= c_val < 110:
                cadence_spm = round(c_val * 2.0, 1)
        except (TypeError, ValueError):
            pass
    if cadence_spm is None and hr_cad_pairs:
        cads = [c * 2.0 if c < 110 else c for _, c in hr_cad_pairs if 55 <= c <= 230]
        if cads:
            cadence_spm = round(sum(cads) / len(cads), 1)

    z1_z2_pct = round((z1_z2_count / hr_zone_total) * 100.0, 1) if (hr_zone_total > 0 and not cadence_locked) else None

    start_lat = raw.get("startLatitude")
    start_lon = raw.get("startLongitude")
    try:
        start_lat = float(start_lat) if start_lat is not None else None
        start_lon = float(start_lon) if start_lon is not None else None
    except (TypeError, ValueError):
        start_lat, start_lon = None, None

    return {
        "activity_id": activity.get("activity_id"),
        "date": str(activity.get("date") or "")[:10],
        "month": str(activity.get("date") or "")[:7],
        "name": name,
        "distance_km": round(distance_m / 1000.0, 2),
        "duration_min": round(moving_sec / 60.0, 1),
        "ascent_m": round(ascent_m, 0),
        "avg_speed_ms": round(avg_speed_ms, 3) if avg_speed_ms else None,
        "avg_pace": _clean_pace_str(avg_speed_ms),
        "gap_speed_ms": round(gap_speed_ms, 3) if gap_speed_ms else None,
        "gap_pace": _clean_pace_str(gap_speed_ms),
        "avg_hr": round(avg_hr, 1) if avg_hr is not None else None,
        "ef": ef,
        "cadence_spm": cadence_spm,
        "decoupling_pct": decoupling_pct,
        "z1_z2_pct": z1_z2_pct,
        "cadence_locked": cadence_locked,
        "start_lat": start_lat,
        "start_lon": start_lon,
        "_flat_samples": [] if cadence_locked else flat_samples,
    }


def build_running_evolution_report(session_analyses: list[dict]) -> dict:
    """
    Aggregates analyzed running sessions into time series, monthly trends,
    fixed-pace-band HR tracking, recurring route comparisons, and KPIs.
    """
    if not session_analyses:
        return {
            "has_data": False,
            "summary": {},
            "sessions": [],
            "monthly": [],
            "recurring_routes": [],
        }

    # Chronological order
    sessions = sorted(session_analyses, key=lambda s: (s.get("date") or "", s.get("activity_id") or 0))

    # 1. Determine athlete's personal flat cruising speed band (+/- 0.15 m/s around median flat speed)
    all_flat_speeds = [spd for s in sessions for spd, _ in s.get("_flat_samples", []) if 2.0 <= spd <= 5.5]
    cruise_band_label = None
    cruise_lo = None
    cruise_hi = None
    if len(all_flat_speeds) >= 60:
        med_spd = _median(all_flat_speeds)
        if med_spd:
            cruise_lo = max(1.8, med_spd - 0.15)
            cruise_hi = min(6.0, med_spd + 0.15)
            cruise_band_label = f"{_clean_pace_str(cruise_hi)}–{_clean_pace_str(cruise_lo)}/km"

    # Compute per-session flat_cruise_hr and 5-run moving average of EF
    ef_window: list[float] = []
    public_sessions: list[dict] = []

    for s in sessions:
        flat_hrs = []
        if cruise_lo is not None and cruise_hi is not None:
            flat_hrs = [hr for spd, hr in s.get("_flat_samples", []) if cruise_lo <= spd <= cruise_hi]
        flat_cruise_hr = round(sum(flat_hrs) / len(flat_hrs), 1) if len(flat_hrs) >= 20 else None

        ef_trend = None
        if s.get("ef") is not None:
            ef_window.append(s["ef"])
            if len(ef_window) > 5:
                ef_window.pop(0)
            ef_trend = round(sum(ef_window) / len(ef_window), 3)

        public_sessions.append({
            "activity_id": s["activity_id"],
            "date": s["date"],
            "month": s["month"],
            "name": s["name"],
            "distance_km": s["distance_km"],
            "duration_min": s["duration_min"],
            "ascent_m": s["ascent_m"],
            "avg_pace": s["avg_pace"],
            "gap_pace": s["gap_pace"],
            "avg_hr": s["avg_hr"],
            "ef": s["ef"],
            "ef_trend": ef_trend,
            "cadence_spm": s["cadence_spm"],
            "decoupling_pct": s["decoupling_pct"],
            "z1_z2_pct": s["z1_z2_pct"],
            "flat_cruise_hr": flat_cruise_hr,
        })

    # 2. Monthly aggregation
    by_month: dict[str, list[dict]] = defaultdict(list)
    by_month_flat_hrs: dict[str, list[float]] = defaultdict(list)
    for raw_s, pub_s in zip(sessions, public_sessions):
        m = pub_s["month"]
        if not m:
            continue
        by_month[m].append(pub_s)
        if cruise_lo is not None and cruise_hi is not None:
            by_month_flat_hrs[m].extend(
                hr for spd, hr in raw_s.get("_flat_samples", []) if cruise_lo <= spd <= cruise_hi
            )

    monthly = []
    for m in sorted(by_month.keys()):
        ms = by_month[m]
        hrs = [x["avg_hr"] for x in ms if x["avg_hr"] is not None]
        efs = [x["ef"] for x in ms if x["ef"] is not None]
        cads = [x["cadence_spm"] for x in ms if x["cadence_spm"] is not None]
        z12s = [x["z1_z2_pct"] for x in ms if x["z1_z2_pct"] is not None]
        flat_hrs = by_month_flat_hrs.get(m, [])
        monthly.append({
            "month": m,
            "runs": len(ms),
            "distance_km": round(sum(x["distance_km"] for x in ms), 1),
            "avg_hr": round(sum(hrs) / len(hrs), 1) if hrs else None,
            "avg_ef": round(sum(efs) / len(efs), 3) if efs else None,
            "flat_cruise_hr": round(sum(flat_hrs) / len(flat_hrs), 1) if len(flat_hrs) >= 30 else None,
            "avg_cadence": round(sum(cads) / len(cads), 1) if cads else None,
            "avg_z1_z2_pct": round(sum(z12s) / len(z12s), 1) if z12s else None,
        })

    # 3. Recurring routes clustering (start coordinates rounded to ~1 km + flat vs hilly profile)
    route_groups: dict[tuple, list[dict]] = defaultdict(list)
    for raw_s, pub_s in zip(sessions, public_sessions):
        if raw_s.get("start_lat") is None or raw_s.get("start_lon") is None:
            continue
        if pub_s.get("ef") is None or pub_s.get("avg_hr") is None:
            continue
        lat_bucket = round(raw_s["start_lat"], 2)
        lon_bucket = round(raw_s["start_lon"], 2)
        ascent_per_km = (pub_s["ascent_m"] / pub_s["distance_km"]) if pub_s["distance_km"] > 0 else 0
        terrain = "ondulado" if (pub_s["ascent_m"] >= 60 and ascent_per_km >= 5.5) else "llano"
        route_groups[(lat_bucket, lon_bucket, terrain)].append(pub_s)

    recurring_routes = []
    for (_, _, terrain), grp in sorted(route_groups.items(), key=lambda kv: len(kv[1]), reverse=True):
        if len(grp) < 3:
            continue
        avg_km = sum(x["distance_km"] for x in grp) / len(grp)
        avg_asc = sum(x["ascent_m"] for x in grp) / len(grp)
        base_name = grp[-1]["name"].replace(" Carrera", "").strip() or "Recorrido"
        terrain_label = "Ondulado" if terrain == "ondulado" else "Llano"
        label = f"{base_name} · {terrain_label} (~{avg_km:.1f} km" + (
            f", {int(round(avg_asc))} m D+)" if terrain == "ondulado" else ")"
        )

        # Compare earliest vs latest runs (up to first 2 vs last 2 when >= 5 runs for stability)
        k = 2 if len(grp) >= 5 else 1
        early = grp[:k]
        late = grp[-k:]
        first_ef = round(sum(x["ef"] for x in early) / k, 3)
        latest_ef = round(sum(x["ef"] for x in late) / k, 3)
        ef_delta_pct = round(((latest_ef - first_ef) / first_ef) * 100.0, 1) if first_ef > 0 else None
        first_hr = round(sum(x["avg_hr"] for x in early) / k, 1)
        latest_hr = round(sum(x["avg_hr"] for x in late) / k, 1)
        hr_delta = round(latest_hr - first_hr, 1)

        recurring_routes.append({
            "label": label,
            "terrain": terrain,
            "run_count": len(grp),
            "avg_distance_km": round(avg_km, 1),
            "avg_ascent_m": int(round(avg_asc)),
            "first_ef": first_ef,
            "latest_ef": latest_ef,
            "ef_delta_pct": ef_delta_pct,
            "first_hr": first_hr,
            "latest_hr": latest_hr,
            "hr_delta": hr_delta,
            "runs": [
                {
                    "activity_id": r["activity_id"],
                    "date": r["date"],
                    "distance_km": r["distance_km"],
                    "avg_pace": r["avg_pace"],
                    "avg_hr": r["avg_hr"],
                    "ef": r["ef"],
                    "ascent_m": r["ascent_m"],
                }
                for r in grp[-6:]
            ],
        })
        if len(recurring_routes) >= 3:
            break

    # 4. Top-level KPI summary
    valid_ef_sessions = [s for s in public_sessions if s["ef"] is not None]
    k_cmp = min(4, max(1, len(valid_ef_sessions) // 2)) if len(valid_ef_sessions) >= 2 else 0
    baseline_ef = (
        round(sum(s["ef"] for s in valid_ef_sessions[:k_cmp]) / k_cmp, 3) if k_cmp else None
    )
    current_ef = (
        round(sum(s["ef"] for s in valid_ef_sessions[-k_cmp:]) / k_cmp, 3)
        if k_cmp
        else (valid_ef_sessions[-1]["ef"] if valid_ef_sessions else None)
    )
    ef_change_pct = (
        round(((current_ef - baseline_ef) / baseline_ef) * 100.0, 1)
        if (baseline_ef and current_ef and baseline_ef > 0)
        else None
    )

    months_with_cruise = [m for m in monthly if m["flat_cruise_hr"] is not None]
    baseline_cruise_hr = months_with_cruise[0]["flat_cruise_hr"] if len(months_with_cruise) >= 2 else None
    latest_cruise_hr = months_with_cruise[-1]["flat_cruise_hr"] if months_with_cruise else None
    cruise_hr_delta = (
        round(latest_cruise_hr - baseline_cruise_hr, 1)
        if (baseline_cruise_hr is not None and latest_cruise_hr is not None)
        else None
    )

    recent_cads = [s["cadence_spm"] for s in public_sessions[-5:] if s["cadence_spm"] is not None]
    recent_decoups = [s["decoupling_pct"] for s in public_sessions[-5:] if s["decoupling_pct"] is not None]

    summary = {
        "total_runs": len(public_sessions),
        "total_km": round(sum(s["distance_km"] for s in public_sessions), 1),
        "current_ef": current_ef,
        "baseline_ef": baseline_ef,
        "ef_change_pct": ef_change_pct,
        "cruise_pace_band": cruise_band_label,
        "latest_cruise_hr": latest_cruise_hr,
        "baseline_cruise_hr": baseline_cruise_hr,
        "cruise_hr_delta": cruise_hr_delta,
        "avg_cadence_recent": round(sum(recent_cads) / len(recent_cads), 1) if recent_cads else None,
        "avg_decoupling_recent": round(sum(recent_decoups) / len(recent_decoups), 1) if recent_decoups else None,
    }

    return {
        "has_data": True,
        "summary": summary,
        "sessions": public_sessions,
        "monthly": monthly,
        "recurring_routes": recurring_routes,
    }


def get_running_evolution(conn, user_id: str, months: int = 6) -> dict:
    """
    Fetches running activities and records over the last `months` months and
    returns the full longitudinal running evolution report.
    """
    from api.services.analysis_service import fetch_user_preferences

    prefs = fetch_user_preferences(conn, user_id)
    run_hr_zones = resolve_hr_zones_for_sport(prefs, "running")
    since = datetime.now(timezone.utc) - timedelta(days=months * 30)

    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT activity_id, COALESCE(start_date_local, start_time) AS dt,
                       sport, total_distance, moving_time, total_elapsed_time,
                       total_ascent, avg_speed, avg_heart_rate, session_data
                FROM {DATABASE_SCHEMA}.activities
                WHERE user_id = %s
                  AND start_time >= %s
                  AND ignore_mmp = FALSE
                  AND COALESCE(moving_time, total_elapsed_time, 0) >= 900
                  AND COALESCE(total_distance, 0) >= 2000
                ORDER BY start_time ASC""",
            (user_id, since),
        )
        act_rows = cursor.fetchall()

    run_acts = []
    for r in act_rows:
        if not is_running_sport(r[2]):
            continue
        run_acts.append({
            "activity_id": r[0],
            "date": str(r[1])[:10] if r[1] else None,
            "sport": r[2],
            "total_distance": r[3],
            "moving_time": r[4],
            "total_elapsed_time": r[5],
            "total_ascent": r[6],
            "avg_speed": r[7],
            "avg_heart_rate": r[8],
            "session_data": r[9],
        })

    if not run_acts:
        return build_running_evolution_report([])

    act_ids = tuple(a["activity_id"] for a in run_acts)
    records_by_act: dict[int, list[dict]] = defaultdict(list)
    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT activity_id, speed, heart_rate, altitude, distance, cadence
                FROM {DATABASE_SCHEMA}.records
                WHERE user_id = %s AND activity_id IN %s
                ORDER BY activity_id, timestamp ASC""",
            (user_id, act_ids),
        )
        for r in cursor.fetchall():
            records_by_act[r[0]].append({
                "speed": r[1],
                "heart_rate": r[2],
                "altitude": r[3],
                "distance": r[4],
                "cadence": r[5],
            })

    analyses = [
        analyze_running_session(act, records_by_act.get(act["activity_id"], []), run_hr_zones)
        for act in run_acts
    ]
    return build_running_evolution_report(analyses)
