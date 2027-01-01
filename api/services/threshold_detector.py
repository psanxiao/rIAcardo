"""
Deterministic threshold change detector and suggestion lifecycle service.

Inspects recent cycling and running activities (records + MMP) to detect
meaningful changes in:
  - ftp (cycling power)
  - lthr (cycling / general LTHR)
  - run_lthr (running LTHR)
  - threshold_pace (running threshold pace in m/s)

Creates persisted PENDING suggestions in `public.threshold_suggestions`,
notifies the athlete via `notification_service`, and lets them apply
(updating preferences + recalculating contiguous zones) or dismiss with a
30-day cooldown.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from api.services.core_calculations import (
    DEFAULT_FTP,
    DEFAULT_LTHR,
    compute_hr_zones_from_lthr,
    compute_power_zones_from_ftp,
    is_running_sport,
)
from api.services.notification_service import create_notification
from api.services.settings_service import update_settings

DATABASE_SCHEMA = "public"

CYCLING_SPORTS = {
    "ride", "cycling", "virtualride", "road_biking", "gravel_cycling",
    "mountain_biking", "indoor_cycling", "virtual_ride", "e_bike_ride",
    "mountain_bike", "ciclismo",
}

DISMISS_COOLDOWN_DAYS = 30
VALID_METRICS = ("ftp", "lthr", "run_lthr", "threshold_pace")

METRIC_LABELS = {
    "ftp": "FTP",
    "lthr": "LTHR Ciclismo / General",
    "run_lthr": "LTHR Carrera",
    "threshold_pace": "Ritmo Umbral",
}


def is_cycling_sport(sport: str) -> bool:
    if not sport:
        return False
    s = str(sport).lower()
    return s in CYCLING_SPORTS or "cycl" in s or "bike" in s or "ride" in s


def format_pace_ms(speed_ms: Optional[float]) -> str:
    """Formats speed in m/s as 'M:SS/km'."""
    if not speed_ms or speed_ms <= 0:
        return "—"
    sec_per_km = 1000.0 / float(speed_ms)
    mins = int(sec_per_km // 60)
    secs = int(round(sec_per_km % 60))
    if secs == 60:
        mins += 1
        secs = 0
    return f"{mins}:{secs:02d}/km"


def format_metric_value(metric: str, value: Optional[float]) -> str:
    if value is None:
        return "—"
    if metric == "ftp":
        return f"{int(round(value))} W"
    if metric in ("lthr", "run_lthr"):
        return f"{int(round(value))} bpm"
    if metric == "threshold_pace":
        return format_pace_ms(value)
    return str(value)


def compute_gap_speed(speed_ms: float, grade: float) -> float:
    """
    Lightweight Grade Adjusted Pace speed (m/s).
    Uphill running increases metabolic cost (~3.2% per +1% grade);
    gentle downhill lowers cost slightly.
    """
    if speed_ms <= 0:
        return 0.0
    g = max(-0.15, min(0.15, float(grade)))
    if g >= 0:
        factor = 1.0 + 3.2 * g
    elif g >= -0.08:
        factor = 1.0 + 1.2 * g
    else:
        # Very steep descents become eccentrically costly again
        factor = 1.0 + 1.2 * (-0.08) + 0.5 * (g + 0.08)
    return speed_ms * max(0.75, factor)


def is_cadence_locked(hr_cad_pairs: list[tuple[float, float]]) -> bool:
    """
    Detects probable optical wrist-HR cadence lock: >=120 paired samples where
    >=65% of HR readings match running cadence (1x or 2x) within +/- 3 bpm.
    """
    valid = [(h, c) for h, c in hr_cad_pairs if h and c and h > 100 and c > 60]
    if len(valid) < 120:
        return False
    matches = 0
    for h, c in valid:
        cad_spm = c * 2.0 if c < 110 else c
        if abs(h - cad_spm) <= 3.0:
            matches += 1
    return (matches / len(valid)) >= 0.65


def best_rolling_minute_mean(
    minute_means: dict[int, float],
    window_min: int,
    min_coverage: float = 0.85,
) -> Optional[tuple[float, int]]:
    """
    Finds the highest average over any contiguous `window_min`-minute span
    (e.g., minutes [m, m + window_min - 1]) that has at least `min_coverage`
    populated minutes. Returns (best_mean, start_minute) or None.
    """
    if not minute_means or window_min <= 0:
        return None
    min_required = max(1, int(math.ceil(window_min * min_coverage)))
    keys = sorted(minute_means.keys())
    if len(keys) < min_required:
        return None

    start_min, end_min = keys[0], keys[-1]
    if end_min - start_min + 1 < min_required:
        return None

    best_val = None
    best_start = None
    running_sum = 0.0
    running_cnt = 0

    for m in range(start_min, end_min + 1):
        val = minute_means.get(m)
        if val is not None:
            running_sum += val
            running_cnt += 1

        out_m = m - window_min
        if out_m >= start_min:
            out_val = minute_means.get(out_m)
            if out_val is not None:
                running_sum -= out_val
                running_cnt -= 1

        if m >= start_min + window_min - 1 and running_cnt >= min_required:
            mean_val = running_sum / running_cnt
            if best_val is None or mean_val > best_val:
                best_val = mean_val
                best_start = m - window_min + 1

    if best_val is None:
        return None
    return best_val, best_start


def summarize_activity_streams(activity: dict, records: list[dict]) -> dict:
    """
    Extracts clean rolling-window peaks and steady-state efficiency metrics
    from a single activity and its second-by-second records.
    """
    sport = str(activity.get("sport") or "").lower()
    running = is_running_sport(sport)
    cycling = is_cycling_sport(sport)

    power_buckets: dict[int, list[float]] = defaultdict(list)
    hr_buckets: dict[int, list[float]] = defaultdict(list)
    gap_buckets: dict[int, list[float]] = defaultdict(list)
    hr_cad_pairs: list[tuple[float, float]] = []
    steady_gap_speeds: list[float] = []
    steady_hrs: list[float] = []

    t0: Optional[datetime] = None
    prev_alt: Optional[float] = None
    prev_dist: Optional[float] = None

    for rec in records:
        ts = rec.get("timestamp")
        if ts is None:
            continue
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except ValueError:
                continue
        if t0 is None:
            t0 = ts
        elapsed_sec = (ts - t0).total_seconds()
        if elapsed_sec < 0:
            continue
        m_idx = int(elapsed_sec // 60)

        hr = rec.get("heart_rate")
        pwr = rec.get("power")
        spd = rec.get("speed")
        alt = rec.get("altitude")
        dist = rec.get("distance")
        cad = rec.get("cadence")

        valid_hr = hr is not None and 70 <= float(hr) <= 215
        if valid_hr:
            hr_buckets[m_idx].append(float(hr))
            if running and cad is not None and float(cad) > 0:
                hr_cad_pairs.append((float(hr), float(cad)))

        if cycling and pwr is not None and 0 <= float(pwr) <= 2000:
            power_buckets[m_idx].append(float(pwr))

        if running and spd is not None and float(spd) >= 1.5:
            spd_f = float(spd)
            grade = 0.0
            if (
                alt is not None and prev_alt is not None
                and dist is not None and prev_dist is not None
            ):
                d_dist = float(dist) - prev_dist
                if d_dist >= 2.0:
                    grade = (float(alt) - prev_alt) / d_dist
            gap_spd = compute_gap_speed(spd_f, grade)
            gap_buckets[m_idx].append(gap_spd)
            if valid_hr and spd_f >= 1.8 and float(hr) >= 100:
                steady_gap_speeds.append(gap_spd)
                steady_hrs.append(float(hr))

        if alt is not None:
            prev_alt = float(alt)
        if dist is not None:
            prev_dist = float(dist)

    cadence_locked = running and is_cadence_locked(hr_cad_pairs)

    hr_means = {m: sum(vs) / len(vs) for m, vs in hr_buckets.items() if vs}
    pwr_means = {m: sum(vs) / len(vs) for m, vs in power_buckets.items() if vs}
    gap_means = {m: sum(vs) / len(vs) for m, vs in gap_buckets.items() if vs}

    best_20m_hr_res = None if cadence_locked else best_rolling_minute_mean(hr_means, 20)
    best_30m_hr_res = None if cadence_locked else best_rolling_minute_mean(hr_means, 30)

    best_20m_pwr_res = best_rolling_minute_mean(pwr_means, 20)
    best_60m_pwr_res = best_rolling_minute_mean(pwr_means, 60)

    # Also check pre-computed mmp_data for cycling power
    mmp = activity.get("mmp_data")
    if isinstance(mmp, str):
        try:
            mmp = json.loads(mmp)
        except Exception:
            mmp = None
    mmp_20m = None
    mmp_60m = None
    if isinstance(mmp, dict):
        for key in ("1200", 1200):
            if mmp.get(key):
                try:
                    mmp_20m = float(mmp[key])
                except (TypeError, ValueError):
                    pass
        for key in ("3600", 3600):
            if mmp.get(key):
                try:
                    mmp_60m = float(mmp[key])
                except (TypeError, ValueError):
                    pass

    best_20m_power = max(
        [v for v in (best_20m_pwr_res[0] if best_20m_pwr_res else None, mmp_20m) if v is not None],
        default=None,
    )
    best_60m_power = max(
        [v for v in (best_60m_pwr_res[0] if best_60m_pwr_res else None, mmp_60m) if v is not None],
        default=None,
    )

    def _gap_window(win_min: int) -> Optional[dict]:
        res = best_rolling_minute_mean(gap_means, win_min)
        if not res:
            return None
        gap_val, w_start = res
        w_hrs = [hr_means[m] for m in range(w_start, w_start + win_min) if m in hr_means]
        avg_w_hr = (sum(w_hrs) / len(w_hrs)) if (w_hrs and not cadence_locked) else None
        return {"gap_ms": gap_val, "avg_hr": avg_w_hr}

    steady_ef = None
    if (
        running
        and not cadence_locked
        and len(steady_gap_speeds) >= 600  # >= ~10 min of steady moving samples
        and sum(steady_hrs) > 0
    ):
        avg_gap = sum(steady_gap_speeds) / len(steady_gap_speeds)
        avg_h = sum(steady_hrs) / len(steady_hrs)
        if avg_h >= 100:
            steady_ef = (avg_gap * 60.0) / avg_h

    return {
        "activity_id": activity.get("activity_id"),
        "date": activity.get("date"),
        "name": activity.get("name") or "",
        "sport": sport,
        "duration_sec": float(activity.get("duration_sec") or 0),
        "avg_hr": None if cadence_locked else (
            float(activity["avg_hr"]) if activity.get("avg_hr") else (
                (sum(hr_means.values()) / len(hr_means)) if hr_means else None
            )
        ),
        "cadence_locked": cadence_locked,
        "best_20m_power": best_20m_power,
        "best_60m_power": best_60m_power,
        "best_20m_hr": best_20m_hr_res[0] if best_20m_hr_res else None,
        "best_30m_hr": best_30m_hr_res[0] if best_30m_hr_res else None,
        "best_30m_gap": _gap_window(30) if running else None,
        "best_45m_gap": _gap_window(45) if running else None,
        "best_60m_gap": _gap_window(60) if running else None,
        "steady_ef": steady_ef,
    }


def detect_ftp_suggestion(
    cycling_summaries: list[dict],
    current_ftp: Optional[float],
) -> Optional[dict]:
    """
    Detects an upward FTP change when 20-min power * 0.95 or 60-min power
    exceeds current FTP by >= 3% (and >= 6 W).
    """
    if not cycling_summaries:
        return None
    cur = float(current_ftp or 0)
    best_est = 0.0
    best_src = None
    best_detail = ""

    for s in cycling_summaries:
        if s.get("best_60m_power") and s["best_60m_power"] > best_est:
            best_est = s["best_60m_power"]
            best_src = s
            best_detail = f"60 min a {round(s['best_60m_power'])} W"
        if s.get("best_20m_power"):
            est20 = s["best_20m_power"] * 0.95
            if est20 > best_est:
                best_est = est20
                best_src = s
                best_detail = f"20 min a {round(s['best_20m_power'])} W (×0,95)"

    if not best_src or best_est <= 0:
        return None

    suggested = float(round(best_est))
    if cur > 0:
        if suggested < cur * 1.03 or (suggested - cur) < 6:
            return None

    dt = best_src.get("date") or "reciente"
    reason = (
        f"En tu salida del {dt} sostuviste {best_detail}, lo que estima un FTP "
        f"de ~{int(suggested)} W"
        + (f" (actual: {int(round(cur))} W)." if cur > 0 else ".")
    )
    return {
        "metric": "ftp",
        "current_value": cur if cur > 0 else None,
        "suggested_value": suggested,
        "confidence": "high",
        "reason": reason,
        "source_activity_id": best_src.get("activity_id"),
    }


def detect_lthr_suggestion(
    sport_summaries: list[dict],
    current_lthr: Optional[float],
    metric: str,
    fallback_lthr: Optional[float] = None,
) -> Optional[dict]:
    """
    Detects LTHR change for cycling (`lthr`) or running (`run_lthr`).
    Uses best 30-min HR (*0.98) or 20-min HR (*0.96).
    Also flags incoherence when >=2 long (>=40m) activities average above configured LTHR.
    """
    valid = [s for s in sport_summaries if not s.get("cadence_locked")]
    if not valid:
        return None

    effective_current = float(current_lthr) if current_lthr and float(current_lthr) > 0 else (
        float(fallback_lthr) if fallback_lthr and float(fallback_lthr) > 0 else 0.0
    )

    best_est = 0.0
    best_src = None
    best_detail = ""

    for s in valid:
        if s.get("best_30m_hr"):
            # 30-min peak HR in a hard effort is ~102% of 60-min LTHR
            est30 = s["best_30m_hr"] * 0.98
            if est30 > best_est:
                best_est = est30
                best_src = s
                best_detail = f"30 min continuos a {round(s['best_30m_hr'])} ppm"
        if s.get("best_20m_hr"):
            est20 = s["best_20m_hr"] * 0.96
            if est20 > best_est:
                best_est = est20
                best_src = s
                best_detail = f"20 min continuos a {round(s['best_20m_hr'])} ppm"

    # Secondary check: multiple long sessions averaging above configured LTHR
    over_lthr_long = [
        s for s in valid
        if s.get("duration_sec", 0) >= 2400
        and s.get("avg_hr") is not None
        and effective_current > 0
        and s["avg_hr"] >= effective_current + 3
    ]

    if not best_src or best_est <= 0:
        return None

    suggested = float(round(best_est))
    # Cap within realistic physiological range
    if suggested < 120 or suggested > 205:
        return None

    min_delta = 5.0 if (metric == "run_lthr" and not current_lthr) else 4.0
    if effective_current > 0 and (suggested - effective_current) < min_delta:
        return None

    sport_label = "carrera a pie" if metric == "run_lthr" else "ciclismo"
    dt = best_src.get("date") or "reciente"
    extra = ""
    if len(over_lthr_long) >= 2:
        extra = (
            f" Además, {len(over_lthr_long)} sesiones de >40 min superaron "
            f"tu LTHR actual ({int(round(effective_current))} ppm) de media."
        )
    if metric == "run_lthr" and not current_lthr:
        reason = (
            f"En {sport_label} alcanzaste {best_detail} el {dt}, apuntando a un LTHR "
            f"específico de ~{int(suggested)} ppm frente a tu umbral general de "
            f"{int(round(effective_current))} ppm.{extra}"
        )
    else:
        reason = (
            f"En {sport_label} sostuviste {best_detail} el {dt}, lo que sitúa tu LTHR "
            f"cerca de {int(suggested)} ppm"
            + (f" (actual: {int(round(effective_current))} ppm)." if effective_current > 0 else ".")
            + extra
        )

    return {
        "metric": metric,
        "current_value": float(current_lthr) if current_lthr else (effective_current if effective_current > 0 else None),
        "suggested_value": suggested,
        "confidence": "high",
        "reason": reason,
        "source_activity_id": best_src.get("activity_id"),
    }


def detect_threshold_pace_suggestion(
    run_summaries: list[dict],
    current_tp_ms: Optional[float],
    effective_run_lthr: float,
    now: Optional[datetime] = None,
) -> Optional[dict]:
    """
    Detects running threshold pace changes using:
      1. Direct (high confidence): best 30/45/60-min GAP speed sustained at >= 94% LTHR.
      2. Indirect (medium confidence): median steady-state EF of recent runs projected
         to `effective_run_lthr` (*0.96 conservative factor).
    Triggers when estimated pace differs from current by >= 6 s/km (and >= 3%).
    """
    if not run_summaries:
        return None
    cur_ms = float(current_tp_ms or 0)
    cur_sec = (1000.0 / cur_ms) if cur_ms > 0 else None
    hr_floor = max(120.0, float(effective_run_lthr or DEFAULT_LTHR) * 0.94)

    # 1. Direct high-intensity GAP effort
    best_direct_ms = 0.0
    best_direct_src = None
    best_direct_desc = ""

    for s in run_summaries:
        for win_key, win_label, factor in (
            ("best_60m_gap", "60 min", 1.00),
            ("best_45m_gap", "45 min", 0.99),
            ("best_30m_gap", "30 min", 0.975),
        ):
            w = s.get(win_key)
            if not w or not w.get("gap_ms"):
                continue
            w_hr = w.get("avg_hr")
            # Require genuinely hard HR so easy runs aren't misread as threshold tests
            if w_hr is None or w_hr < hr_floor:
                continue
            est_ms = w["gap_ms"] * factor
            if est_ms > best_direct_ms:
                best_direct_ms = est_ms
                best_direct_src = s
                best_direct_desc = (
                    f"{win_label} a {format_pace_ms(w['gap_ms'])} (GAP) con {round(w_hr)} ppm"
                )

    def _is_meaningful(est_ms: float) -> bool:
        if est_ms < 2.0 or est_ms > 6.5:  # 8:20/km .. 2:34/km sanity bounds
            return False
        if cur_ms <= 0:
            return True
        est_sec = 1000.0 / est_ms
        # Only suggest faster pace automatically (avoid false drops during base/easy phases)
        diff_sec = cur_sec - est_sec
        return diff_sec >= 6.0 and (est_ms / cur_ms) >= 1.03

    if best_direct_src and _is_meaningful(best_direct_ms):
        suggested_ms = round(best_direct_ms, 4)
        dt = best_direct_src.get("date") or "reciente"
        reason = (
            f"El {dt} mantuviste {best_direct_desc}, lo que sitúa tu ritmo umbral "
            f"en torno a {format_pace_ms(suggested_ms)}"
            + (f" (actual: {format_pace_ms(cur_ms)})." if cur_ms > 0 else ".")
        )
        return {
            "metric": "threshold_pace",
            "current_value": cur_ms if cur_ms > 0 else None,
            "suggested_value": suggested_ms,
            "confidence": "high",
            "reason": reason,
            "source_activity_id": best_direct_src.get("activity_id"),
        }

    # 2. Indirect: steady-state EF projection over recent runs (last 45 days, >= 4 runs)
    ref_date = (now or datetime.now(timezone.utc)).date()
    cutoff_date = ref_date - timedelta(days=45)
    recent_efs = []
    for s in sorted(run_summaries, key=lambda x: str(x.get("date") or ""), reverse=True):
        if s.get("steady_ef") is None or s.get("duration_sec", 0) < 1500:
            continue
        dt_str = str(s.get("date") or "")[:10]
        try:
            d = datetime.strptime(dt_str, "%Y-%m-%d").date()
            if d < cutoff_date:
                continue
        except ValueError:
            pass
        recent_efs.append(s)
        if len(recent_efs) >= 6:
            break

    if len(recent_efs) >= 4 and effective_run_lthr and effective_run_lthr > 120:
        ef_vals = sorted(s["steady_ef"] for s in recent_efs)
        mid = len(ef_vals) // 2
        median_ef = ef_vals[mid] if len(ef_vals) % 2 == 1 else (ef_vals[mid - 1] + ef_vals[mid]) / 2.0
        est_ms = (median_ef * float(effective_run_lthr) * 0.96) / 60.0
        if _is_meaningful(est_ms):
            suggested_ms = round(est_ms, 4)
            reason = (
                f"En tus últimos {len(recent_efs)} rodajes tu eficiencia aeróbica media "
                f"(EF {median_ef:.2f} m/latido) proyecta un ritmo umbral de ~{format_pace_ms(suggested_ms)} "
                f"para un LTHR de {int(round(effective_run_lthr))} ppm"
                + (f" (actual: {format_pace_ms(cur_ms)})." if cur_ms > 0 else ".")
            )
            return {
                "metric": "threshold_pace",
                "current_value": cur_ms if cur_ms > 0 else None,
                "suggested_value": suggested_ms,
                "confidence": "medium",
                "reason": reason,
                "source_activity_id": recent_efs[0].get("activity_id"),
            }

    return None


def _is_similar_value(metric: str, v1: float, v2: float) -> bool:
    if metric == "ftp":
        return abs(v1 - v2) <= max(4.0, v1 * 0.02)
    if metric in ("lthr", "run_lthr"):
        return abs(v1 - v2) <= 2.0
    if metric == "threshold_pace":
        if v1 <= 0 or v2 <= 0:
            return False
        return abs((1000.0 / v1) - (1000.0 / v2)) <= 3.0
    return abs(v1 - v2) <= 1e-6


def _is_meaningfully_stronger(metric: str, new_val: float, dismissed_val: float) -> bool:
    if metric == "ftp":
        return new_val >= dismissed_val * 1.03 and (new_val - dismissed_val) >= 5.0
    if metric in ("lthr", "run_lthr"):
        return (new_val - dismissed_val) >= 3.0
    if metric == "threshold_pace":
        if new_val <= 0 or dismissed_val <= 0:
            return False
        return ((1000.0 / dismissed_val) - (1000.0 / new_val)) >= 5.0
    return False


def _row_to_suggestion(row) -> dict:
    metric = row[1]
    cur = row[2]
    sug = row[3]
    return {
        "id": row[0],
        "metric": metric,
        "metric_label": METRIC_LABELS.get(metric, metric),
        "current_value": cur,
        "suggested_value": sug,
        "current_display": format_metric_value(metric, cur),
        "suggested_display": format_metric_value(metric, sug),
        "confidence": row[4],
        "reason": row[5],
        "source_activity_id": row[6],
        "status": row[7],
        "created_at": str(row[8]) if row[8] else None,
        "resolved_at": str(row[9]) if row[9] else None,
    }


def list_threshold_suggestions(conn, user_id: str, status: str = "PENDING") -> list[dict]:
    """Returns threshold suggestions for a user filtered by status (default PENDING)."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT id, metric, current_value, suggested_value, confidence,
                       reason, source_activity_id, status, created_at, resolved_at
                FROM {DATABASE_SCHEMA}.threshold_suggestions
                WHERE user_id = %s AND status = %s
                ORDER BY created_at DESC""",
            (user_id, status),
        )
        return [_row_to_suggestion(r) for r in cursor.fetchall()]


def evaluate_threshold_suggestions(
    conn,
    user_id: str,
    notify: bool = True,
    lookback_days: int = 90,
) -> list[dict]:
    """
    Runs deterministic threshold detection over the athlete's recent activities,
    persists new/updated PENDING suggestions (respecting cooldowns), expires
    suggestions already satisfied by manual edits, and optionally creates a
    single consolidated in-app notification.
    """
    from api.services.analysis_service import fetch_user_preferences

    prefs = fetch_user_preferences(conn, user_id)
    since = datetime.now(timezone.utc) - timedelta(days=lookback_days)

    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT activity_id, start_time, sport, total_elapsed_time,
                       avg_heart_rate, mmp_data, session_data
                FROM {DATABASE_SCHEMA}.activities
                WHERE user_id = %s
                  AND start_time >= %s
                  AND ignore_mmp = FALSE
                  AND total_elapsed_time >= 1200
                ORDER BY start_time DESC""",
            (user_id, since),
        )
        act_rows = cursor.fetchall()

    activities = []
    for r in act_rows:
        sport = (r[2] or "").lower()
        if not (is_cycling_sport(sport) or is_running_sport(sport)):
            continue
        raw = r[6]
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                raw = {}
        name = (raw or {}).get("name") or (raw or {}).get("activityName") or sport
        activities.append({
            "activity_id": r[0],
            "date": str(r[1])[:10] if r[1] else None,
            "sport": sport,
            "duration_sec": r[3] or 0,
            "avg_hr": r[4],
            "mmp_data": r[5],
            "name": name,
        })

    if not activities:
        return list_threshold_suggestions(conn, user_id, status="PENDING")

    act_ids = tuple(a["activity_id"] for a in activities)
    records_by_act: dict[int, list[dict]] = defaultdict(list)
    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT activity_id, timestamp, heart_rate, power, speed, altitude, distance, cadence
                FROM {DATABASE_SCHEMA}.records
                WHERE user_id = %s AND activity_id IN %s
                ORDER BY activity_id, timestamp ASC""",
            (user_id, act_ids),
        )
        for r in cursor.fetchall():
            records_by_act[r[0]].append({
                "timestamp": r[1],
                "heart_rate": r[2],
                "power": r[3],
                "speed": r[4],
                "altitude": r[5],
                "distance": r[6],
                "cadence": r[7],
            })

    cycling_summaries = []
    running_summaries = []
    for act in activities:
        summary = summarize_activity_streams(act, records_by_act.get(act["activity_id"], []))
        if is_running_sport(act["sport"]):
            running_summaries.append(summary)
        elif is_cycling_sport(act["sport"]):
            cycling_summaries.append(summary)

    candidates: list[dict] = []

    ftp_sug = detect_ftp_suggestion(cycling_summaries, prefs.get("ftp"))
    if ftp_sug:
        candidates.append(ftp_sug)

    bike_lthr_sug = detect_lthr_suggestion(cycling_summaries, prefs.get("lthr"), metric="lthr")
    if bike_lthr_sug:
        candidates.append(bike_lthr_sug)

    run_lthr_sug = detect_lthr_suggestion(
        running_summaries,
        prefs.get("run_lthr"),
        metric="run_lthr",
        fallback_lthr=prefs.get("lthr") or DEFAULT_LTHR,
    )
    if run_lthr_sug:
        candidates.append(run_lthr_sug)

    effective_run_lthr = (
        run_lthr_sug["suggested_value"]
        if run_lthr_sug
        else float(prefs.get("run_lthr") or prefs.get("lthr") or DEFAULT_LTHR)
    )
    pace_sug = detect_threshold_pace_suggestion(
        running_summaries,
        prefs.get("threshold_pace"),
        effective_run_lthr=effective_run_lthr,
    )
    if pace_sug:
        candidates.append(pace_sug)

    # Auto-resolve stale PENDING suggestions if current prefs already match/exceed them
    candidate_by_metric = {c["metric"]: c for c in candidates}
    existing_pending = list_threshold_suggestions(conn, user_id, status="PENDING")
    pending_by_metric = {p["metric"]: p for p in existing_pending}

    with conn.cursor() as cursor:
        for metric, pending in list(pending_by_metric.items()):
            cur_pref = prefs.get(metric)
            if cur_pref is not None:
                try:
                    cur_f = float(cur_pref)
                    if cur_f >= float(pending["suggested_value"]) or _is_similar_value(metric, cur_f, float(pending["suggested_value"])):
                        cursor.execute(
                            f"UPDATE {DATABASE_SCHEMA}.threshold_suggestions SET status = 'ACCEPTED', resolved_at = NOW() WHERE id = %s",
                            (pending["id"],),
                        )
                        del pending_by_metric[metric]
                except (TypeError, ValueError):
                    pass

        # Fetch recent dismissed suggestions for cooldown filtering
        cooldown_cutoff = datetime.now(timezone.utc) - timedelta(days=DISMISS_COOLDOWN_DAYS)
        cursor.execute(
            f"""SELECT metric, suggested_value
                FROM {DATABASE_SCHEMA}.threshold_suggestions
                WHERE user_id = %s AND status = 'DISMISSED' AND resolved_at >= %s
                ORDER BY resolved_at DESC""",
            (user_id, cooldown_cutoff),
        )
        dismissed_by_metric: dict[str, float] = {}
        for m, val in cursor.fetchall():
            if m not in dismissed_by_metric and val is not None:
                dismissed_by_metric[m] = float(val)

        newly_created: list[dict] = []
        for metric, cand in candidate_by_metric.items():
            # Cooldown check
            if metric in dismissed_by_metric:
                if not _is_meaningfully_stronger(metric, cand["suggested_value"], dismissed_by_metric[metric]):
                    continue

            existing = pending_by_metric.get(metric)
            if existing:
                if _is_similar_value(metric, float(existing["suggested_value"]), cand["suggested_value"]):
                    # Keep existing without re-notifying
                    continue
                # Supersede with updated estimate
                cursor.execute(
                    f"""UPDATE {DATABASE_SCHEMA}.threshold_suggestions
                        SET current_value = %s, suggested_value = %s, confidence = %s,
                            reason = %s, source_activity_id = %s, created_at = NOW()
                        WHERE id = %s""",
                    (
                        cand["current_value"],
                        cand["suggested_value"],
                        cand["confidence"],
                        cand["reason"],
                        cand["source_activity_id"],
                        existing["id"],
                    ),
                )
                newly_created.append(cand)
            else:
                cursor.execute(
                    f"""INSERT INTO {DATABASE_SCHEMA}.threshold_suggestions
                        (user_id, metric, current_value, suggested_value, confidence, reason, source_activity_id, status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, 'PENDING')""",
                    (
                        user_id,
                        cand["metric"],
                        cand["current_value"],
                        cand["suggested_value"],
                        cand["confidence"],
                        cand["reason"],
                        cand["source_activity_id"],
                    ),
                )
                newly_created.append(cand)

    conn.commit()

    if notify and newly_created:
        parts = [
            f"{METRIC_LABELS.get(c['metric'], c['metric'])}: {format_metric_value(c['metric'], c['suggested_value'])}"
            for c in newly_created
        ]
        title = "Posible cambio de umbrales detectado"
        message = (
            "Tus últimos entrenos sugieren actualizar: "
            + ", ".join(parts)
            + ". Revísalo en la pestaña Atleta."
        )
        try:
            create_notification(
                conn,
                user_id,
                title=title,
                message=message,
                type_="threshold",
                link="/atleta",
            )
        except Exception as e:
            print(f"[THRESHOLDS] Failed to create notification for {user_id}: {e}")

    return list_threshold_suggestions(conn, user_id, status="PENDING")


def accept_threshold_suggestion(
    conn,
    user_id: str,
    suggestion_id: int,
    recalc_zones: bool = True,
) -> Optional[dict]:
    """
    Applies a PENDING threshold suggestion to `user_preferences`, optionally
    recalculating contiguous zones for that sport, and marks it ACCEPTED.
    Returns None if not found or not PENDING.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT id, metric, current_value, suggested_value, confidence,
                       reason, source_activity_id, status, created_at, resolved_at
                FROM {DATABASE_SCHEMA}.threshold_suggestions
                WHERE id = %s AND user_id = %s AND status = 'PENDING'""",
            (suggestion_id, user_id),
        )
        row = cursor.fetchone()
    if not row:
        return None

    suggestion = _row_to_suggestion(row)
    metric = suggestion["metric"]
    val = float(suggestion["suggested_value"])

    updates: dict[str, Any] = {}
    if metric == "ftp":
        ftp_int = int(round(val))
        updates["ftp"] = ftp_int
        if recalc_zones:
            updates["power_zones"] = compute_power_zones_from_ftp(ftp_int)
    elif metric == "lthr":
        lthr_int = int(round(val))
        updates["lthr"] = lthr_int
        if recalc_zones:
            updates["hr_zones"] = compute_hr_zones_from_lthr(lthr_int, is_running=False)
    elif metric == "run_lthr":
        run_lthr_int = int(round(val))
        updates["run_lthr"] = run_lthr_int
        if recalc_zones:
            updates["run_hr_zones"] = compute_hr_zones_from_lthr(run_lthr_int, is_running=True)
    elif metric == "threshold_pace":
        updates["threshold_pace"] = round(val, 6)

    update_settings(conn, user_id, updates)

    with conn.cursor() as cursor:
        cursor.execute(
            f"""UPDATE {DATABASE_SCHEMA}.threshold_suggestions
                SET status = 'ACCEPTED', resolved_at = NOW()
                WHERE id = %s AND user_id = %s""",
            (suggestion_id, user_id),
        )
    conn.commit()

    suggestion["status"] = "ACCEPTED"
    return {"status": "ok", "suggestion": suggestion, "applied_updates": updates}


def dismiss_threshold_suggestion(conn, user_id: str, suggestion_id: int) -> bool:
    """Marks a PENDING threshold suggestion as DISMISSED (starts 30-day cooldown)."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"""UPDATE {DATABASE_SCHEMA}.threshold_suggestions
                SET status = 'DISMISSED', resolved_at = NOW()
                WHERE id = %s AND user_id = %s AND status = 'PENDING'""",
            (suggestion_id, user_id),
        )
        updated = cursor.rowcount
    conn.commit()
    return updated > 0
