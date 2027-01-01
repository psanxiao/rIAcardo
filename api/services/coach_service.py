import os
import json
import re
import asyncio
import numpy as np
import httpx
from datetime import datetime
from dotenv import load_dotenv

from api.dependencies.database import get_db_connection
from api.services.analysis_service import fetch_user_preferences, get_training_load, get_activity_detail, get_comprehensive_report_data
from api.services.core_calculations import resolve_lthr_for_sport
from api.services.calendar_service import sync_plan_to_calendar
from api.services.workout_structure import is_garmin_supported_sport, normalize_workout_structure
from api.services.garmin_workout_service import (
    cleanup_garmin_workouts,
    get_authenticated_garmin_client,
    is_garmin_workouts_sync_enabled,
    sync_plan_to_garmin,
)

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_FALLBACK_MODELS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
PROMPTS_DIR = "prompts"
COACH_PERSONA_PROMPT = f"{PROMPTS_DIR}/coach_persona.md"
COACH_WEEKLY_PERSONA_PROMPT = f"{PROMPTS_DIR}/coach_weekly_persona.md"
GLOBAL_REPORT_PROMPT = f"{PROMPTS_DIR}/global_report.md"
ACTIVITY_CYCLING_PROMPT = f"{PROMPTS_DIR}/activity_cycling.md"
ACTIVITY_RUNNING_PROMPT = f"{PROMPTS_DIR}/activity_running.md"
ACTIVITY_STRENGTH_PROMPT = f"{PROMPTS_DIR}/activity_strength.md"
PERIOD_ANALYSIS_PROMPT = f"{PROMPTS_DIR}/period_analysis.md"
DATABASE_SCHEMA = "public"

_SPANISH_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

_REDUNDANT_ENRICHED_KEYS = {
    "avg_cadence_rpm",
    "run_cadence_spm",
    "max_run_cadence_spm",
    "stride_length_m",
    "steps",
    "calories",
    "device_normalized_power_w",
    "device_intensity_factor",
    "device_tss",
    "device_ftp_w",
    "device_lthr",
    "device_lt_pace_ms",
    "activity_training_load",
}


def _load_coach_persona() -> str:
    """Loads the coach persona/skill instructions for single-activity analysis."""
    try:
        with open(COACH_PERSONA_PROMPT, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if content:
                return content
    except Exception:
        pass
    return (
        "Eres rIAcardo, entrenador de alto rendimiento en ciclismo y carrera. "
        "Tu estilo es técnico-analítico, conciso, directo y sin relleno. "
        "Habla siempre en español de España."
    )


def _load_weekly_coach_persona() -> str:
    """Loads the weekly coach persona instructions for global report generation."""
    try:
        with open(COACH_WEEKLY_PERSONA_PROMPT, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if content:
                return content
    except Exception:
        pass
    return (
        "Eres rIAcardo, entrenador personal de ciclismo, carrera y fuerza. "
        "Habla siempre de tú en español de España, con criterio técnico, directo y sin relleno."
    )


def _compact_zones(zones: dict | None) -> dict | None:
    """Keeps only zones with actual time/percentage (rounded) to avoid prompt noise."""
    if not isinstance(zones, dict):
        return None
    out = {}
    for z, vals in zones.items():
        if isinstance(vals, dict):
            pct = round(float(vals.get("pct", 0) or 0))
            mins = round(float(vals.get("min", 0) or 0))
            if pct > 0 or mins > 0:
                out[z] = {"min": mins, "pct": pct}
    return out or None


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _gap_effort_factor(grade: float) -> float:
    g = max(-0.35, min(0.35, grade))
    if g >= 0:
        return 1.0 + 3.3 * g + 15.0 * g * g
    return 1.0 + 1.6 * g + 11.5 * g * g


def _compute_running_gap_and_splits(records: list, base_pace_sec: float | None = None) -> tuple[str | None, list]:
    """
    Computes Grade Adjusted Pace (GAP) and per-km splits (with elevation diff)
    from activity records, correcting barometric drift on closed loops.
    """
    if not records:
        return None, []
    pts = [
        r for r in records
        if r.get("distance") is not None and r.get("altitude") is not None and r.get("time") is not None
    ]
    if len(pts) < 2:
        return None, []

    alts_raw = [float(r["altitude"]) for r in pts]
    total_d = float(pts[-1]["distance"]) - float(pts[0]["distance"])
    if total_d <= 0:
        return None, []

    gps_pts = [r for r in pts if r.get("lat") is not None and r.get("lng") is not None]
    if len(gps_pts) >= 2 and total_d > 500:
        loop_dist = _haversine_m(
            float(gps_pts[0]["lat"]), float(gps_pts[0]["lng"]),
            float(gps_pts[-1]["lat"]), float(gps_pts[-1]["lng"]),
        )
        if loop_dist < 250:
            drift = alts_raw[-1] - alts_raw[0]
            d0 = float(pts[0]["distance"])
            alts_raw = [a - drift * ((float(pts[idx]["distance"]) - d0) / total_d) for idx, a in enumerate(alts_raw)]

    n = len(alts_raw)
    alts = [sum(alts_raw[max(0, i - 12):min(n, i + 13)]) / len(alts_raw[max(0, i - 12):min(n, i + 13)]) for i in range(n)]

    times = []
    for r in pts:
        try:
            times.append(datetime.fromisoformat(str(r["time"]).replace(" ", "T")).timestamp())
        except Exception:
            return None, []

    k = 10
    eq_m, tot_m, mov_s = 0.0, 0.0, 0.0
    for i in range(n - 1):
        seg = float(pts[i + 1]["distance"]) - float(pts[i]["distance"])
        dt = times[i + 1] - times[i]
        if seg <= 0 or dt <= 0 or dt > 10:
            continue
        h, j = max(0, i - k), min(n - 1, i + k)
        run_m = float(pts[j]["distance"]) - float(pts[h]["distance"])
        grade = (alts[j] - alts[h]) / run_m if run_m >= 5 else 0.0
        eq_m += seg * _gap_effort_factor(grade)
        tot_m += seg
        mov_s += dt

    gap_str = None
    if eq_m > 0 and tot_m > 0 and mov_s > 0:
        effort_ratio = eq_m / tot_m
        ref_pace = base_pace_sec if base_pace_sec and base_pace_sec > 0 else (mov_s / (tot_m / 1000.0))
        gap_sec = ref_pace / effort_ratio
        gap_str = f"{int(gap_sec // 60)}:{int(gap_sec % 60):02d}"

    # Build per-km splits with moving pace (excluding pauses), HR and net elevation difference
    has_speed_stream = any(r.get("speed") is not None and float(r.get("speed") or 0) > 0 for r in pts)
    splits = []
    origin = float(pts[0]["distance"])
    seg_start_idx = 0
    boundary = origin + 1000.0
    split_m = 0.0
    split_s = 0.0
    hrs = []
    prev_idx = 0

    def push_split(end_idx: int, meters: float, sec: float):
        if meters < 200 or sec <= 0:
            return
        pace_s = sec / (meters / 1000.0)
        avg_hr_val = round(sum(hrs) / len(hrs)) if hrs else None
        elev_diff = round(alts[end_idx] - alts[seg_start_idx])
        splits.append({
            "lap": len(splits) + 1,
            "distance_km": round(meters / 1000.0, 2),
            "avg_pace": f"{int(pace_s // 60)}:{int(pace_s % 60):02d}",
            "avg_hr": avg_hr_val,
            "elev_diff_m": elev_diff,
        })

    for idx in range(1, n):
        r = pts[idx]
        prev_d = float(pts[prev_idx]["distance"])
        curr_d = float(r["distance"])
        if curr_d < prev_d:
            continue

        dt = times[idx] - times[prev_idx]
        seg = curr_d - prev_d
        step_speed_ms = (seg / dt) if dt > 0 else 0.0
        dev_ok = (not has_speed_stream) or r.get("speed") is None or float(r["speed"]) >= 3.6
        is_moving = (
            0 < dt <= 10
            and seg > 0
            and 1.0 <= step_speed_ms <= 12.0
            and dev_ok
        )

        if curr_d < boundary:
            if is_moving:
                split_m += seg
                split_s += dt
                if r.get("hr"):
                    hrs.append(float(r["hr"]))
        else:
            if is_moving:
                before_m = max(0.0, boundary - prev_d)
                ratio = min(1.0, before_m / seg) if seg > 0 else 1.0
                split_m += before_m
                split_s += dt * ratio
                if r.get("hr"):
                    hrs.append(float(r["hr"]))
                push_split(idx, split_m, split_s)

                after_m = max(0.0, curr_d - boundary)
                split_m = after_m
                split_s = dt * (1.0 - ratio)
                hrs = [float(r["hr"])] if r.get("hr") else []
            else:
                push_split(idx, split_m, split_s)
                split_m = 0.0
                split_s = 0.0
                hrs = []
            seg_start_idx = idx
            while boundary <= curr_d:
                boundary += 1000.0

        prev_idx = idx

    if split_m >= 200:
        push_split(n - 1, split_m, split_s)

    return gap_str, splits[:20]


def _get_planned_workout_for_date(conn, user_id: str, start_time) -> dict | None:
    """Fetches the planned workout for the activity date, if any."""
    if not start_time:
        return None
    date_str = str(start_time)[:10]
    if len(date_str) != 10:
        return None
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"SELECT title, description, workout_type, duration_min, tss_planned "
                f"FROM {DATABASE_SCHEMA}.planned_workouts WHERE user_id = %s AND date = %s LIMIT 1",
                (user_id, date_str),
            )
            row = cursor.fetchone()
            if isinstance(row, (tuple, list)) and len(row) >= 5 and isinstance(row[0], str):
                return {
                    "title": row[0],
                    "description": row[1] or "",
                    "type": row[2] or "",
                    "duration_min": row[3] or 0,
                    "tss_planned": round(float(row[4] or 0), 0),
                }
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    return None


def _prune_empty(value):
    """Recursively drops None and empty dict/list/array values to keep prompts compact."""
    if isinstance(value, np.ndarray):
        value = value.tolist()
    elif isinstance(value, np.generic):
        return value.item()

    if isinstance(value, dict):
        cleaned = {k: _prune_empty(v) for k, v in value.items()}
        return {
            k: v for k, v in cleaned.items()
            if v is not None and not (isinstance(v, (dict, list)) and len(v) == 0)
        }
    if isinstance(value, list):
        cleaned = [_prune_empty(v) for v in value]
        return [
            v for v in cleaned
            if v is not None and not (isinstance(v, (dict, list)) and len(v) == 0)
        ]
    return value


def _parse_plan(text: str) -> list:
    """
    Parses the JSON training plan returned by the model. Accepts the flat list
    format, a {"workouts": [...]} object or a legacy {"weeks": [...]}
    shape. Returns a normalised list of workouts (only those with a date).
    """
    if not text:
        return []
    raw = None
    try:
        raw = json.loads(text)
    except Exception:
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            try:
                raw = json.loads(match.group(0))
            except Exception as e:
                print(f"[COACH ERROR] Plan JSON parse failed: {e}")
                return []
        else:
            print("[COACH ERROR] Plan JSON parse failed: no JSON found")
            return []

    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        if isinstance(raw.get("workouts"), list):
            items = raw["workouts"]
        elif isinstance(raw.get("weeks"), list):
            items = [w for week in raw["weeks"] for w in week.get("workouts", [])]
        elif isinstance(raw.get("plan"), list):
            items = raw["plan"]
        else:
            print(f"[COACH WARNING] Unknown plan format: keys={list(raw.keys())}")
            items = []
    else:
        items = []

    workouts = []
    for w in items:
        if not isinstance(w, dict):
            continue
        date = w.get("date") or w.get("day")
        if not date:
            continue
        wtype = w.get("type", "ride")
        title = w.get("title") or f"Entreno {wtype}".strip()
        description = w.get("description", "")
        duration = w.get("duration") or w.get("duration_min") or 0
        raw_steps = w.get("steps") if w.get("steps") is not None else w.get("structure")
        structure = normalize_workout_structure(
            raw_steps,
            workout_type=wtype,
            duration_min=duration,
            title=title,
            description=description,
        )
        workouts.append({
            "date": date,
            "title": title,
            "description": description,
            "type": wtype,
            "duration": duration,
            "tss": w.get("tss") or w.get("tss_planned") or 0,
            "structure": structure,
        })
    return workouts

# Reusable async client (connection pooling, HTTP/2)
_http_client = None

_REFUSAL_PHRASES = (
    "lo siento, pero no puedo",
    "lo siento, no puedo",
    "no puedo ayudar con esa solicitud",
    "no puedo cumplir con esa solicitud",
    "i'm sorry, but i can't",
    "i am sorry, but i cannot",
    "i cannot fulfill",
    "i can't help with that",
)


def _is_model_refusal(text: str) -> bool:
    """Detects canned safety/policy refusal strings so the caller can try a fallback model."""
    if not text or len(text) > 250:
        return False
    low = text.strip().lower()
    return any(low.startswith(p) or p in low for p in _REFUSAL_PHRASES)


def _get_http_client():
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0))
    return _http_client


async def _call_groq(messages: list, temperature: float = 0.5, response_format: dict = None, max_tokens: int = None, max_retries: int = 3) -> str:
    """Calls Groq API asynchronously, returns the content string or raises."""
    api_key = os.getenv("GROQ_API_KEY", GROQ_API_KEY)
    headers = {
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json',
    }
    primary_model = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL)
    models_to_try = [primary_model] + [m for m in GROQ_FALLBACK_MODELS if m != primary_model]

    client = _get_http_client()
    last_error = None

    for current_model in models_to_try:
        payload = {
            "model": current_model,
            "messages": messages,
            "temperature": temperature,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        attempt = 0
        while True:
            try:
                response = await client.post(GROQ_URL, headers=headers, json=payload)
                if response.status_code == 200:
                    data = response.json()
                    content = (data['choices'][0]['message'].get('content') or '').strip()
                    if content and not _is_model_refusal(content):
                        return content
                    last_error = (
                        f"Refusal from {current_model}: {content!r}"
                        if content
                        else f"Empty content from {current_model} (finish_reason={data['choices'][0].get('finish_reason')})"
                    )
                    print(f"[GROQ] {last_error}, attempting next fallback...")
                    break

                error_detail = response.text
                print(f"\n--- GROQ API ERROR ({current_model}) ---\nStatus: {response.status_code}\nResponse: {error_detail}\n--- END ERROR ---\n")

                # Fallback if model not found
                if response.status_code == 404 and "model_not_found" in error_detail:
                    last_error = f"Groq API error {response.status_code}: {error_detail}"
                    print(f"[GROQ] Model {current_model} not found, attempting next fallback...")
                    break

                # Rate limit (TPM): wait and retry the same model
                if response.status_code == 429:
                    if attempt >= max_retries:
                        raise Exception(f"Groq API rate limit (429): {error_detail}")
                    wait = _retry_after_seconds(response, error_detail)
                    print(f"[GROQ] Rate limit 429 on {current_model}; retrying in {wait}s (attempt {attempt + 1}/{max_retries})...")
                    await asyncio.sleep(wait)
                    attempt += 1
                    continue

                raise Exception(f"Groq API error {response.status_code}: {error_detail}")
            except httpx.HTTPError as e:
                print(f"\n--- GROQ HTTP EXCEPTION ({current_model}) ---\n{str(e)}\n--- END EXCEPTION ---\n")
                raise Exception(f"HTTP error: {str(e)}")

    raise Exception(f"All Groq models failed. Last error: {last_error}")


def _retry_after_seconds(response, error_detail: str) -> int:
    """Best-effort wait time for a Groq 429 (Retry-After header or message)."""
    header = response.headers.get('retry-after') if response is not None else None
    if header:
        try:
            return max(1, int(float(header)))
        except (TypeError, ValueError):
            pass
    match = re.search(r'try again in ([\d.]+)s', error_detail or '')
    if match:
        return max(1, int(float(match.group(1))) + 2)
    return 30

CYCLING_SPORTS = {'ride', 'cycling', 'virtualride', 'road_biking', 'gravel_cycling', 'mountain_biking', 'indoor_cycling', 'virtual_ride', 'e_bike_ride', 'mountain_bike', 'ciclismo'}

def is_running_sport(sport: str) -> bool:
    if not sport: return False
    s = sport.lower()
    return 'run' in s or 'running' in s or 'trail' in s or 'carrera' in s

def is_cycling_sport(sport: str) -> bool:
    if not sport: return False
    s = sport.lower()
    return s in CYCLING_SPORTS or 'cycl' in s or 'bike' in s or 'ride' in s or 'virtual' in s

def is_strength_sport(sport: str) -> bool:
    if not sport: return False
    s = sport.lower()
    return ('strength' in s or 'fitness' in s or 'gym' in s or 'fuerza' in s
            or 'weight' in s or 'crossfit' in s or 'functional' in s or 'hiit' in s)

async def analyze_single_activity(conn, user_id: str, activity_id: int) -> dict:
    """
    Generates an AI analysis for a specific activity.
    Detects sport type and uses appropriate instructions and metrics.
    """
    api_key = os.getenv("GROQ_API_KEY", GROQ_API_KEY)
    if not api_key:
        return {"error": "GROQ_API_KEY is not configured."}

    # 1. Fetch all necessary data
    activity_data = get_activity_detail(conn, user_id, activity_id)
    if "error" in activity_data:
        return activity_data

    activity = activity_data.get('activity', {})
    records = activity_data.get('records', [])
    sport = activity.get('sport', '')
    running = is_running_sport(sport)
    strength = is_strength_sport(sport)

    # 2. Fetch Athlete Context (full profile)
    prefs = fetch_user_preferences(conn, user_id)
    try:
        training_load = get_training_load(conn, user_id, months=6)
        if training_load and isinstance(training_load, dict):
            ctl = float(training_load.get('current_ctl', 0) or 0)
            atl = float(training_load.get('current_atl', 0) or 0)
            tsb = float(training_load.get('current_tsb', 0) or 0)
        else:
            ctl, atl, tsb = 0, 0, 0
    except Exception as e:
        print(f"Error fetching training load: {e}")
        ctl, atl, tsb = 0, 0, 0

    threshold_pace_str = None
    if running and prefs.get('threshold_pace') and prefs['threshold_pace'] > 0:
        tp_sec = 1000 / prefs['threshold_pace']
        threshold_pace_str = f"{int(tp_sec // 60)}:{int(tp_sec % 60):02d}"

    athlete_context = {
        "ctl": round(ctl), "atl": round(atl), "tsb": round(tsb),
        "weight_kg": round(float(prefs['weight'])) if prefs.get('weight') else None,
        "ftp": prefs.get('ftp') if (not running and not strength) else None,
        "lthr": resolve_lthr_for_sport(prefs, sport, default=0) or None,
        "threshold_pace": threshold_pace_str if running else None,
        "athlete_goal": prefs.get('athlete_goal') or None,
    }

    # 3. Load Instructions (sport-specific + coach persona)
    if running:
        instructions_file = ACTIVITY_RUNNING_PROMPT
    elif strength:
        instructions_file = ACTIVITY_STRENGTH_PROMPT
    else:
        instructions_file = ACTIVITY_CYCLING_PROMPT
    try:
        with open(instructions_file, "r", encoding="utf-8") as f:
            instructions = f.read()
    except FileNotFoundError:
        return {"error": f"Instructions file not found: {instructions_file}"}
    coach_persona = _load_coach_persona()

    # 4. Extract and Calculate Metrics
    duration_sec = activity.get("duration_sec", 0)
    moving_time = activity.get("moving_time", duration_sec)
    avg_speed_ms = activity.get("avg_speed_ms", 0)
    avg_hr = activity.get('avg_hr')
    max_hr = activity.get('max_hr')
    min_hr = activity.get('min_hr')
    np_val = activity.get('np')
    avg_power = activity.get('avg_power')
    cadence = activity.get('avg_cadence')
    tss = activity.get('tss')
    enriched_raw = activity_data.get('enriched_context') or {}
    enriched = {}
    if enriched_raw.get("temperature_avg_c") is not None:
        enriched["temperature_avg_c"] = round(float(enriched_raw["temperature_avg_c"]))
    cardiac_drift = activity_data.get('cardiac_drift_pct')

    def is_valid(val):
        if val is None: return False
        try:
            return not np.isnan(float(val))
        except:
            return False

    # 5. Build summary_stats (sport-specific, no redundant fields)
    dist_m = (activity.get('distance_km') or 0) * 1000
    dur_min = round(duration_sec / 60)
    mov_min = round(moving_time / 60) if moving_time else None

    summary_stats = {
        "name": activity.get('name') or 'Actividad',
        "sport": sport,
        "duration_min": dur_min,
        "moving_time_min": mov_min if mov_min and abs(mov_min - dur_min) > 1 else None,
    }

    if not strength:
        if is_valid(dist_m / 1000):
            summary_stats["distance_km"] = round(dist_m / 1000, 1)
        if is_valid(activity.get('ascent_m')):
            summary_stats["ascent_m"] = round(float(activity.get('ascent_m')))

    if cardiac_drift is not None and not is_valid(cardiac_drift):
        cardiac_drift = None

    running_gap_pace, running_km_splits = (None, [])
    if running:
        # Running-specific metrics
        pace_sec = (1000 / avg_speed_ms) if (avg_speed_ms and avg_speed_ms > 0) else None
        if pace_sec:
            summary_stats["avg_pace"] = f"{int(pace_sec // 60)}:{int(pace_sec % 60):02d}"
        running_gap_pace, running_km_splits = _compute_running_gap_and_splits(records, pace_sec)
        if running_gap_pace:
            summary_stats["gap_pace"] = running_gap_pace
        if cadence and cadence > 0:
            summary_stats["cadence_spm"] = round(cadence)
        if is_valid(avg_hr): summary_stats["avg_hr"] = round(float(avg_hr))
        if is_valid(max_hr): summary_stats["max_hr"] = round(float(max_hr))
        if is_valid(tss): summary_stats["tss"] = round(float(tss))
        if is_valid(activity.get('if')): summary_stats["intensity_factor"] = float(activity.get('if'))
        if is_valid(cardiac_drift): summary_stats["cardiac_drift_pct"] = round(float(cardiac_drift), 1)
        if enriched_raw.get('stride_length_m'): summary_stats["stride_length_m"] = round(float(enriched_raw['stride_length_m']), 2)
    elif strength:
        # Strength-specific metrics
        if is_valid(avg_hr): summary_stats["avg_hr"] = round(float(avg_hr))
        if is_valid(max_hr): summary_stats["max_hr"] = round(float(max_hr))
        eff_min_hr = min_hr if is_valid(min_hr) else enriched_raw.get("min_hr")
        if is_valid(eff_min_hr): summary_stats["min_hr"] = round(float(eff_min_hr))
        if is_valid(tss): summary_stats["tss"] = round(float(tss))
        cal = activity.get("calories") or enriched_raw.get("calories")
        if is_valid(cal) and float(cal) > 0: summary_stats["calories_kcal"] = round(float(cal))
        aer_te = enriched_raw.get("aerobic_training_effect")
        if aer_te is None:
            aer_te = enriched_raw.get("training_effect")
        if is_valid(aer_te): summary_stats["aerobic_training_effect"] = round(float(aer_te), 1)
        anaer_te = enriched_raw.get("anaerobic_training_effect")
        if is_valid(anaer_te): summary_stats["anaerobic_training_effect"] = round(float(anaer_te), 1)
        if is_valid(enriched_raw.get("moderate_intensity_min")):
            summary_stats["moderate_intensity_min"] = int(round(float(enriched_raw["moderate_intensity_min"])))
        if is_valid(enriched_raw.get("vigorous_intensity_min")):
            summary_stats["vigorous_intensity_min"] = int(round(float(enriched_raw["vigorous_intensity_min"])))
    else:
        # Cycling-specific metrics
        vi = round(np_val / avg_power, 2) if np_val and avg_power and avg_power > 0 else None
        if vi is not None and np.isnan(vi): vi = None
        w_prime = activity_data.get('w_prime_est')
        if w_prime and np.isnan(w_prime):
            w_prime = None

        if is_valid(avg_power): summary_stats["avg_power"] = round(float(avg_power))
        if is_valid(np_val): summary_stats["np"] = round(float(np_val))
        if is_valid(tss): summary_stats["tss"] = round(float(tss))
        if is_valid(vi): summary_stats["vi"] = vi
        if is_valid(activity.get('if')): summary_stats["intensity_factor"] = float(activity.get('if'))
        if is_valid(cardiac_drift): summary_stats["cardiac_drift_pct"] = round(float(cardiac_drift), 1)
        if is_valid(cadence): summary_stats["avg_cadence_rpm"] = round(float(cadence))
        if is_valid(avg_hr): summary_stats["avg_hr"] = round(float(avg_hr))
        if is_valid(max_hr): summary_stats["max_hr"] = round(float(max_hr))
        if w_prime: summary_stats["w_prime_joules"] = round(w_prime)

    # 6. Prepare Final JSON (compact, non-redundant, with planned workout context)
    zone_distribution = {
        "power": _compact_zones(activity_data.get('time_in_power_zones')) if (not running and not strength) else None,
        "hr": _compact_zones(activity_data.get('time_in_hr_zones')),
    }

    laps = activity_data.get('laps') or []
    compact_laps = []
    if not strength and len(laps) > 1:
        for l in laps[:20]:
            lap_item = {
                "lap": l.get('number'),
                "duration_min": l.get('duration_min'),
                "distance_km": l.get('distance_km'),
                "avg_hr": l.get('avg_hr'),
            }
            spd = l.get('avg_speed')
            if running and spd and spd > 0:
                p_sec = 3600 / spd
                lap_item["avg_pace"] = f"{int(p_sec // 60)}:{int(p_sec % 60):02d}"
            elif spd:
                lap_item["avg_speed_kmh"] = spd
            compact_laps.append(lap_item)
    elif running and len(running_km_splits) > 1:
        compact_laps = running_km_splits

    planned_workout = _get_planned_workout_for_date(conn, user_id, activity.get('start_time'))

    input_json = {
        "planned_workout": planned_workout,
        "summary_stats": summary_stats,
        "zone_distribution": _prune_empty(zone_distribution),
        "athlete_context": athlete_context,
        "cadence_stats": (activity_data.get('cadence_stats') or {}) if not strength else {},
        "best_efforts": (activity_data.get('best_efforts') or {}) if not strength else {},
        "enriched_context": enriched,
        "laps": compact_laps,
    }
    input_json = _prune_empty(input_json)

    # 7. Call AI
    json_sent = json.dumps(input_json, indent=2, default=str)
    salt = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
    prompt = f"{instructions}\n\n[ID_SESION: {salt}]\n\nDATOS DE LA ACTIVIDAD (JSON):\n{json_sent}"

    print(f"\n[SERVER] ANALYZING ACTIVITY: {activity_id} (sport: {sport}, running: {running})")
    print(f"[SERVER] DATA -> pace: {summary_stats.get('avg_pace')}, NP: {summary_stats.get('np')}, HR: {avg_hr}")

    try:
        analysis_markdown = await _call_groq(
            messages=[
                {"role": "system", "content": coach_persona},
                {"role": "user", "content": prompt}
            ],
            temperature=0.5,
        )

        with conn.cursor() as cursor:
            cursor.execute(
                f"UPDATE {DATABASE_SCHEMA}.activities SET coach_analysis = %s WHERE activity_id = %s AND user_id = %s",
                (analysis_markdown, activity_id, user_id)
            )
        conn.commit()

        return {
            "status": "ok",
            "analysis": analysis_markdown,
            "debug_info": {"id": activity_id, "sport": sport, "running": running}
        }

    except Exception as e:
        print(f"\n--- GROQ API ERROR ---\n{str(e)}\n--- END ERROR ---\n")
        return {"error": f"Error calling AI: {str(e)}"}

def _compact_report_data(d: dict) -> dict:
    """
    Builds a compact report payload. Groq's on-demand tier caps requests at
    8000 TPM, so the full series are trimmed to the essentials to leave room
    for the report output.
    """
    tl = d.get("training_load", {}) or {}
    mmp = d.get("mmp_curve", {}) or {}
    ef = d.get("efficiency_factor", {}) or {}
    vo2 = d.get("vo2max_history", {}) or {}
    vol = d.get("volume", {}) or {}
    recent = (d.get("recent_activities") or [])[:6]
    result = {
        "training_load": {
            "current_ctl": tl.get("current_ctl"),
            "current_atl": tl.get("current_atl"),
            "current_tsb": tl.get("current_tsb"),
            "last_7_days_tss": tl.get("last_7_days_tss"),
            "last_7_days_time_min": tl.get("last_7_days_time_min"),
            "dates_last_14": (tl.get("dates") or [])[-14:],
            "daily_tss_last_14": (tl.get("daily_tss") or [])[-14:],
        },
        "recent_activities": [
            {
                "date": a.get("date"), "sport": a.get("sport"), "tss": a.get("tss"),
                "distance_km": a.get("distance_km"), "duration_min": a.get("duration_min"),
                "avg_hr": a.get("avg_hr"), "avg_speed_kmh": a.get("avg_speed_kmh"),
            }
            for a in recent
        ],
        "mmp_curve": mmp.get("mmp_curve"),
        "all_time_curve": mmp.get("all_time_curve"),
        "w_prime_kj": mmp.get("w_prime_kj"),
        "ftp": mmp.get("ftp"),
        "efficiency_factor": {
            "dates": (ef.get("dates") or [])[-6:],
            "values": (ef.get("values") or [])[-6:],
        },
        "volume_weekly": {
            "labels": (vol.get("labels") or [])[-6:],
            "tss": (vol.get("tss") or [])[-6:],
            "hours": (vol.get("hours") or [])[-6:],
        },
        "intensity_distribution": d.get("intensity_distribution"),
        "sport_breakdown": d.get("sport_breakdown"),
        "load_balance": d.get("load_balance"),
        "thresholds": d.get("thresholds"),
        "compliance": d.get("compliance"),
    }
    # VO2max is estimated from FTP, so it is only meaningful with cycling data.
    if (d.get("sport_breakdown") or {}).get("cycling"):
        result["vo2max_cycling_estimate"] = vo2.get("current")
    return result


def _get_last_7_days_plan_vs_actual(conn, user_id: str, end_date=None) -> dict | None:
    """
    Returns a compact day-by-day comparison of planned workouts vs. actual
    activities over the rolling 7-day window ending on `end_date` (default: today).
    Best-effort: returns None if the DB query fails.
    """
    from datetime import timedelta
    from api.services.analysis_service import get_activities_list

    target_end = end_date or datetime.now().date()
    start_date = target_end - timedelta(days=6)

    planned_by_day = {}
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"SELECT date, title, workout_type, duration_min, tss_planned "
                f"FROM {DATABASE_SCHEMA}.planned_workouts "
                f"WHERE user_id = %s AND date >= %s AND date <= %s ORDER BY date ASC",
                (user_id, start_date, target_end),
            )
            for row in cursor.fetchall() or []:
                if not isinstance(row, (tuple, list)) or len(row) < 5 or row[0] is None:
                    continue
                day_key = str(row[0])[:10]
                planned_by_day.setdefault(day_key, []).append({
                    "title": str(row[1] or ""),
                    "type": str(row[2] or ""),
                    "duration_min": int(round(float(row[3] or 0))),
                    "tss": int(round(float(row[4] or 0))),
                })
    except Exception as e:
        print(f"[COACH WARNING] last_7_days planned query failed: {e}")
        try:
            conn.rollback()
        except Exception:
            pass
        return None

    actual_by_day = {}
    try:
        activities = get_activities_list(
            conn,
            user_id,
            datetime.combine(start_date, datetime.min.time()),
            datetime.combine(target_end, datetime.max.time()),
        ) or []
        for a in activities:
            if not isinstance(a, dict) or not a.get("date"):
                continue
            actual_by_day.setdefault(str(a["date"])[:10], []).append(a)
    except Exception as e:
        print(f"[COACH WARNING] last_7_days activities query failed: {e}")
        return None

    days = []
    planned_tss_total = 0.0
    actual_tss_total = 0.0
    total_duration_min = 0.0
    for i in range(7):
        d = start_date + timedelta(days=i)
        key = str(d)
        planned = planned_by_day.get(key, [])
        actual = sorted(actual_by_day.get(key, []), key=lambda x: x.get("start_time") or "")
        p_tss = sum(float(w.get("tss") or 0) for w in planned)
        a_tss = sum(float(a.get("tss") or 0) for a in actual)
        planned_tss_total += p_tss
        actual_tss_total += a_tss
        total_duration_min += sum(float(a.get("duration_min") or 0) for a in actual)

        day_entry = {
            "date": key,
            "weekday": _SPANISH_WEEKDAYS[d.weekday()],
            "status": _weekly_day_status(bool(planned), p_tss, bool(actual), a_tss),
        }
        if planned:
            day_entry["planned"] = planned
        if actual:
            day_entry["actual"] = [
                _prune_empty({
                    "sport": a.get("sport"),
                    "duration_min": int(round(float(a.get("duration_min") or 0))),
                    "distance_km": round(float(a.get("distance_km") or 0), 1) or None,
                    "tss": int(round(float(a.get("tss") or 0))),
                    "avg_hr": int(round(float(a["avg_hr"]))) if a.get("avg_hr") else None,
                })
                for a in actual
            ]
        days.append(day_entry)

    result = {
        "start_date": str(start_date),
        "end_date": str(target_end),
        "planned_tss": int(round(planned_tss_total)),
        "actual_tss": int(round(actual_tss_total)),
        "total_duration_min": int(round(total_duration_min)),
        "days": days,
    }
    if planned_tss_total > 0:
        result["compliance_pct"] = round(actual_tss_total / planned_tss_total * 100)
    return result


def _compact_next_7_days_plan(workouts: list) -> list:
    """Builds a compact summary of the newly generated 7-day plan for the report prompt."""
    out = []
    for w in workouts or []:
        date_str = str(w.get("date") or "")[:10]
        weekday = ""
        try:
            weekday = _SPANISH_WEEKDAYS[datetime.strptime(date_str, "%Y-%m-%d").weekday()]
        except Exception:
            pass
        entry = {
            "date": date_str,
            "weekday": weekday,
            "title": w.get("title") or "",
            "type": w.get("type") or "",
            "duration_min": int(round(float(w.get("duration") or 0))),
            "tss": int(round(float(w.get("tss") or 0))),
        }
        desc = (w.get("description") or "").strip()
        if desc:
            entry["description"] = desc[:90]
        out.append(entry)
    return out


async def generate_coach_report(conn, user_id: str) -> dict:
    """
    Generates a 7-day structured plan and an AI coach weekly report using Groq.
    Chains Plan -> Report so the narrative review and table always match the
    exact workouts persisted to the DB, Google Calendar and Garmin Connect.
    """
    api_key = os.getenv("GROQ_API_KEY", GROQ_API_KEY)
    if not api_key:
        return {"error": "GROQ_API_KEY is not configured."}

    # 1. Fetch User Profile
    prefs = fetch_user_preferences(conn, user_id)
    athlete_context = prefs.get('athlete_context', '')
    athlete_goal = prefs.get('athlete_goal', '')

    with conn.cursor() as cursor:
        cursor.execute("SELECT google_calendar_id FROM public.users WHERE user_id = %s", (user_id,))
        calendar_id = cursor.fetchone()[0]

    # 2. Fetch Comprehensive Performance Data + rolling 7-day plan vs. actual
    try:
        from api.services.analysis_service import get_comprehensive_report_data
        report_data_json = get_comprehensive_report_data(conn, user_id, months=6)
        # Compact payload to fit Groq's 8000 TPM request limit
        report_data_json = _compact_report_data(report_data_json)
    except Exception as e:
        return {"error": f"Data error: {str(e)}"}

    # 3. Load Instructions
    if not os.path.exists(GLOBAL_REPORT_PROMPT):
        return {"error": "Instructions missing."}
    with open(GLOBAL_REPORT_PROMPT, "r", encoding="utf-8") as f:
        agent_instructions = f.read()

    # 4. Dates & rolling 7-day plan vs. actual context
    from datetime import timedelta
    today = datetime.now()
    today_label = f"{today.strftime('%Y-%m-%d')} ({_SPANISH_WEEKDAYS[today.weekday()]})"
    dates_map = ""
    for i in range(1, 8):
        d = today + timedelta(days=i)
        dates_map += f"- {d.strftime('%Y-%m-%d')} ({_SPANISH_WEEKDAYS[d.weekday()]})\n"

    last_7_days = _get_last_7_days_plan_vs_actual(conn, user_id, today.date())
    if last_7_days:
        report_data_json["last_7_days"] = last_7_days

    try:
        # 5a. Generate the 7-day structured plan FIRST so the narrative report
        #     can explain and tabulate the exact workouts saved to DB/Calendar/Garmin.
        load = report_data_json.get('training_load', {}) or {}
        load_balance = report_data_json.get('load_balance') or {}
        plan_context_blocks = [
            "Eres un entrenador deportivo de élite. Diseña el plan de entrenamiento "
            "de los próximos 7 días para este atleta.\n",
            f"--- OBJETIVO ---\n{athlete_goal}\n",
            f"--- DISPONIBILIDAD Y CONTEXTO ---\n{athlete_context}\n",
            "--- ESTADO ACTUAL ---\n"
            f"CTL {load.get('current_ctl')}, ATL {load.get('current_atl')}, TSB {load.get('current_tsb')}; "
            f"últimos 7 días: {load.get('last_7_days_tss')} TSS en {load.get('last_7_days_time_min')} min; "
            f"balance: {json.dumps(load_balance, ensure_ascii=False)}.\n",
            "--- UMBRALES Y DEPORTES ---\n"
            f"Umbrales: {json.dumps(report_data_json.get('thresholds', {}), ensure_ascii=False)}\n"
            f"Reparto por deporte: {json.dumps(report_data_json.get('sport_breakdown', {}), ensure_ascii=False)}\n",
        ]
        if last_7_days:
            plan_context_blocks.append(
                "--- ÚLTIMOS 7 DÍAS (PLAN VS. REAL) ---\n"
                f"{json.dumps(last_7_days, ensure_ascii=False)}\n"
            )
        plan_context_blocks.append(
            "--- FECHAS (7 días, una por día) ---\n"
            f"{dates_map}\n"
            "--- FORMATO DE SALIDA ---\n"
            'Devuelve EXCLUSIVAMENTE un objeto JSON válido con esta forma:\n'
            '{"workouts": [{"date": "YYYY-MM-DD", "title": "texto", "description": "texto", '
            '"type": "ride|run|strength|rest", "duration": 60, "tss": 50, '
            '"steps": [{"kind": "warmup", "duration_sec": 600, "target": {"metric": "power", "zone": "Z1-Z2"}}, '
            '{"kind": "repeat", "iterations": 4, "steps": ['
            '{"kind": "interval", "duration_sec": 240, "target": {"metric": "power", "zone": "Z4"}}, '
            '{"kind": "recovery", "duration_sec": 180, "target": {"metric": "power", "zone": "Z1"}}]}, '
            '{"kind": "cooldown", "duration_sec": 600, "target": {"metric": "power", "zone": "Z1"}}]}]}\n'
            "Reglas:\n"
            "- Exactamente 7 objetos, uno por cada fecha indicada (usa esas fechas).\n"
            "- Si un día no puede entrenar, usa type='rest', duration=0, tss=0 y omite 'steps'.\n"
            "- Para type='ride' y type='run', incluye 'steps' estructurados cuya suma coincida aprox. con 'duration' (usa metric='power' para ride y metric='pace' o 'hr' para run; zonas Z1..Z7 en potencia y Z1..Z5 en ritmo/pulso).\n"
            "- Para type='strength', puedes omitir 'steps'.\n"
            "- Respeta la disponibilidad del atleta, su fatiga reciente (TSB y últimos 7 días) y su objetivo.\n"
            "- No añadas texto fuera del JSON."
        )
        plan_prompt = "\n".join(plan_context_blocks)

        workouts = []
        try:
            plan_text = await _call_groq(
                messages=[
                    {"role": "system", "content": "Eres un entrenador de resistencia de élite. Respondes únicamente con JSON válido."},
                    {"role": "user", "content": plan_prompt},
                ],
                temperature=0.4,
                response_format={"type": "json_object"},
                max_tokens=3200,
            )
            print(f"--- COACH PLAN DEBUG ---\n{plan_text}\n--- END PLAN DEBUG ---")
            workouts = _parse_plan(plan_text)
        except Exception as plan_err:
            print(f"[COACH PLAN ERROR] {plan_err}")

        # 5b. Generate the narrative weekly report using the newly created 7-day plan
        report_payload = dict(report_data_json)
        if last_7_days:
            # Avoid duplicating recent session/daily-TSS lists already covered by last_7_days
            report_payload.pop("recent_activities", None)
            tl_compact = dict(report_payload.get("training_load") or {})
            tl_compact.pop("dates_last_14", None)
            tl_compact.pop("daily_tss_last_14", None)
            report_payload["training_load"] = tl_compact
        if isinstance(report_payload.get("intensity_distribution"), dict):
            report_payload["intensity_distribution"] = {
                k: _compact_zones(v) for k, v in report_payload["intensity_distribution"].items()
            }
        if workouts:
            report_payload["next_7_days_plan"] = _compact_next_7_days_plan(workouts)

        prompt = (
            f"{agent_instructions}\n\n"
            "--- DATOS DE RENDIMIENTO Y PLAN (JSON) ---\n"
            f"{json.dumps(_prune_empty(report_payload), ensure_ascii=False, separators=(',', ':'), default=str)}\n\n"
            "--- CONTEXTO DEL ATLETA ---\n"
            f"1. OBJETIVO: {athlete_goal}\n"
            f"2. DISPONIBILIDAD Y CONTEXTO: {athlete_context}\n"
            f"3. FECHA DE HOY: {today_label}\n"
            "4. FECHAS DEL PLAN (próximos 7 días):\n"
            f"{dates_map}\n"
            "--- FORMATO ---\n"
            "- Redacta SOLO la revisión semanal en Markdown siguiendo la estructura híbrida (~400–500 palabras).\n"
            "- Si existe `next_7_days_plan` en el JSON, la tabla final debe coincidir exactamente con sus fechas, sesiones, duraciones y TSS.\n"
            "- Termina siempre el informe completo.\n"
            "- NO incluyas bloques JSON ni la etiqueta <PLAN_UPDATE>.\n"
        )

        coach_persona = _load_weekly_coach_persona()
        full_text = await _call_groq(
            messages=[
                {"role": "system", "content": coach_persona},
                {"role": "user", "content": prompt},
            ],
            temperature=0.5,
            max_tokens=2000,
        )
        print(f"--- COACH DEBUG ---\n{full_text}\n--- END DEBUG ---")

        # 6. Clean the narrative report (remove any accidental plan/JSON block)
        clean_pattern = re.compile(r'<PLAN_UPDATE>.*?</PLAN_UPDATE>', re.DOTALL | re.IGNORECASE)
        report_markdown = clean_pattern.sub('', full_text).strip()
        report_markdown = re.sub(r'```json.*?```', '', report_markdown, flags=re.DOTALL).strip()

        # 7. Update DB, Google Calendar and (optionally) Garmin Connect Workouts
        old_garmin_refs = []
        with conn.cursor() as cursor:
            cursor.execute("INSERT INTO public.coach_reports (user_id, report_markdown) VALUES (%s, %s)", (user_id, report_markdown))
            if workouts:
                # Capture any previously synced future Garmin workouts before deleting
                try:
                    cursor.execute(
                        "SELECT garmin_workout_id, garmin_schedule_id FROM public.planned_workouts "
                        "WHERE user_id = %s AND date >= CURRENT_DATE "
                        "AND (garmin_workout_id IS NOT NULL OR garmin_schedule_id IS NOT NULL)",
                        (user_id,),
                    )
                    old_garmin_refs = list(cursor.fetchall() or [])
                except Exception:
                    old_garmin_refs = []

                # Force clean old future plan
                cursor.execute("DELETE FROM public.planned_workouts WHERE user_id = %s AND date >= CURRENT_DATE", (user_id,))
                for w in workouts:
                    structure_json = json.dumps(w["structure"]) if w.get("structure") else None
                    initial_status = "PENDING" if is_garmin_supported_sport(w.get("type")) else "SKIPPED"
                    cursor.execute(
                        "INSERT INTO public.planned_workouts "
                        "(user_id, date, title, description, workout_type, duration_min, tss_planned, structure, garmin_sync_status) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            user_id,
                            w['date'],
                            w['title'],
                            w['description'],
                            w['type'],
                            w['duration'],
                            w['tss'],
                            structure_json,
                            initial_status,
                        ),
                    )
                if calendar_id:
                    try:
                        sync_plan_to_calendar(user_id, calendar_id, workouts)
                    except Exception as cal_err:
                        print(f"[CALENDAR ERROR] {str(cal_err)}")

        conn.commit()

        # Best-effort Garmin Connect workout sync (after commit so failures never lose the report/plan)
        garmin_sync_result = None
        if workouts:
            try:
                if is_garmin_workouts_sync_enabled(conn, user_id):
                    garmin_sync_result = sync_plan_to_garmin(
                        user_id,
                        old_garmin_refs=old_garmin_refs,
                        conn=conn,
                    )
                elif old_garmin_refs:
                    client = get_authenticated_garmin_client(conn, user_id)
                    if client:
                        cleanup_garmin_workouts(client, old_garmin_refs)
            except Exception as g_err:
                print(f"[GARMIN WORKOUT SYNC ERROR] {g_err}")

        result = {"status": "ok", "report": report_markdown, "workouts_synced": len(workouts)}
        if garmin_sync_result is not None:
            result["garmin_workouts"] = garmin_sync_result
        return result

    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"error": f"Error: {str(e)}"}

def _decode_json_field(val):
    if val is None or isinstance(val, dict):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return None
    return None


def get_upcoming_workouts(conn, user_id: str):
    """Fetches planned workouts from today onwards."""
    today = datetime.now().date()
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT date, title, description, workout_type, duration_min, tss_planned, "
            "id, structure, garmin_workout_id, garmin_schedule_id, garmin_sync_status, garmin_sync_error "
            "FROM public.planned_workouts WHERE user_id = %s AND date >= %s ORDER BY date ASC LIMIT 14",
            (user_id, today)
        )
        results = []
        for r in cursor.fetchall():
            item = {
                "date": str(r[0]),
                "title": r[1],
                "description": r[2],
                "type": r[3],
                "duration": r[4],
                "tss": r[5],
            }
            if len(r) > 6:
                item["id"] = r[6]
                item["structure"] = _decode_json_field(r[7])
                item["garmin_workout_id"] = r[8]
                item["garmin_schedule_id"] = r[9]
                item["garmin_sync_status"] = r[10]
                item["garmin_sync_error"] = r[11]
            results.append(item)
        return results


def get_weekly_tss_comparison(conn, user_id: str, date_str: str) -> dict:
    """
    Returns total planned vs actual TSS for a specific week.
    """
    from datetime import datetime, timedelta
    from api.services.analysis_service import get_activities_list
    
    target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    start_of_week = target_date - timedelta(days=target_date.weekday())
    end_of_week = start_of_week + timedelta(days=6)
    
    # 1. Planned TSS
    query_planned = "SELECT SUM(tss_planned) FROM public.planned_workouts WHERE user_id = %s AND date >= %s AND date <= %s"
    with conn.cursor() as cursor:
        cursor.execute(query_planned, (user_id, start_of_week, end_of_week))
        planned_tss = cursor.fetchone()[0] or 0
    
    # 2. Actual TSS
    actual_list = get_activities_list(conn, user_id, datetime.combine(start_of_week, datetime.min.time()), datetime.combine(end_of_week, datetime.max.time()))
    actual_tss = sum(a.get('tss', 0) for a in actual_list)

    return {
        "start_date": str(start_of_week),
        "end_date": str(end_of_week),
        "planned_tss": round(float(planned_tss), 0),
        "actual_tss": round(float(actual_tss), 0),
        "compliance_pct": round((actual_tss / planned_tss * 100), 1) if planned_tss > 0 else 0
    }


def _weekly_day_status(has_planned: bool, planned_tss: float, has_actual: bool, actual_tss: float) -> str:
    """Classifies a single day of the week by how it matched the plan."""
    if not has_planned and not has_actual:
        return "rest"
    if has_planned and not has_actual:
        return "rest" if planned_tss <= 0 else "missed"
    if not has_planned:
        return "extra" if actual_tss > 0 else "rest"
    if planned_tss <= 0:
        return "extra"
    ratio = actual_tss / planned_tss
    return "completed" if ratio >= 0.85 else "partial"


def _weekly_balance(daily_tss: list) -> dict:
    """Rest days and Foster's monotony for a 7-day series of daily TSS."""
    if not daily_tss:
        return {"rest_days": 0, "monotony": None}
    arr = np.asarray(daily_tss, dtype=float)
    rest_days = int(np.sum(arr == 0))
    mean = float(np.mean(arr))
    sd = float(np.std(arr))
    return {"rest_days": rest_days, "monotony": round(mean / sd, 2) if sd > 0 else None}


def get_weekly_summary(conn, user_id: str, date_str: str) -> dict:
    """
    Aggregates everything that happened in a training week (Monday to Sunday,
    matching get_weekly_tss_comparison): planned vs actual TSS per day,
    adherence, sport breakdown, volumes and training load context.
    """
    from datetime import datetime, timedelta
    from api.services.analysis_service import get_activities_list, _summarize_by_sport

    target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    start_of_week = target_date - timedelta(days=target_date.weekday())
    end_of_week = start_of_week + timedelta(days=6)

    # 1. Planned workouts, grouped by day
    planned_by_day = {}
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT date, title, description, workout_type, duration_min, tss_planned, "
            "id, structure, garmin_sync_status "
            "FROM public.planned_workouts WHERE user_id = %s AND date >= %s AND date <= %s "
            "ORDER BY date ASC",
            (user_id, start_of_week, end_of_week)
        )
        for row in cursor.fetchall():
            item = {
                "title": row[1],
                "description": row[2],
                "type": row[3],
                "duration_min": row[4] or 0,
                "tss": round(float(row[5] or 0), 1),
            }
            if len(row) > 6:
                item["id"] = row[6]
                item["structure"] = _decode_json_field(row[7])
                item["garmin_sync_status"] = row[8]
            planned_by_day.setdefault(str(row[0]), []).append(item)

    # 2. Actual activities for the week
    activities = get_activities_list(
        conn, user_id,
        datetime.combine(start_of_week, datetime.min.time()),
        datetime.combine(end_of_week, datetime.max.time()),
    )
    actual_by_day = {}
    for a in activities:
        actual_by_day.setdefault(a['date'], []).append(a)

    weekdays = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
    days = []
    planned_tss_total = 0.0
    actual_tss_total = 0.0
    for i in range(7):
        d = start_of_week + timedelta(days=i)
        key = str(d)
        planned = planned_by_day.get(key, [])
        actual = sorted(actual_by_day.get(key, []), key=lambda x: x.get('start_time') or '')
        p_tss = round(sum(w['tss'] for w in planned), 1)
        a_tss = round(sum(float(x.get('tss') or 0) for x in actual), 1)
        planned_tss_total += p_tss
        actual_tss_total += a_tss
        days.append({
            "date": key,
            "weekday": weekdays[i],
            "planned": planned,
            "actual": [
                {
                    "activity_id": x.get('activity_id'),
                    "sport": x.get('sport'),
                    "tss": round(float(x.get('tss') or 0), 1),
                    "duration_min": x.get('duration_min'),
                    "distance_km": x.get('distance_km'),
                    "ascent_m": x.get('ascent_m'),
                    "start_time": x.get('start_time'),
                }
                for x in actual
            ],
            "planned_tss": p_tss,
            "actual_tss": a_tss,
            "status": _weekly_day_status(bool(planned), p_tss, bool(actual), a_tss),
        })

    summary = {
        "start_date": str(start_of_week),
        "end_date": str(end_of_week),
        "planned_tss": round(planned_tss_total, 0),
        "actual_tss": round(actual_tss_total, 0),
        "compliance_pct": round(actual_tss_total / planned_tss_total * 100, 1) if planned_tss_total > 0 else 0,
        "totals": {
            "sessions": len(activities),
            "duration_min": round(sum(float(a.get('duration_min') or 0) for a in activities), 0),
            "distance_km": round(sum(float(a.get('distance_km') or 0) for a in activities), 1),
            "ascent_m": round(sum(float(a.get('ascent_m') or 0) for a in activities), 0),
        },
        "sport_breakdown": _summarize_by_sport(activities),
        "days": days,
        "activities": activities,
        "balance": _weekly_balance([d['actual_tss'] for d in days]),
    }

    # 3. Training load context for the week (best-effort, never fails the summary)
    try:
        load = get_training_load(conn, user_id, months=3)
        dates = load.get('dates', [])
        idx = [j for j, dt in enumerate(dates) if str(start_of_week) <= dt <= str(end_of_week)]
        if idx:
            summary['load'] = {
                "dates": [dates[j] for j in idx],
                "ctl": [load['ctl'][j] for j in idx],
                "atl": [load['atl'][j] for j in idx],
                "tsb": [load['tsb'][j] for j in idx],
                "ctl_change": round(load['ctl'][idx[-1]] - load['ctl'][idx[0]], 1),
                "tsb_end": load['tsb'][idx[-1]],
            }
        else:
            summary['load'] = None
    except Exception as e:
        print(f"[WEEKLY SUMMARY] load context error: {e}")
        summary['load'] = None

    return summary


def _build_period_analysis_payload(conn, user_id: str, months: int = 6, focus: str = "all") -> dict:
    """
    Assembles a compact, structured summary of the selected Analytics period
    (3/6/12/24 months) tailored to the requested focus ('all', 'cycling', 'running').
    """
    from api.services.analysis_service import (
        get_training_load,
        get_mmp_data,
        get_efficiency_factor,
        get_period_intensity_distribution,
        get_volume_analysis,
        get_thresholds_history,
    )
    from api.services.running_evolution import get_running_evolution

    prefs = fetch_user_preferences(conn, user_id)
    focus_norm = (focus or "all").strip().lower()
    if focus_norm not in ("all", "cycling", "running"):
        focus_norm = "all"

    load = get_training_load(conn, user_id, months)
    volume_monthly = get_volume_analysis(conn, user_id, months, "month")
    intensity = get_period_intensity_distribution(conn, user_id, months)
    thresholds = get_thresholds_history(conn, user_id)

    ctl_series = load.get("ctl") or []
    training_load_summary = {
        "ctl_start": round(float(ctl_series[0]), 1) if ctl_series else None,
        "ctl_end": round(float(load.get("current_ctl") or 0), 1) if ctl_series else None,
        "ctl_peak": round(float(max(ctl_series)), 1) if ctl_series else None,
        "current_atl": round(float(load.get("current_atl") or 0), 1) if ctl_series else None,
        "current_tsb": round(float(load.get("current_tsb") or 0), 1) if ctl_series else None,
    }

    monthly_vol = [
        {"month": lbl, "tss": tss, "hours": hrs}
        for lbl, tss, hrs in zip(
            volume_monthly.get("labels") or [],
            volume_monthly.get("tss") or [],
            volume_monthly.get("hours") or [],
        )
    ]

    payload = {
        "period_months": months,
        "focus": focus_norm,
        "athlete_goal": prefs.get("athlete_goal") or None,
        "thresholds": thresholds,
        "training_load": training_load_summary,
        "monthly_volume_total": monthly_vol[-12:],
    }

    if focus_norm in ("all", "cycling"):
        mmp = get_mmp_data(conn, user_id, months)
        ef_bike = get_efficiency_factor(conn, user_id, months)
        ef_vals = ef_bike.get("values") or []
        ef_dates = ef_bike.get("dates") or []
        k = min(4, max(1, len(ef_vals) // 2)) if len(ef_vals) >= 2 else 0
        bike_ef_summary = {
            "rides_with_ef": len(ef_vals),
            "baseline_ef": round(sum(ef_vals[:k]) / k, 3) if k else None,
            "current_ef": round(sum(ef_vals[-k:]) / k, 3) if k else (ef_vals[-1] if ef_vals else None),
            "recent_points": [
                {"date": d, "ef": v} for d, v in zip(ef_dates[-8:], ef_vals[-8:])
            ],
        }
        payload["cycling"] = {
            "ftp": mmp.get("ftp"),
            "w_prime_kj": mmp.get("w_prime_kj"),
            "mmp_curve": mmp.get("mmp_curve"),
            "all_time_curve": mmp.get("all_time_curve"),
            "efficiency_factor": bike_ef_summary,
            "power_zone_distribution": intensity.get("power"),
        }

    if focus_norm in ("all", "running"):
        run_evo = get_running_evolution(conn, user_id, months)
        if run_evo.get("has_data"):
            payload["running"] = {
                "summary": run_evo.get("summary"),
                "monthly": run_evo.get("monthly"),
                "recurring_routes": [
                    {
                        "label": r["label"],
                        "run_count": r["run_count"],
                        "first_ef": r["first_ef"],
                        "latest_ef": r["latest_ef"],
                        "ef_delta_pct": r["ef_delta_pct"],
                        "first_hr": r["first_hr"],
                        "latest_hr": r["latest_hr"],
                        "hr_delta": r["hr_delta"],
                    }
                    for r in (run_evo.get("recurring_routes") or [])
                ],
                "recent_sessions": (run_evo.get("sessions") or [])[-8:],
            }
        else:
            payload["running"] = {"has_data": False}

    if intensity.get("hr"):
        payload["hr_zone_distribution"] = intensity.get("hr")

    return payload


async def analyze_period(conn, user_id: str, months: int = 6, focus: str = "all") -> dict:
    """
    On-demand AI strategic interpretation of the selected Analytics period
    (3, 6, 12 or 24 months) without persisting a report in the database.
    """
    api_key = os.getenv("GROQ_API_KEY", GROQ_API_KEY)
    if not api_key:
        return {"error": "GROQ_API_KEY is not configured."}

    months_clamped = max(1, min(36, int(months or 6)))
    focus_norm = (focus or "all").strip().lower()
    if focus_norm not in ("all", "cycling", "running"):
        focus_norm = "all"

    payload = _build_period_analysis_payload(conn, user_id, months_clamped, focus_norm)

    if focus_norm == "running" and not (payload.get("running") or {}).get("summary"):
        return {
            "error": f"No hay suficientes salidas de carrera a pie en los últimos {months_clamped} meses para analizar."
        }
    if focus_norm == "cycling":
        bike = payload.get("cycling") or {}
        has_bike = bool((bike.get("efficiency_factor") or {}).get("rides_with_ef")) or bool(
            any((v or 0) > 0 for v in (bike.get("mmp_curve") or {}).values())
        )
        if not has_bike:
            return {
                "error": f"No hay suficientes datos de ciclismo en los últimos {months_clamped} meses para analizar."
            }
    if focus_norm == "all" and not payload.get("monthly_volume_total"):
        return {
            "error": f"No hay actividades suficientes en los últimos {months_clamped} meses para analizar."
        }

    try:
        with open(PERIOD_ANALYSIS_PROMPT, "r", encoding="utf-8") as f:
            instructions = f.read()
    except FileNotFoundError:
        return {"error": f"Instructions file not found: {PERIOD_ANALYSIS_PROMPT}"}

    coach_persona = _load_coach_persona()
    system_prompt = f"{coach_persona}\n\n{instructions}" if coach_persona else instructions
    user_prompt = (
        f"Analiza la evolución del atleta en los últimos {months_clamped} meses "
        f"(foco: {focus_norm}) con los siguientes datos agregados (JSON):\n"
        f"{json.dumps(payload, indent=2, ensure_ascii=False)}"
    )

    try:
        analysis_markdown = await _call_groq(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.4,
        )
        return {
            "status": "ok",
            "months": months_clamped,
            "focus": focus_norm,
            "analysis": analysis_markdown,
            "generated_at": datetime.now().isoformat(),
        }
    except Exception as e:
        return {"error": f"Error al generar el análisis de periodo: {str(e)}"}
