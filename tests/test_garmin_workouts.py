import datetime
import json
from unittest.mock import MagicMock

import pytest

from garminconnect.workout import ConditionType, CyclingWorkout, RunningWorkout, TargetType

from api.services.workout_structure import (
    build_fallback_structure,
    is_garmin_supported_sport,
    normalize_workout_structure,
    normalize_zone_label,
)
from api.services.garmin_workout_builder import build_garmin_workout
from api.services.garmin_workout_service import (
    GarminWorkoutValidationError,
    cleanup_garmin_workouts,
    get_garmin_workout_prefs,
    push_planned_workout_to_garmin,
    remove_planned_workout_from_garmin,
    sync_plan_to_garmin,
    update_garmin_workout_prefs,
)


class TestWorkoutStructure:
    def test_zone_label_normalization(self):
        assert normalize_zone_label("z2") == "Z2"
        assert normalize_zone_label("Z4 - Z5") == "Z4-Z5"
        assert normalize_zone_label("z5-z3") == "Z3-Z5"
        assert normalize_zone_label("Z2-Z2") == "Z2"
        assert normalize_zone_label("invalid") is None

    def test_supported_sports(self):
        assert is_garmin_supported_sport("ride") is True
        assert is_garmin_supported_sport("run") is True
        assert is_garmin_supported_sport("rest") is False
        assert is_garmin_supported_sport("strength") is False

    def test_normalizes_steps_and_repeats(self):
        raw = [
            {"kind": "calentamiento", "duration_sec": 600, "target": {"metric": "watts", "zone": "z1-z2"}},
            {
                "kind": "repeat",
                "iterations": 4,
                "steps": [
                    {"kind": "serie", "duration_sec": 240, "target": {"metric": "power", "zone": "Z4"}},
                    {"kind": "recuperación", "duration_sec": 180, "target": {"metric": "power", "zone": "Z1"}},
                ],
            },
            {"kind": "enfriamiento", "duration_sec": 600, "target": {"metric": "power", "zone": "Z1"}},
        ]
        res = normalize_workout_structure(raw, workout_type="ride", duration_min=48)
        assert res is not None
        assert len(res["steps"]) == 3
        assert res["steps"][0]["kind"] == "warmup"
        assert res["steps"][0]["target"]["metric"] == "power"
        assert res["steps"][0]["target"]["zone"] == "Z1-Z2"
        assert res["steps"][1]["kind"] == "repeat"
        assert res["steps"][1]["iterations"] == 4
        assert res["steps"][1]["steps"][0]["kind"] == "interval"
        assert res["steps"][1]["steps"][1]["kind"] == "recovery"
        assert res["steps"][2]["kind"] == "cooldown"

    def test_fallback_generated_when_steps_missing_or_invalid(self):
        res = normalize_workout_structure(None, workout_type="ride", duration_min=75, title="Series de umbral")
        assert res is not None
        assert len(res["steps"]) == 3
        assert res["steps"][1]["target"]["zone"] == "Z4"

        assert normalize_workout_structure(None, workout_type="rest", duration_min=0) is None
        assert normalize_workout_structure(None, workout_type="strength", duration_min=50) is None

    def test_fallback_short_session(self):
        res = build_fallback_structure("run", 20, title="Trote suave")
        assert res is not None
        assert len(res["steps"]) == 1
        assert res["steps"][0]["duration_sec"] == 1200


class TestGarminWorkoutBuilder:
    def test_builds_cycling_workout_with_power_zones_and_repeats(self):
        structure = {
            "steps": [
                {"kind": "warmup", "duration_sec": 600, "target": {"metric": "power", "zone": "Z1-Z2"}},
                {
                    "kind": "repeat",
                    "iterations": 4,
                    "steps": [
                        {"kind": "interval", "duration_sec": 240, "target": {"metric": "power", "zone": "Z4"}},
                        {"kind": "recovery", "duration_sec": 180, "target": {"metric": "power", "zone": "Z1"}},
                    ],
                },
                {"kind": "cooldown", "duration_sec": 600, "target": {"metric": "power", "zone": "Z1"}},
            ]
        }
        prefs = {
            "ftp": 280,
            "power_zones": [
                {"name": "Z1", "min": 0, "max": 154},
                {"name": "Z2", "min": 157, "max": 210},
                {"name": "Z4", "min": 255, "max": 294},
            ],
        }
        workout = build_garmin_workout("Series 4x4'", "ride", structure, prefs=prefs, duration_min=48)
        assert isinstance(workout, CyclingWorkout)
        payload = workout.to_dict()

        assert payload["workoutName"] == "[rIAcardo] Series 4x4'"
        steps = payload["workoutSegments"][0]["workoutSteps"]
        assert len(steps) == 3

        # Warmup clamps Z1 min away from 0 W
        assert steps[0]["targetType"]["workoutTargetTypeId"] == TargetType.POWER_ZONE
        assert steps[0]["targetValueOne"] >= 50
        assert steps[0]["targetValueTwo"] == 210.0

        # Repeat group carries childStepId matching inner steps
        repeat = steps[1]
        assert repeat["type"] == "RepeatGroupDTO"
        assert repeat["numberOfIterations"] == 4
        assert repeat["childStepId"] == 1
        assert repeat["workoutSteps"][0]["childStepId"] == 1
        assert repeat["workoutSteps"][0]["targetValueOne"] == 255.0
        assert repeat["workoutSteps"][0]["targetValueTwo"] == 294.0

    def test_cycling_honors_hr_target_preference(self):
        structure = {
            "steps": [{"kind": "active", "duration_sec": 1800, "target": {"metric": "power", "zone": "Z2"}}]
        }
        prefs = {"ftp": 280, "lthr": 168, "hr_max": 190, "garmin_cycling_target": "hr"}
        workout = build_garmin_workout("Fondo Z2", "ride", structure, prefs=prefs)
        step = workout.to_dict()["workoutSegments"][0]["workoutSteps"][0]
        assert step["targetType"]["workoutTargetTypeId"] == TargetType.HEART_RATE_ZONE
        assert step["targetValueOne"] < step["targetValueTwo"] <= 190

    def test_builds_running_workout_with_pace_in_mps(self):
        structure = {
            "steps": [
                {"kind": "warmup", "duration_sec": 600, "target": {"metric": "pace", "zone": "Z1"}},
                {"kind": "interval", "distance_m": 1000, "target": {"metric": "pace", "zone": "Z4"}},
            ]
        }
        prefs = {"threshold_pace": 3.85, "lthr": 168}
        workout = build_garmin_workout("Series 1000m", "run", structure, prefs=prefs)
        assert isinstance(workout, RunningWorkout)
        steps = workout.to_dict()["workoutSegments"][0]["workoutSteps"]

        assert steps[0]["targetType"]["workoutTargetTypeId"] == TargetType.PACE_ZONE
        assert 2.0 < steps[0]["targetValueOne"] < steps[0]["targetValueTwo"] < 4.0

        assert steps[1]["endCondition"]["conditionTypeId"] == ConditionType.DISTANCE
        assert steps[1]["endConditionValue"] == 1000.0
        assert steps[1]["targetValueOne"] < steps[1]["targetValueTwo"]

    def test_running_hr_target_uses_run_hr_zones_and_run_lthr(self):
        structure = {
            "steps": [
                {"kind": "active", "duration_sec": 1800, "target": {"metric": "hr", "zone": "Z2"}},
            ]
        }
        prefs = {
            "lthr": 166,
            "run_lthr": 178,
            "hr_max": 192,
            "garmin_running_target": "hr",
            "hr_zones": [
                {"name": "Z1", "min": 0, "max": 134},
                {"name": "Z2", "min": 135, "max": 148},
            ],
            "run_hr_zones": [
                {"name": "Z1", "min": 0, "max": 142},
                {"name": "Z2", "min": 143, "max": 157},
            ],
        }
        run_workout = build_garmin_workout("Rodaje Z2", "run", structure, prefs=prefs)
        run_step = run_workout.to_dict()["workoutSegments"][0]["workoutSteps"][0]
        assert run_step["targetType"]["workoutTargetTypeId"] == TargetType.HEART_RATE_ZONE
        assert run_step["targetValueOne"] == 143.0
        assert run_step["targetValueTwo"] == 157.0

        # Cycling workout still uses cycling hr_zones
        prefs_bike = {**prefs, "garmin_cycling_target": "hr"}
        bike_workout = build_garmin_workout("Bici Z2", "ride", structure, prefs=prefs_bike)
        bike_step = bike_workout.to_dict()["workoutSegments"][0]["workoutSteps"][0]
        assert bike_step["targetValueOne"] == 135.0
        assert bike_step["targetValueTwo"] == 148.0

        # Fallback when run_hr_zones and run_lthr are not configured
        prefs_fallback = {"lthr": 166, "hr_max": 192, "garmin_running_target": "hr", "hr_zones": prefs["hr_zones"]}
        fallback_workout = build_garmin_workout("Rodaje Z2", "run", structure, prefs=prefs_fallback)
        fb_step = fallback_workout.to_dict()["workoutSegments"][0]["workoutSteps"][0]
        assert fb_step["targetValueOne"] == 135.0
        assert fb_step["targetValueTwo"] == 148.0

    def test_unsupported_sports_return_none(self):
        assert build_garmin_workout("Descanso", "rest", None, {}) is None
        assert build_garmin_workout("Fuerza", "strength", None, {}) is None


class TestGarminWorkoutService:
    def _mock_conn(self, fetchone_seq=None, fetchall_seq=None):
        cursor = MagicMock()
        if fetchone_seq is not None:
            cursor.fetchone.side_effect = list(fetchone_seq)
        if fetchall_seq is not None:
            cursor.fetchall.side_effect = list(fetchall_seq)
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cursor
        return conn, cursor

    def test_prefs_defaults_and_validation(self):
        conn, _ = self._mock_conn(fetchall_seq=[[]])
        prefs = get_garmin_workout_prefs(conn, "u1")
        assert prefs == {"enabled": False, "cycling_target": "power", "running_target": "pace"}

        conn2, _ = self._mock_conn(fetchall_seq=[[]])
        with pytest.raises(GarminWorkoutValidationError):
            update_garmin_workout_prefs(conn2, "u1", {"cycling_target": "invalid"})

        conn3, _ = self._mock_conn(fetchall_seq=[[]])
        saved = update_garmin_workout_prefs(
            conn3, "u1", {"enabled": True, "cycling_target": "hr", "running_target": "hr"}
        )
        assert saved == {"enabled": True, "cycling_target": "hr", "running_target": "hr"}
        conn3.commit.assert_called_once()

    def test_cleanup_ignores_missing_remote_workouts(self):
        client = MagicMock()
        client.unschedule_workout.side_effect = [Exception("404 not found"), None]
        client.delete_workout.side_effect = [None, Exception("404")]
        cleaned = cleanup_garmin_workouts(client, [(101, 201), (102, 202)])
        assert cleaned == 1
        assert client.unschedule_workout.call_count == 2
        assert client.delete_workout.call_count == 2

    def test_push_single_workout_happy_path_and_repush_cleanup(self):
        structure = json.dumps({
            "steps": [{"kind": "active", "duration_sec": 1800, "target": {"metric": "power", "zone": "Z2"}}]
        })
        row = (42, datetime.date(2026, 12, 29), "Rodaje Z2", "Suave", "ride", 30, structure, 555, 666)
        conn, cursor = self._mock_conn(
            fetchone_seq=[row],
            fetchall_seq=[[("ftp", "280")]],
        )
        client = MagicMock()
        client.upload_cycling_workout.return_value = {"workoutId": 9001}
        client.schedule_workout.return_value = {"workoutScheduleId": 9002}

        res = push_planned_workout_to_garmin(conn, "u1", 42, client=client)
        assert res["status"] == "synced"
        assert res["garmin_workout_id"] == 9001
        assert res["garmin_schedule_id"] == 9002
        # Previous Garmin copy cleaned up before re-upload
        client.unschedule_workout.assert_called_once_with(666)
        client.delete_workout.assert_called_once_with(555)
        client.schedule_workout.assert_called_once_with(9001, "2026-12-29")

    def test_push_skips_rest_and_records_failure(self):
        rest_row = (7, datetime.date(2026, 12, 28), "Descanso", "", "rest", 0, None, None, None)
        conn, _ = self._mock_conn(fetchone_seq=[rest_row])
        res = push_planned_workout_to_garmin(conn, "u1", 7, client=MagicMock())
        assert res["status"] == "skipped"

        ride_row = (8, datetime.date(2026, 12, 29), "Umbral", "", "ride", 60, None, None, None)
        conn2, _ = self._mock_conn(fetchone_seq=[ride_row], fetchall_seq=[[("ftp", "280")]])
        bad_client = MagicMock()
        bad_client.upload_cycling_workout.side_effect = RuntimeError("429 Too Many Requests")
        res2 = push_planned_workout_to_garmin(conn2, "u1", 8, client=bad_client)
        assert res2["status"] == "failed"
        assert "429" in res2["error"]

    def test_remove_workout_clears_garmin_and_db(self):
        conn, _ = self._mock_conn(fetchone_seq=[(9001, 9002)])
        client = MagicMock()
        res = remove_planned_workout_from_garmin(conn, "u1", 42, client=client)
        assert res["status"] == "removed"
        client.unschedule_workout.assert_called_once_with(9002)
        client.delete_workout.assert_called_once_with(9001)

    def test_sync_plan_cleans_old_and_pushes_pending(self):
        row_ride = (10, datetime.date(2026, 12, 29), "Umbral", "", "ride", 60, None, None, None)
        row_rest = (11, datetime.date(2026, 12, 30), "Descanso", "", "rest", 0, None, None, None)
        conn, _ = self._mock_conn(
            fetchone_seq=[row_ride, row_rest],
            fetchall_seq=[[(10,), (11,)], [("ftp", "280")]],
        )
        client = MagicMock()
        client.upload_cycling_workout.return_value = {"workoutId": 1001}
        client.schedule_workout.return_value = {"workoutScheduleId": 2001}

        res = sync_plan_to_garmin(
            "u1",
            old_garmin_refs=[(500, 600)],
            conn=conn,
            client=client,
            throttle_seconds=0,
        )
        assert res["status"] == "ok"
        assert res["cleaned"] == 1
        assert res["synced"] == 1
        assert res["skipped"] == 1
        assert res["failed"] == 0
        client.unschedule_workout.assert_called_once_with(600)
        client.delete_workout.assert_called_once_with(500)


class TestParsePlanWithSteps:
    def test_parse_plan_extracts_structure_and_fallback(self):
        from api.services.coach_service import _parse_plan

        raw_json = json.dumps({
            "workouts": [
                {
                    "date": "2026-12-29",
                    "title": "Series 4x4'",
                    "description": "Umbral",
                    "type": "ride",
                    "duration": 60,
                    "tss": 85,
                    "steps": [
                        {"kind": "warmup", "duration_sec": 600, "target": {"metric": "power", "zone": "Z2"}},
                        {"kind": "interval", "duration_sec": 1200, "target": {"metric": "power", "zone": "Z4"}},
                    ],
                },
                {
                    "date": "2026-12-30",
                    "title": "Rodaje suave",
                    "description": "Z2 cómodo",
                    "type": "run",
                    "duration": 45,
                    "tss": 45,
                },
                {
                    "date": "2026-12-31",
                    "title": "Descanso",
                    "description": "Libre",
                    "type": "rest",
                    "duration": 0,
                    "tss": 0,
                },
            ]
        })
        parsed = _parse_plan(raw_json)
        assert len(parsed) == 3
        assert len(parsed[0]["structure"]["steps"]) == 2
        # Fallback generated for run without explicit steps
        assert parsed[1]["structure"] is not None
        assert len(parsed[1]["structure"]["steps"]) >= 1
        # Rest has no structure
        assert parsed[2]["structure"] is None
