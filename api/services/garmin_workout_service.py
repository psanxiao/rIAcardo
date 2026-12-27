"""
Service for syncing planned workouts to Garmin Connect (upload + schedule +
idempotent cleanup) and managing per-user Garmin workout sync preferences.
"""
from __future__ import annotations

import json
import time
from datetime import date
from typing import Any, Optional

from garminconnect.workout import CyclingWorkout, RunningWorkout

from api.dependencies.crypto import decrypt
from api.dependencies.database import get_db_connection
from api.services.analysis_service import fetch_user_preferences
from api.services.garmin_service import garmin_login, garmin_login_with_token
from api.services.garmin_workout_builder import build_garmin_workout
from api.services.workout_structure import is_garmin_supported_sport

DATABASE_SCHEMA = "public"
VALID_CYCLING_TARGETS = ("power", "hr")
VALID_RUNNING_TARGETS = ("pace", "hr")
SYNC_THROTTLE_SECONDS = 0.5


class GarminWorkoutValidationError(ValueError):
    """Raised when Garmin workout sync preferences are invalid."""


def _as_bool(val: Any) -> bool:
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def get_garmin_workout_prefs(conn, user_id: str) -> dict:
    """Returns per-user preferences for pushing planned workouts to Garmin."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"SELECT preference_key, preference_value FROM {DATABASE_SCHEMA}.user_preferences "
            "WHERE user_id = %s AND preference_key IN "
            "('garmin_workouts_sync_enabled', 'garmin_cycling_target', 'garmin_running_target')",
            (user_id,),
        )
        raw = dict(cursor.fetchall())

    cycling_target = str(raw.get("garmin_cycling_target", "power")).strip().lower()
    if cycling_target not in VALID_CYCLING_TARGETS:
        cycling_target = "power"

    running_target = str(raw.get("garmin_running_target", "pace")).strip().lower()
    if running_target not in VALID_RUNNING_TARGETS:
        running_target = "pace"

    return {
        "enabled": _as_bool(raw.get("garmin_workouts_sync_enabled", "false")),
        "cycling_target": cycling_target,
        "running_target": running_target,
    }


def is_garmin_workouts_sync_enabled(conn, user_id: str) -> bool:
    return get_garmin_workout_prefs(conn, user_id)["enabled"]


def update_garmin_workout_prefs(conn, user_id: str, payload: dict) -> dict:
    """Validates and persists Garmin workout sync preferences."""
    current = get_garmin_workout_prefs(conn, user_id)

    enabled = payload.get("enabled", current["enabled"])
    if not isinstance(enabled, bool):
        enabled = _as_bool(enabled)

    cycling_target = str(payload.get("cycling_target", current["cycling_target"])).strip().lower()
    if cycling_target not in VALID_CYCLING_TARGETS:
        raise GarminWorkoutValidationError(
            f"Invalid cycling_target '{cycling_target}'. Must be one of {VALID_CYCLING_TARGETS}."
        )

    running_target = str(payload.get("running_target", current["running_target"])).strip().lower()
    if running_target not in VALID_RUNNING_TARGETS:
        raise GarminWorkoutValidationError(
            f"Invalid running_target '{running_target}'. Must be one of {VALID_RUNNING_TARGETS}."
        )

    pairs = [
        ("garmin_workouts_sync_enabled", "true" if enabled else "false"),
        ("garmin_cycling_target", cycling_target),
        ("garmin_running_target", running_target),
    ]
    with conn.cursor() as cursor:
        for key, value in pairs:
            cursor.execute(
                f"""INSERT INTO {DATABASE_SCHEMA}.user_preferences (user_id, preference_key, preference_value)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (user_id, preference_key)
                    DO UPDATE SET preference_value = EXCLUDED.preference_value""",
                (user_id, key, value),
            )
    conn.commit()
    return {
        "enabled": enabled,
        "cycling_target": cycling_target,
        "running_target": running_target,
    }


def get_authenticated_garmin_client(conn, user_id: str):
    """
    Restores a Garmin Connect client for the user, preferring cached session
    tokens and falling back to encrypted stored credentials if needed.
    Returns None if Garmin is not connected.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            f"SELECT garmin_connected, garmin_email, garmin_password "
            f"FROM {DATABASE_SCHEMA}.users WHERE user_id = %s",
            (user_id,),
        )
        row = cursor.fetchone()

    if not row or not row[0]:
        return None

    _, garmin_email, garmin_password_enc = row

    client = garmin_login_with_token(user_id)
    if client is not None:
        return client

    if garmin_email and garmin_password_enc:
        plain_pw = decrypt(garmin_password_enc)
        return garmin_login(user_id, garmin_email, plain_pw)

    return None


def cleanup_garmin_workouts(client, garmin_refs: list[tuple[Optional[int], Optional[int]]]) -> int:
    """
    Best-effort unschedule + delete of previously pushed Garmin workouts so
    regenerating a weekly plan does not leave duplicates or orphaned templates.
    Returns the number of references cleaned up.
    """
    if not client or not garmin_refs:
        return 0

    cleaned = 0
    for workout_id, schedule_id in garmin_refs:
        if schedule_id:
            try:
                client.unschedule_workout(schedule_id)
            except Exception as e:
                print(f"[GARMIN WORKOUT] unschedule {schedule_id} ignored: {e}")
        if workout_id:
            try:
                client.delete_workout(workout_id)
                cleaned += 1
            except Exception as e:
                print(f"[GARMIN WORKOUT] delete {workout_id} ignored: {e}")
    return cleaned


def _decode_structure(raw: Any) -> Optional[dict]:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return None
    return None


def push_planned_workout_to_garmin(
    conn,
    user_id: str,
    planned_workout_id: int,
    client=None,
) -> dict:
    """
    Uploads and schedules a single planned_workouts row on Garmin Connect.
    Updates garmin_workout_id, garmin_schedule_id, garmin_sync_status and
    garmin_sync_error in DB.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT id, date, title, description, workout_type, duration_min,
                       structure, garmin_workout_id, garmin_schedule_id
                FROM {DATABASE_SCHEMA}.planned_workouts
                WHERE id = %s AND user_id = %s""",
            (planned_workout_id, user_id),
        )
        row = cursor.fetchone()

    if not row:
        return {"status": "not_found", "error": "Entrenamiento planificado no encontrado."}

    (
        wid,
        wdate,
        title,
        description,
        wtype,
        duration_min,
        raw_structure,
        old_garmin_workout_id,
        old_garmin_schedule_id,
    ) = row

    if not is_garmin_supported_sport(wtype):
        with conn.cursor() as cursor:
            cursor.execute(
                f"""UPDATE {DATABASE_SCHEMA}.planned_workouts
                    SET garmin_sync_status = 'SKIPPED', garmin_sync_error = NULL
                    WHERE id = %s AND user_id = %s""",
                (wid, user_id),
            )
        conn.commit()
        return {"status": "skipped", "id": wid, "reason": f"Tipo '{wtype}' no compatible con Garmin workouts."}

    if client is None:
        try:
            client = get_authenticated_garmin_client(conn, user_id)
        except Exception as auth_err:
            err_msg = f"Error de sesión con Garmin: {auth_err}"[:500]
            with conn.cursor() as cursor:
                cursor.execute(
                    f"""UPDATE {DATABASE_SCHEMA}.planned_workouts
                        SET garmin_sync_status = 'FAILED', garmin_sync_error = %s
                        WHERE id = %s AND user_id = %s""",
                    (err_msg, wid, user_id),
                )
            conn.commit()
            return {"status": "failed", "id": wid, "error": err_msg}

    if client is None:
        return {"status": "not_connected", "id": wid, "error": "Garmin Connect no está conectado."}

    prefs = fetch_user_preferences(conn, user_id)
    structure = _decode_structure(raw_structure)
    garmin_workout = build_garmin_workout(
        title=title or "",
        workout_type=wtype or "",
        structure=structure,
        prefs=prefs,
        duration_min=duration_min or 0,
        description=description or "",
    )
    if garmin_workout is None:
        with conn.cursor() as cursor:
            cursor.execute(
                f"""UPDATE {DATABASE_SCHEMA}.planned_workouts
                    SET garmin_sync_status = 'SKIPPED', garmin_sync_error = NULL
                    WHERE id = %s AND user_id = %s""",
                (wid, user_id),
            )
        conn.commit()
        return {"status": "skipped", "id": wid}

    try:
        # Clean up previous Garmin copy if re-pushing the same planned workout
        if old_garmin_workout_id or old_garmin_schedule_id:
            cleanup_garmin_workouts(client, [(old_garmin_workout_id, old_garmin_schedule_id)])

        if isinstance(garmin_workout, CyclingWorkout):
            created = client.upload_cycling_workout(garmin_workout)
        elif isinstance(garmin_workout, RunningWorkout):
            created = client.upload_running_workout(garmin_workout)
        else:
            created = client.upload_workout(garmin_workout.to_dict())

        garmin_workout_id = created.get("workoutId") if isinstance(created, dict) else None
        if not garmin_workout_id:
            raise RuntimeError("Garmin Connect no devolvió workoutId tras subir el entreno.")

        date_str = wdate.isoformat() if isinstance(wdate, date) else str(wdate)[:10]
        scheduled = client.schedule_workout(garmin_workout_id, date_str)
        garmin_schedule_id = scheduled.get("workoutScheduleId") if isinstance(scheduled, dict) else None

        with conn.cursor() as cursor:
            cursor.execute(
                f"""UPDATE {DATABASE_SCHEMA}.planned_workouts
                    SET garmin_workout_id = %s,
                        garmin_schedule_id = %s,
                        garmin_sync_status = 'SYNCED',
                        garmin_sync_error = NULL
                    WHERE id = %s AND user_id = %s""",
                (garmin_workout_id, garmin_schedule_id, wid, user_id),
            )
        conn.commit()
        return {
            "status": "synced",
            "id": wid,
            "garmin_workout_id": garmin_workout_id,
            "garmin_schedule_id": garmin_schedule_id,
        }
    except Exception as e:
        err_msg = str(e)[:500]
        with conn.cursor() as cursor:
            cursor.execute(
                f"""UPDATE {DATABASE_SCHEMA}.planned_workouts
                    SET garmin_sync_status = 'FAILED', garmin_sync_error = %s
                    WHERE id = %s AND user_id = %s""",
                (err_msg, wid, user_id),
            )
        conn.commit()
        return {"status": "failed", "id": wid, "error": err_msg}


def remove_planned_workout_from_garmin(conn, user_id: str, planned_workout_id: int, client=None) -> dict:
    """Removes a previously synced planned workout from Garmin Connect."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"""SELECT garmin_workout_id, garmin_schedule_id
                FROM {DATABASE_SCHEMA}.planned_workouts
                WHERE id = %s AND user_id = %s""",
            (planned_workout_id, user_id),
        )
        row = cursor.fetchone()

    if not row:
        return {"status": "not_found", "error": "Entrenamiento planificado no encontrado."}

    gw_id, gs_id = row
    if gw_id or gs_id:
        if client is None:
            client = get_authenticated_garmin_client(conn, user_id)
        if client is None:
            return {"status": "not_connected", "error": "Garmin Connect no está conectado."}
        cleanup_garmin_workouts(client, [(gw_id, gs_id)])

    with conn.cursor() as cursor:
        cursor.execute(
            f"""UPDATE {DATABASE_SCHEMA}.planned_workouts
                SET garmin_workout_id = NULL,
                    garmin_schedule_id = NULL,
                    garmin_sync_status = 'PENDING',
                    garmin_sync_error = NULL
                WHERE id = %s AND user_id = %s""",
            (planned_workout_id, user_id),
        )
    conn.commit()
    return {"status": "removed", "id": planned_workout_id}


def sync_plan_to_garmin(
    user_id: str,
    old_garmin_refs: Optional[list[tuple[Optional[int], Optional[int]]]] = None,
    force_resync: bool = False,
    conn=None,
    client=None,
    throttle_seconds: float = SYNC_THROTTLE_SECONDS,
) -> dict:
    """
    Syncs all upcoming planned workouts (date >= today) to Garmin Connect.
    Best-effort: cleans up any replaced future Garmin workouts first, then
    uploads and schedules each pending/failed ride or run session.
    """
    owns_conn = conn is None
    if owns_conn:
        conn = get_db_connection()
    if not conn:
        return {"status": "error", "error": "Database connection failed", "synced": 0, "skipped": 0, "failed": 0}

    try:
        if client is None:
            try:
                client = get_authenticated_garmin_client(conn, user_id)
            except Exception as auth_err:
                return {
                    "status": "error",
                    "error": f"No se pudo conectar con Garmin: {auth_err}",
                    "synced": 0,
                    "skipped": 0,
                    "failed": 0,
                }

        if client is None:
            return {"status": "not_connected", "synced": 0, "skipped": 0, "failed": 0}

        cleaned = 0
        if old_garmin_refs:
            cleaned = cleanup_garmin_workouts(client, old_garmin_refs)

        with conn.cursor() as cursor:
            if force_resync:
                cursor.execute(
                    f"""SELECT id FROM {DATABASE_SCHEMA}.planned_workouts
                        WHERE user_id = %s AND date >= CURRENT_DATE
                        ORDER BY date ASC""",
                    (user_id,),
                )
            else:
                cursor.execute(
                    f"""SELECT id FROM {DATABASE_SCHEMA}.planned_workouts
                        WHERE user_id = %s AND date >= CURRENT_DATE
                          AND COALESCE(garmin_sync_status, 'PENDING') != 'SYNCED'
                        ORDER BY date ASC""",
                    (user_id,),
                )
            workout_ids = [r[0] for r in cursor.fetchall()]

        synced = 0
        skipped = 0
        failed = 0
        errors = []

        for idx, wid in enumerate(workout_ids):
            res = push_planned_workout_to_garmin(conn, user_id, wid, client=client)
            st = res.get("status")
            if st == "synced":
                synced += 1
            elif st == "skipped":
                skipped += 1
            else:
                failed += 1
                if res.get("error"):
                    errors.append(res["error"])
            if throttle_seconds > 0 and idx < len(workout_ids) - 1 and st in ("synced", "failed"):
                time.sleep(throttle_seconds)

        return {
            "status": "ok" if failed == 0 else "partial",
            "cleaned": cleaned,
            "synced": synced,
            "skipped": skipped,
            "failed": failed,
            "errors": errors,
        }
    finally:
        if owns_conn:
            conn.close()
