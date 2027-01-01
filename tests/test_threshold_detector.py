"""Tests for deterministic threshold change detection and suggestion lifecycle."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from api.services.threshold_detector import (
    accept_threshold_suggestion,
    best_rolling_minute_mean,
    compute_gap_speed,
    detect_ftp_suggestion,
    detect_lthr_suggestion,
    detect_threshold_pace_suggestion,
    dismiss_threshold_suggestion,
    evaluate_threshold_suggestions,
    format_pace_ms,
    is_cadence_locked,
    summarize_activity_streams,
)


class TestPureThresholdDetectors:
    def test_best_rolling_minute_mean_window_and_coverage(self):
        # 30 minutes: first 10 at 150, last 20 at 180
        mins = {m: (150.0 if m < 10 else 180.0) for m in range(30)}
        val, start = best_rolling_minute_mean(mins, 20)
        assert val == 180.0
        assert start == 10

        # Missing too many minutes (< 85% coverage) returns None
        sparse = {m: 180.0 for m in range(0, 20, 2)}
        assert best_rolling_minute_mean(sparse, 20) is None

    def test_cadence_lock_detection(self):
        # 150 samples where HR matches 2x per-leg cadence within 1 bpm -> locked
        locked = [(164.0, 82.0)] * 150
        assert is_cadence_locked(locked) is True

        # Genuine physiological separation -> not locked
        clean = [(148.0, 83.0)] * 150
        assert is_cadence_locked(clean) is False

    def test_gap_speed_adjusts_uphill_and_downhill(self):
        flat = compute_gap_speed(3.5, 0.0)
        up = compute_gap_speed(3.5, 0.05)
        down = compute_gap_speed(3.5, -0.04)
        assert flat == 3.5
        assert up > flat
        assert down < flat

    def test_detect_ftp_upward_and_ignore_small_noise(self):
        # 20m at 300 W -> 285 W estimated vs 270 W current (+5.5%)
        sug = detect_ftp_suggestion(
            [{"activity_id": 10, "date": "2026-11-10", "best_20m_power": 300.0}],
            current_ftp=270,
        )
        assert sug is not None
        assert sug["metric"] == "ftp"
        assert sug["suggested_value"] == 285.0
        assert sug["confidence"] == "high"
        assert sug["source_activity_id"] == 10

        # Only +3 W difference (< 3% and < 6 W) -> no suggestion
        assert detect_ftp_suggestion(
            [{"activity_id": 11, "date": "2026-11-11", "best_20m_power": 287.0}],
            current_ftp=270,
        ) is None

    def test_detect_running_lthr_from_hard_30m_effort(self):
        # 30 min at 182.6 bpm -> ~179 bpm estimated vs fallback 166 bpm
        sug = detect_lthr_suggestion(
            [
                {
                    "activity_id": 1248,
                    "date": "2026-10-18",
                    "duration_sec": 2280,
                    "avg_hr": 181.0,
                    "best_30m_hr": 182.6,
                    "best_20m_hr": 183.8,
                    "cadence_locked": False,
                }
            ],
            current_lthr=None,
            metric="run_lthr",
            fallback_lthr=166,
        )
        assert sug is not None
        assert sug["metric"] == "run_lthr"
        assert 177 <= sug["suggested_value"] <= 180
        assert sug["confidence"] == "high"

    def test_detect_lthr_skips_cadence_locked_runs(self):
        sug = detect_lthr_suggestion(
            [
                {
                    "activity_id": 99,
                    "date": "2026-11-01",
                    "duration_sec": 2400,
                    "avg_hr": 180.0,
                    "best_30m_hr": 182.0,
                    "cadence_locked": True,
                }
            ],
            current_lthr=165,
            metric="run_lthr",
        )
        assert sug is None

    def test_detect_threshold_pace_direct_and_ef_projection(self):
        # 1) Direct: 30m GAP at 3.80 m/s (4:23/km) with HR 178 (>= 94% of 178)
        direct = detect_threshold_pace_suggestion(
            [
                {
                    "activity_id": 1248,
                    "date": "2026-10-18",
                    "duration_sec": 2280,
                    "best_30m_gap": {"gap_ms": 3.80, "avg_hr": 178.0},
                }
            ],
            current_tp_ms=1000.0 / 290.0,  # 4:50/km
            effective_run_lthr=178.0,
        )
        assert direct is not None
        assert direct["confidence"] == "high"
        assert format_pace_ms(direct["suggested_value"]) == "4:30/km"

        # 2) Indirect EF projection: 5 steady runs at EF 1.27 with LTHR 178 -> ~4:36/km vs 4:50/km
        now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
        steady_runs = [
            {
                "activity_id": 200 + i,
                "date": f"2026-12-{10 + i:02d}",
                "duration_sec": 3000,
                "steady_ef": 1.27,
            }
            for i in range(5)
        ]
        indirect = detect_threshold_pace_suggestion(
            steady_runs,
            current_tp_ms=1000.0 / 290.0,
            effective_run_lthr=178.0,
            now=now,
        )
        assert indirect is not None
        assert indirect["confidence"] == "medium"
        assert indirect["suggested_value"] > 3.55  # faster than 4:41/km

    def test_summarize_activity_streams_extracts_peaks(self):
        t0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        records = []
        for s in range(0, 2100, 10):  # 35 min
            records.append({
                "timestamp": t0 + timedelta(seconds=s),
                "heart_rate": 178,
                "speed": 3.7,
                "altitude": 50.0,
                "distance": s * 3.7,
                "cadence": 168,
            })
        summary = summarize_activity_streams(
            {"activity_id": 1, "date": "2026-12-01", "sport": "running", "duration_sec": 2100},
            records,
        )
        assert summary["cadence_locked"] is False
        assert summary["best_30m_hr"] == 178.0
        assert summary["best_30m_gap"] is not None
        assert abs(summary["best_30m_gap"]["gap_ms"] - 3.7) < 0.05


class TestThresholdSuggestionPersistence:
    def test_accept_run_lthr_updates_prefs_and_recalculates_zones(self):
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = (
            7, "run_lthr", 166.0, 178.0, "high", "Motivo", 1248, "PENDING", "2026-12-31", None
        )
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with patch("api.services.threshold_detector.update_settings") as mock_update:
            res = accept_threshold_suggestion(mock_conn, "u1", 7, recalc_zones=True)

        assert res is not None
        assert res["suggestion"]["status"] == "ACCEPTED"
        mock_update.assert_called_once()
        _, _, updates = mock_update.call_args.args
        assert updates["run_lthr"] == 178
        assert len(updates["run_hr_zones"]) == 5
        assert updates["run_hr_zones"][3]["max"] == 178
        assert updates["run_hr_zones"][4]["min"] == 179

    def test_dismiss_marks_row_and_returns_boolean(self):
        mock_cursor = MagicMock()
        mock_cursor.rowcount = 1
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        assert dismiss_threshold_suggestion(mock_conn, "u1", 7) is True
        mock_conn.commit.assert_called_once()

    def test_evaluate_creates_notification_and_respects_dismiss_cooldown(self):
        t0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
        rec_rows = [
            (55, t0 + timedelta(seconds=s), 182, None, 3.75, 10.0, s * 3.75, 168)
            for s in range(0, 2100, 15)
        ]

        mock_cursor = MagicMock()
        # 1) activities query, 2) records query, 3) list existing pending,
        # 4) recent dismissed (already dismissed run_lthr at 178), 5) final list pending
        mock_cursor.fetchall.side_effect = [
            [(55, t0, "running", 2100, 180.0, None, {"name": "Test 35m"})],
            rec_rows,
            [],
            [("run_lthr", 178.0)],
            [
                (
                    1, "threshold_pace", 3.448, 3.656, "high", "Motivo", 55,
                    "PENDING", "2026-12-31", None
                )
            ],
        ]
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        prefs = {"lthr": 166, "threshold_pace": 1000.0 / 290.0}
        with patch("api.services.analysis_service.fetch_user_preferences", return_value=prefs), \
             patch("api.services.threshold_detector.create_notification") as mock_notify:
            pending = evaluate_threshold_suggestions(mock_conn, "u1", notify=True)

        assert len(pending) == 1
        assert pending[0]["metric"] == "threshold_pace"
        # Notification fired for threshold_pace, while run_lthr was suppressed by cooldown
        mock_notify.assert_called_once()
        assert mock_notify.call_args.kwargs["type_"] == "threshold"
        assert mock_notify.call_args.kwargs["link"] == "/atleta"
        assert "Ritmo Umbral" in mock_notify.call_args.kwargs["message"]
        assert "LTHR Carrera" not in mock_notify.call_args.kwargs["message"]
