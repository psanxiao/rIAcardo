import asyncio
import pytest
from unittest.mock import MagicMock, patch, PropertyMock, AsyncMock
import json

class TestAnalyzeSingleActivity:
    """Tests for the analyze_single_activity function."""

    @patch('api.services.coach_service._call_groq', new_callable=AsyncMock)
    @patch('builtins.open', new_callable=PropertyMock)
    @patch('api.services.coach_service.os.path.exists')
    @patch('api.services.coach_service.fetch_user_preferences')
    @patch('api.services.coach_service.get_activity_detail')
    @patch('api.services.coach_service.get_training_load')
    def test_analyze_single_activity_success(
        self, mock_get_load, mock_get_detail, 
        mock_fetch_prefs, mock_exists, mock_open, mock_call_groq
    ):
        """Should successfully analyze an activity and return markdown."""
        mock_exists.return_value = True
        mock_open.return_value.__enter__.return_value.read.return_value = "Eres un entrenador..."

        mock_get_detail.return_value = {
            "activity": {
                "activity_id": 123,
                "raw_data": {"name": "Test Ride", "mmp_data": {"60": 210, "300": 180}},
                "sport": "Ride",
                "duration_sec": 3600,
                "distance_km": 30.0,
                "avg_power": 200,
                "np": 210,
                "if": 0.95,
                "tss": 95,
                "avg_hr": 150,
                "max_hr": 175,
                "avg_cadence": 85,
                "avg_speed": 28.0,
                "ascent_m": 300,
            },
            "records": [
                {"time": "2026-01-01T10:00:00", "power": 200, "hr": 150, "cadence": 85},
                {"time": "2026-01-01T10:01:00", "power": 210, "hr": 152, "cadence": 86},
            ],
            "time_in_power_zones": {"Z1": {"min": 0, "pct": 10}, "Z2": {"min": 5, "pct": 5}},
            "time_in_hr_zones": {"Z1": {"min": 0, "pct": 5}},
            "power_zone_ranges": {"Z1": [0, 150]},
            "hr_zone_ranges": {"Z1": [0, 120]},
            "laps": [{"number": 1, "duration_min": 60}]
        }
        mock_get_load.return_value = {
            "current_ctl": 85, "current_atl": 75, "current_tsb": 10
        }
        mock_fetch_prefs.return_value = {"ftp": 220, "lthr": 160}

        mock_call_groq.return_value = "Buen entrenamiento!..."

        mock_cursor = MagicMock()
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        from api.services.coach_service import analyze_single_activity
        import uuid

        result = asyncio.run(analyze_single_activity(mock_conn, str(uuid.uuid4()), 123))
        assert "error" not in result
        assert "analysis" in result
        assert result["analysis"] == "Buen entrenamiento!..."

    @patch('api.services.coach_service.get_activity_detail')
    def test_activity_not_found(self, mock_get_detail):
        """Should return error if activity not found."""
        mock_get_detail.return_value = {"error": "Activity not found"}

        from api.services.coach_service import analyze_single_activity

        mock_conn = MagicMock()
        result = asyncio.run(analyze_single_activity(mock_conn, "test-user-id", 999))
        assert "error" in result

    @patch('api.services.coach_service.get_training_load')
    @patch('api.services.coach_service.get_activity_detail')
    @patch('api.services.coach_service.fetch_user_preferences')
    @patch('api.services.coach_service.os.path.exists')
    @patch('builtins.open', new_callable=PropertyMock)
    def test_missing_groq_key(
        self, mock_open, mock_exists, mock_fetch_prefs, 
        mock_get_detail, mock_get_load
    ):
        """Should return error if GROQ_API_KEY is not set."""
        import os
        original_key = os.environ.get("GROQ_API_KEY")
        os.environ.pop("GROQ_API_KEY", None)

        mock_exists.return_value = True
        mock_open.return_value.__enter__.return_value.read.return_value = "Instrucciones..."
        mock_get_detail.return_value = {
            "activity": {"activity_id": 123, "sport": "Ride"},
            "records": []
        }
        mock_get_load.return_value = {}
        mock_fetch_prefs.return_value = {}

        from api.services.coach_service import analyze_single_activity
        import uuid

        mock_conn = MagicMock()
        try:
            with patch('api.services.coach_service.GROQ_API_KEY', None):
                result = asyncio.run(analyze_single_activity(mock_conn, str(uuid.uuid4()), 123))
                assert "error" in result
                assert "GROQ_API_KEY is not configured" in result["error"]
        finally:
            if original_key:
                os.environ["GROQ_API_KEY"] = original_key


class TestGenerateCoachReport:
    """Tests for the generate_coach_report function."""

    @patch('api.services.coach_service._call_groq', new_callable=AsyncMock)
    @patch('builtins.open', new_callable=PropertyMock)
    @patch('api.services.coach_service.os.path.exists')
    @patch('api.services.coach_service.fetch_user_preferences')
    @patch('api.services.analysis_service.get_comprehensive_report_data')
    def test_generate_report_success(
        self, mock_get_comprehensive, mock_fetch_prefs, 
        mock_exists, mock_open, mock_call_groq
    ):
        """Should generate a report with comprehensive data."""
        import uuid
        mock_exists.return_value = True
        mock_open.return_value.__enter__.return_value.read.return_value = "Eres un entrenador..."
        mock_fetch_prefs.return_value = {
            "athlete_context": "CTL 85, ATL 75",
            "athlete_goal": "Completar una gran fondo"
        }
        mock_get_comprehensive.return_value = {
            "training_load": {"current_ctl": 85},
            "mmp_curve": {"mmp_curve": {}},
            "efficiency_factor": {"dates": []},
            "vo2max_history": {"current": 52.5},
            "volume": {"labels": []},
            "intensity_distribution": {"power": {}},
            "recent_activities": [],
            "sport_breakdown": {"cycling": {"sessions": 3, "tss": 300}},
            "load_balance": {"rest_days_last_28": 5, "weekly_monotony": 1.2},
            "thresholds": {"ftp_current": 300, "lthr": 165, "threshold_pace_ms": 3.5, "weight_kg": 80, "ftp_history": []},
            "recent_activity_analyses": [{"date": "2026-01-01", "sport": "Ride", "analysis": "Buen trabajo"}],
            "compliance": []
        }

        mock_call_groq.return_value = "# Informe semanal...\n<PLAN_UPDATE>[]</PLAN_UPDATE>"

        # Mock the DB connection and cursor
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = [None]  # No calendar_id
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        from api.services.coach_service import generate_coach_report

        result = asyncio.run(generate_coach_report(mock_conn, str(uuid.uuid4())))
        assert "error" not in result
        assert "report" in result


class TestCallGroq:
    """Tests for the _call_groq function and model fallback."""

    def test_call_groq_success(self):
        """Should return content when API returns 200 OK."""
        from api.services.coach_service import _call_groq
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "Respuesta exitosa"}}]
        }

        with patch('api.services.coach_service._get_http_client') as mock_client:
            mock_client.return_value.post = AsyncMock(return_value=mock_resp)
            res = asyncio.run(_call_groq([{"role": "user", "content": "hola"}]))
            assert res == "Respuesta exitosa"

    def test_call_groq_fallback_on_404(self):
        """Should fallback to next model when 404 model_not_found is returned."""
        from api.services.coach_service import _call_groq

        resp_404 = MagicMock()
        resp_404.status_code = 404
        resp_404.text = json.dumps({"error": {"message": "The model does not exist", "code": "model_not_found"}})

        resp_200 = MagicMock()
        resp_200.status_code = 200
        resp_200.json.return_value = {
            "choices": [{"message": {"content": "Respuesta desde fallback"}}]
        }

        with patch('api.services.coach_service._get_http_client') as mock_client:
            mock_client.return_value.post = AsyncMock(side_effect=[resp_404, resp_200])
            res = asyncio.run(_call_groq([{"role": "user", "content": "hola"}]))
            assert res == "Respuesta desde fallback"

    def test_call_groq_fallback_on_refusal(self):
        """Should fallback to next model when primary returns a canned refusal."""
        from api.services.coach_service import _call_groq

        resp_refusal = MagicMock()
        resp_refusal.status_code = 200
        resp_refusal.json.return_value = {
            "choices": [{"message": {"content": "Lo siento, pero no puedo ayudar con esa solicitud."}}]
        }

        resp_ok = MagicMock()
        resp_ok.status_code = 200
        resp_ok.json.return_value = {
            "choices": [{"message": {"content": "## Resumen Ejecutivo\nInforme completo del entrenador."}}]
        }

        with patch('api.services.coach_service._get_http_client') as mock_client:
            mock_client.return_value.post = AsyncMock(side_effect=[resp_refusal, resp_ok])
            res = asyncio.run(_call_groq([{"role": "user", "content": "hola"}]))
            assert "Resumen Ejecutivo" in res


class TestCoachHelpersAndPayload:
    """Tests for coach persona loading, zone compaction, and non-redundant activity payload."""

    def test_compact_zones_drops_empty(self):
        from api.services.coach_service import _compact_zones
        zones = {
            "Z1": {"min": 12.5, "pct": 25.0},
            "Z2": {"min": 37.5, "pct": 75.0},
            "Z3": {"min": 0, "pct": 0},
            "Z4": {"min": 0.0, "pct": 0.0},
        }
        compacted = _compact_zones(zones)
        assert list(compacted.keys()) == ["Z1", "Z2"]
        assert _compact_zones({"Z1": {"min": 0, "pct": 0}}) is None

    def test_load_coach_persona_reads_file(self):
        from api.services.coach_service import _load_coach_persona
        persona = _load_coach_persona()
        assert "rIAcardo" in persona
        assert "Habla como un entrenador en la vida real" in persona

    @patch('api.services.coach_service._call_groq', new_callable=AsyncMock)
    @patch('api.services.coach_service.fetch_user_preferences')
    @patch('api.services.coach_service.get_activity_detail')
    @patch('api.services.coach_service.get_training_load')
    def test_running_payload_prunes_duplicates_and_includes_plan(
        self, mock_get_load, mock_get_detail, mock_fetch_prefs, mock_call_groq
    ):
        from api.services.coach_service import analyze_single_activity
        import uuid

        mock_get_detail.return_value = {
            "activity": {
                "activity_id": 456,
                "name": "Rodaje Z2",
                "start_time": "2026-11-05 08:00:00",
                "sport": "running",
                "duration_sec": 3000,
                "moving_time": 3000,
                "distance_km": 10.0,
                "avg_speed_ms": 3.3333,
                "avg_hr": 145,
                "max_hr": 160,
                "avg_cadence": 174,
                "tss": 62,
                "if": 0.82,
                "ascent_m": 80,
            },
            "records": [],
            "time_in_hr_zones": {"Z1": {"min": 5, "pct": 10}, "Z2": {"min": 45, "pct": 90}, "Z3": {"min": 0, "pct": 0}},
            "hr_zone_ranges": {"Z1": [0, 135], "Z2": [136, 152]},
            "cardiac_drift_pct": 2.4,
            "enriched_context": {
                "temperature_avg_c": 16,
                "run_cadence_spm": 174,
                "stride_length_m": 1.15,
                "steps": 8700,
                "device_lthr": 168,
            },
            "laps": [
                {"number": 1, "duration_min": 25.0, "distance_km": 5.0, "avg_speed": 12.0, "avg_hr": 143},
                {"number": 2, "duration_min": 25.0, "distance_km": 5.0, "avg_speed": 12.0, "avg_hr": 147},
            ],
        }
        mock_get_load.return_value = {"current_ctl": 55, "current_atl": 60, "current_tsb": -5}
        mock_fetch_prefs.return_value = {
            "lthr": 168,
            "run_lthr": 178,
            "threshold_pace": 4.0,  # 4 m/s -> 4:10/km
            "athlete_context": "Disponibilidad lunes a viernes...",
            "athlete_goal": "Sub 40 en 10K",
        }
        mock_call_groq.return_value = "**Rodaje aeróbico bien controlado.**\n- Clave 1\n**Próxima sesión:** Descanso."

        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = ("Rodaje suave 50m", "Mantener Z2", "run", 50, 55)
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        res = asyncio.run(analyze_single_activity(mock_conn, str(uuid.uuid4()), 456))
        assert res["status"] == "ok"

        sent_messages = mock_call_groq.call_args.kwargs["messages"]
        user_prompt = sent_messages[1]["content"]
        json_part = user_prompt.split("DATOS DE LA ACTIVIDAD (JSON):\n")[1]
        payload = json.loads(json_part)

        # Planned workout is included
        assert payload["planned_workout"]["title"] == "Rodaje suave 50m"
        # No duplicate keys
        assert "zone_ranges" not in payload
        assert "cardiac_drift_pct" not in payload  # only inside summary_stats
        assert payload["summary_stats"]["cardiac_drift_pct"] == 2.4
        assert "avg_pace_sec_per_km" not in payload["summary_stats"]
        assert "moving_time_min" not in payload["summary_stats"]  # equal to duration_min
        assert "run_cadence_spm" not in payload.get("enriched_context", {})
        assert "device_lthr" not in payload.get("enriched_context", {})
        assert payload["enriched_context"]["temperature_avg_c"] == 16
        # Laps have avg_pace for running instead of avg_speed_kmh
        assert payload["laps"][0]["avg_pace"] == "5:00"
        assert "avg_speed_kmh" not in payload["laps"][0]
        # Empty Z3 zone dropped
        assert "Z3" not in payload["zone_distribution"]["hr"]
        # Weekly availability bio omitted from single activity context
        assert "athlete_profile" not in payload["athlete_context"]
        assert payload["athlete_context"]["threshold_pace"] == "4:10"
        # Running activity uses run_lthr instead of cycling lthr
        assert payload["athlete_context"]["lthr"] == 178

    def test_compute_running_gap_and_splits(self):
        from api.services.coach_service import _compute_running_gap_and_splits
        from datetime import datetime, timedelta

        t0 = datetime(2026, 11, 5, 8, 0, 0)
        # 2 km uphill at 5:00/km (3.333 m/s), +40 m per km (+4% grade)
        records = []
        for s in range(0, 601, 5):
            dist = s * (2000.0 / 600.0)
            alt = 10.0 + dist * 0.04
            records.append({
                "time": str(t0 + timedelta(seconds=s)),
                "distance": dist,
                "altitude": alt,
                "hr": 150,
                "lat": 43.31 + dist * 1e-5,
                "lng": -8.31,
            })

        gap_pace, splits = _compute_running_gap_and_splits(records, base_pace_sec=300.0)
        assert gap_pace is not None
        # At +4% uphill, GAP must be significantly faster than 5:00/km (< 4:30/km)
        m, sec = map(int, gap_pace.split(":"))
        assert m * 60 + sec < 270
        assert len(splits) == 2
        assert splits[0]["elev_diff_m"] > 30

    def test_compute_running_splits_ignores_pause(self):
        from api.services.coach_service import _compute_running_gap_and_splits
        from datetime import datetime, timedelta

        t = datetime(2026, 11, 5, 8, 0, 0)
        d = 0.0
        records = []
        # 1 km at 5:00/km (300s) with a 3-minute pause at 500m
        for step in range(60):
            records.append({
                "time": str(t),
                "distance": d,
                "altitude": 10.0,
                "hr": 150,
                "speed": 12.0,
            })
            t += timedelta(seconds=5)
            d += 1000.0 / 60.0
            if step == 30:
                t += timedelta(seconds=180)  # 3-minute pause

        records.append({
            "time": str(t),
            "distance": d,
            "altitude": 10.0,
            "hr": 150,
            "speed": 12.0,
        })

        _, splits = _compute_running_gap_and_splits(records)
        assert len(splits) == 1
        assert splits[0]["avg_pace"] == "5:00"

    @patch("api.services.coach_service._call_groq", new_callable=AsyncMock)
    @patch("api.services.coach_service.get_training_load")
    @patch("api.services.coach_service.fetch_user_preferences")
    @patch("api.services.coach_service.get_activity_detail")
    def test_analyze_strength_activity_payload(
        self, mock_get_detail, mock_fetch_prefs, mock_get_load, mock_call_groq, monkeypatch
    ):
        import uuid
        from api.services.coach_service import analyze_single_activity
        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        mock_get_detail.return_value = {
            "activity": {
                "name": "Fuerza",
                "sport": "strength_training",
                "start_time": "2026-11-09 18:00:00",
                "duration_sec": 3558,
                "moving_time": 3558,
                "distance_km": 0.0,
                "ascent_m": 0,
                "calories": 351,
                "avg_hr": 101,
                "max_hr": 166,
                "min_hr": 71,
                "tss": 36,
            },
            "records": [{"time": "2026-11-09 18:00:00", "hr": 101}],
            "time_in_power_zones": {"Z1": {"min": 0.0, "pct": 0.0}},
            "time_in_hr_zones": {
                "Z1": {"min": 42.0, "pct": 70.0},
                "Z2": {"min": 12.0, "pct": 20.0},
                "Z3": {"min": 6.0, "pct": 10.0},
            },
            "enriched_context": {
                "training_effect": 1.1,
                "anaerobic_training_effect": 0.7,
                "moderate_intensity_min": 38,
                "vigorous_intensity_min": 19,
                "temperature_avg_c": 24.0,
            },
            "laps": [],
        }
        mock_get_load.return_value = {"current_ctl": 31, "current_atl": 37, "current_tsb": -6}
        mock_fetch_prefs.return_value = {
            "ftp": 230,
            "lthr": 166,
            "athlete_goal": "Ultra 500 km en mayo",
        }
        mock_call_groq.return_value = "Buena sesión de fuerza.\n\n**Próxima sesión:** Rodaje suave."

        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = ("Strength Training", "60-minute class", "strength", 60, 50)
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        res = asyncio.run(analyze_single_activity(mock_conn, str(uuid.uuid4()), 1260))
        assert res["status"] == "ok"

        sent_messages = mock_call_groq.call_args.kwargs["messages"]
        user_prompt = sent_messages[1]["content"]
        assert "Sesión de Fuerza / Gimnasio" in user_prompt
        json_part = user_prompt.split("DATOS DE LA ACTIVIDAD (JSON):\n")[1]
        payload = json.loads(json_part)

        stats = payload["summary_stats"]
        assert "distance_km" not in stats
        assert "ascent_m" not in stats
        assert "avg_power" not in stats
        assert stats["avg_hr"] == 101
        assert stats["max_hr"] == 166
        assert stats["min_hr"] == 71
        assert stats["calories_kcal"] == 351
        assert stats["aerobic_training_effect"] == 1.1
        assert stats["anaerobic_training_effect"] == 0.7
        assert stats["moderate_intensity_min"] == 38
        assert stats["vigorous_intensity_min"] == 19
        assert "power" not in payload["zone_distribution"]
        assert "ftp" not in payload["athlete_context"]


class TestWeeklyReportChain:
    """Tests for the Plan -> Report chained weekly coach flow and 7-day plan vs. actual context."""

    def test_load_weekly_coach_persona_reads_file(self):
        from api.services.coach_service import _load_weekly_coach_persona
        persona = _load_weekly_coach_persona()
        assert "rIAcardo" in persona
        assert "next_7_days_plan" in persona
        assert "180–250 palabras" not in persona

    def test_prune_empty_handles_numpy_arrays_and_scalars(self):
        import numpy as np
        from api.services.coach_service import _prune_empty
        cleaned = _prune_empty({
            "empty_arr": np.array([]),
            "filled_arr": np.array([1, 2]),
            "scalar": np.float64(42.5),
            "empty_dict": {},
            "none_val": None,
        })
        assert cleaned == {"filled_arr": [1, 2], "scalar": 42.5}
        assert json.dumps(cleaned) == '{"filled_arr": [1, 2], "scalar": 42.5}'

    @patch("api.services.analysis_service.get_activities_list")
    def test_get_last_7_days_plan_vs_actual_builds_daily_comparison(self, mock_get_activities):
        from datetime import date
        from api.services.coach_service import _get_last_7_days_plan_vs_actual

        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = [
            (date(2026, 12, 24), "Series Umbral Z4", "ride", 75, 85),
            (date(2026, 12, 26), "Rodaje Z2", "run", 50, 45),
        ]
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        mock_get_activities.return_value = [
            {"date": "2026-12-24", "sport": "cycling", "duration_min": 78, "distance_km": 38.2, "tss": 88, "avg_hr": 152, "start_time": "2026-12-24T08:00:00"},
            {"date": "2026-12-28", "sport": "running", "duration_min": 42, "distance_km": 8.5, "tss": 40, "avg_hr": 144, "start_time": "2026-12-28T09:00:00"},
        ]

        res = _get_last_7_days_plan_vs_actual(mock_conn, "u1", end_date=date(2026, 12, 29))
        assert res["start_date"] == "2026-12-23"
        assert res["end_date"] == "2026-12-29"
        assert res["planned_tss"] == 130
        assert res["actual_tss"] == 128
        assert res["compliance_pct"] == 98
        assert len(res["days"]) == 7

        by_date = {d["date"]: d for d in res["days"]}
        assert by_date["2026-12-24"]["status"] == "completed"
        assert by_date["2026-12-26"]["status"] == "missed"
        assert by_date["2026-12-28"]["status"] == "extra"
        assert by_date["2026-12-29"]["status"] == "rest"

    @patch("api.services.coach_service._get_last_7_days_plan_vs_actual")
    @patch("api.services.coach_service._call_groq", new_callable=AsyncMock)
    @patch("api.services.coach_service.fetch_user_preferences")
    @patch("api.services.analysis_service.get_comprehensive_report_data")
    def test_generate_report_chains_plan_before_report(
        self, mock_get_comprehensive, mock_fetch_prefs, mock_call_groq, mock_last_7, monkeypatch
    ):
        import uuid
        from api.services.coach_service import generate_coach_report

        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        mock_fetch_prefs.return_value = {
            "athlete_context": "Disponible martes, jueves y fin de semana",
            "athlete_goal": "Gran Fondo en junio",
        }
        mock_get_comprehensive.return_value = {
            "training_load": {"current_ctl": 54, "current_atl": 68, "current_tsb": -14, "last_7_days_tss": 395, "last_7_days_time_min": 460},
            "mmp_curve": {"mmp_curve": {}, "ftp": 285},
            "efficiency_factor": {"dates": ["2026-12-20"], "values": [1.45]},
            "vo2max_history": {"current": 54.0},
            "volume": {"labels": ["S51"], "tss": [395], "hours": [7.7]},
            "intensity_distribution": {"power": {"Z2": {"pct": 65}}},
            "recent_activities": [],
            "sport_breakdown": {"cycling": {"sessions": 3, "tss": 290}, "running": {"sessions": 2, "tss": 105}},
            "load_balance": {"rest_days_last_28": 4, "weekly_monotony": 1.8},
            "thresholds": {"ftp_current": 285, "lthr": 168, "threshold_pace_ms": 3.8},
            "compliance": [],
        }
        mock_last_7.return_value = {
            "start_date": "2026-12-23",
            "end_date": "2026-12-29",
            "planned_tss": 430,
            "actual_tss": 395,
            "compliance_pct": 92,
            "total_duration_min": 460,
            "days": [{"date": "2026-12-24", "weekday": "jueves", "status": "completed"}],
        }

        plan_json = json.dumps({
            "workouts": [
                {
                    "date": "2026-12-30",
                    "title": "Descanso",
                    "description": "Recuperación total",
                    "type": "rest",
                    "duration": 0,
                    "tss": 0,
                },
                {
                    "date": "2026-12-31",
                    "title": "4x4 Umbral Z4",
                    "description": "Bloques en Z4 cerca del FTP",
                    "type": "ride",
                    "duration": 75,
                    "tss": 85,
                    "steps": [
                        {"kind": "warmup", "duration_sec": 900, "target": {"metric": "power", "zone": "Z2"}},
                        {"kind": "repeat", "iterations": 4, "steps": [
                            {"kind": "interval", "duration_sec": 240, "target": {"metric": "power", "zone": "Z4"}},
                            {"kind": "recovery", "duration_sec": 180, "target": {"metric": "power", "zone": "Z1"}},
                        ]},
                        {"kind": "cooldown", "duration_sec": 600, "target": {"metric": "power", "zone": "Z1"}},
                    ],
                },
            ]
        })
        report_md = "# Semana sólida de base\n\n> **Estado:** CTL 54 · TSB -14\n\n## Tu plan para los próximos 7 días\n\n| Día | Sesión | Duración | TSS | Objetivo |\n|---|---|---:|---:|---|\n| Mar 31 | 4x4 Umbral Z4 | 75 min | 85 | Estímulo FTP |"
        mock_call_groq.side_effect = [plan_json, report_md]

        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = [None]
        mock_cursor.fetchall.return_value = []
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with patch("api.services.coach_service.is_garmin_workouts_sync_enabled", return_value=False):
            result = asyncio.run(generate_coach_report(mock_conn, str(uuid.uuid4())))

        assert result["status"] == "ok"
        assert result["workouts_synced"] == 2
        assert "Semana sólida de base" in result["report"]
        assert mock_call_groq.call_count == 2

        # Call 1 must be the JSON plan generation with thresholds and last_7_days
        first_call = mock_call_groq.call_args_list[0].kwargs
        assert first_call["response_format"] == {"type": "json_object"}
        assert "ftp_current" in first_call["messages"][1]["content"]
        assert "ÚLTIMOS 7 DÍAS (PLAN VS. REAL)" in first_call["messages"][1]["content"]

        # Call 2 must be the narrative report with weekly persona + last_7_days + next_7_days_plan
        second_call = mock_call_groq.call_args_list[1].kwargs
        assert second_call.get("response_format") is None
        assert "next_7_days_plan" in second_call["messages"][0]["content"]
        report_prompt = second_call["messages"][1]["content"]
        json_block = report_prompt.split("--- DATOS DE RENDIMIENTO Y PLAN (JSON) ---\n")[1].split("\n\n--- CONTEXTO DEL ATLETA ---")[0]
        payload = json.loads(json_block)
        assert "last_7_days" in payload
        assert payload["last_7_days"]["compliance_pct"] == 92
        assert len(payload["next_7_days_plan"]) == 2
        assert payload["next_7_days_plan"][1]["title"] == "4x4 Umbral Z4"

    @patch("api.services.coach_service._get_last_7_days_plan_vs_actual", return_value=None)
    @patch("api.services.coach_service._call_groq", new_callable=AsyncMock)
    @patch("api.services.coach_service.fetch_user_preferences")
    @patch("api.services.analysis_service.get_comprehensive_report_data")
    def test_generate_report_degrades_gracefully_when_plan_fails(
        self, mock_get_comprehensive, mock_fetch_prefs, mock_call_groq, _mock_last_7, monkeypatch
    ):
        import uuid
        from api.services.coach_service import generate_coach_report

        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        mock_fetch_prefs.return_value = {"athlete_context": "Libre", "athlete_goal": "Mejorar 10k"}
        mock_get_comprehensive.return_value = {
            "training_load": {"current_ctl": 40, "current_atl": 42, "current_tsb": -2},
            "mmp_curve": {},
            "efficiency_factor": {},
            "vo2max_history": {},
            "volume": {},
            "recent_activities": [],
            "sport_breakdown": {"running": {"sessions": 3, "tss": 150}},
        }
        mock_call_groq.side_effect = [RuntimeError("Groq timeout"), "# Semana de rodaje\n\nTodo estable."]

        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = [None]
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        result = asyncio.run(generate_coach_report(mock_conn, str(uuid.uuid4())))
        assert result["status"] == "ok"
        assert result["workouts_synced"] == 0
        assert "Semana de rodaje" in result["report"]
        second_prompt = mock_call_groq.call_args_list[1].kwargs["messages"][1]["content"]
        json_block = second_prompt.split("--- DATOS DE RENDIMIENTO Y PLAN (JSON) ---\n")[1].split("\n\n--- CONTEXTO DEL ATLETA ---")[0]
        payload = json.loads(json_block)
        assert "next_7_days_plan" not in payload
        assert "last_7_days" not in payload


class TestAnalyzePeriod:
    @patch("api.services.coach_service._call_groq")
    @patch("api.services.coach_service._build_period_analysis_payload")
    def test_analyze_period_running_focus_sends_payload_and_returns_markdown(
        self, mock_build_payload, mock_call_groq, monkeypatch
    ):
        from api.services.coach_service import analyze_period

        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        mock_build_payload.return_value = {
            "period_months": 6,
            "focus": "running",
            "athlete_goal": "Mantener forma corriendo",
            "thresholds": {"lthr": 166, "run_lthr": 178},
            "training_load": {"ctl_start": 40, "ctl_end": 52},
            "monthly_volume_total": [{"month": "2026-12", "tss": 450, "hours": 14.0}],
            "running": {
                "summary": {"total_runs": 12, "current_ef": 1.27, "cruise_hr_delta": -11.0},
                "monthly": [],
                "recurring_routes": [],
            },
        }
        mock_call_groq.return_value = "### Clara mejora aeróbica en carrera\n\n> - **Evolución clave:** EF sube a 1.27."

        res = asyncio.run(analyze_period(MagicMock(), "u1", months=6, focus="running"))
        assert res["status"] == "ok"
        assert res["months"] == 6
        assert res["focus"] == "running"
        assert "Clara mejora aeróbica" in res["analysis"]
        sent_user = mock_call_groq.call_args.kwargs["messages"][1]["content"]
        assert '"focus": "running"' in sent_user
        assert '"current_ef": 1.27' in sent_user

    @patch("api.services.coach_service._call_groq")
    @patch("api.services.coach_service._build_period_analysis_payload")
    def test_analyze_period_returns_error_when_running_has_no_data(
        self, mock_build_payload, mock_call_groq, monkeypatch
    ):
        from api.services.coach_service import analyze_period

        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        mock_build_payload.return_value = {
            "period_months": 3,
            "focus": "running",
            "monthly_volume_total": [{"month": "2026-12", "tss": 300, "hours": 10.0}],
            "running": {"has_data": False},
        }
        res = asyncio.run(analyze_period(MagicMock(), "u1", months=3, focus="running"))
        assert "error" in res
        mock_call_groq.assert_not_called()
