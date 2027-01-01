"""Tests for longitudinal running evolution analytics."""
from api.services.core_calculations import compute_hr_zones_from_lthr
from api.services.running_evolution import (
    analyze_running_session,
    build_running_evolution_report,
)


def _make_flat_records(n_points: int, speed: float, hr: float, cadence: float = 166.0):
    return [
        {
            "speed": speed,
            "heart_rate": hr,
            "altitude": 10.0,
            "distance": i * 10.0,
            "cadence": cadence,
        }
        for i in range(n_points)
    ]


class TestRunningEvolution:
    def test_empty_input_returns_has_data_false(self):
        report = build_running_evolution_report([])
        assert report["has_data"] is False
        assert report["sessions"] == []
        assert report["monthly"] == []
        assert report["recurring_routes"] == []

    def test_analyze_session_computes_ef_zones_decoupling_and_cadence(self):
        zones = compute_hr_zones_from_lthr(178, is_running=True)  # Z2 up to 157
        # 200 samples steady flat run: 3.12 m/s (5:20/km) at 148 bpm -> EF = (3.12 * 60) / 148 = 1.265
        records = _make_flat_records(200, speed=3.12, hr=148.0, cadence=166.0)
        act = {
            "activity_id": 101,
            "date": "2026-12-10",
            "total_distance": 10000.0,
            "moving_time": 3200.0,
            "total_ascent": 25.0,
            "avg_speed": 3.125,
            "avg_heart_rate": 148.0,
            "session_data": {
                "name": "Oleiros Carrera",
                "averageRunCadence": 166.0,
                "startLatitude": 43.313,
                "startLongitude": -8.358,
            },
        }
        res = analyze_running_session(act, records, zones)
        assert res["cadence_locked"] is False
        assert res["ef"] == 1.265
        assert res["z1_z2_pct"] == 100.0
        assert res["decoupling_pct"] == 0.0
        assert res["cadence_spm"] == 166.0

    def test_evolution_tracks_ef_gain_fixed_pace_hr_drop_and_recurring_routes(self):
        zones = compute_hr_zones_from_lthr(178, is_running=True)
        # Simulate 6 runs on the exact same flat route: 3 in Sept (160 bpm) and 3 in Dec (147 bpm) at 3.10 m/s
        raw_specs = [
            (1, "2026-09-05", 3.10, 162.0, 25.0, 43.313, -8.358),
            (2, "2026-09-14", 3.10, 160.0, 28.0, 43.313, -8.358),
            (3, "2026-09-25", 3.12, 158.0, 22.0, 43.313, -8.358),
            (4, "2026-12-03", 3.12, 148.0, 24.0, 43.313, -8.358),
            (5, "2026-12-12", 3.15, 146.0, 26.0, 43.313, -8.358),
            (6, "2026-12-20", 3.15, 145.0, 25.0, 43.313, -8.358),
        ]
        analyses = []
        for aid, dt, spd, hr, asc, lat, lon in raw_specs:
            act = {
                "activity_id": aid,
                "date": dt,
                "total_distance": 11000.0,
                "moving_time": 11000.0 / spd,
                "total_ascent": asc,
                "avg_speed": spd,
                "avg_heart_rate": hr,
                "session_data": {
                    "name": "Oleiros Carrera",
                    "averageRunCadence": 166.0,
                    "startLatitude": lat,
                    "startLongitude": lon,
                },
            }
            analyses.append(analyze_running_session(act, _make_flat_records(180, spd, hr), zones))

        report = build_running_evolution_report(analyses)
        assert report["has_data"] is True
        assert report["summary"]["total_runs"] == 6
        assert report["summary"]["total_km"] == 66.0
        # EF improved markedly from Sept to Dec
        assert report["summary"]["current_ef"] > report["summary"]["baseline_ef"]
        assert report["summary"]["ef_change_pct"] > 8.0
        # Flat cruise HR dropped ~13-14 bpm between Sept and Dec
        assert report["summary"]["cruise_pace_band"] is not None
        assert report["summary"]["cruise_hr_delta"] <= -10.0

        # Monthly breakdown has both months with flat_cruise_hr
        assert [m["month"] for m in report["monthly"]] == ["2026-09", "2026-12"]
        assert report["monthly"][0]["flat_cruise_hr"] == 160.0
        assert report["monthly"][1]["flat_cruise_hr"] < 148.0

        # Recurring route clustered all 6 flat Oleiros runs
        assert len(report["recurring_routes"]) == 1
        route = report["recurring_routes"][0]
        assert route["run_count"] == 6
        assert route["terrain"] == "llano"
        assert route["hr_delta"] <= -12.0
        assert route["ef_delta_pct"] > 8.0

    def test_cadence_locked_run_excluded_from_ef_and_hr(self):
        zones = compute_hr_zones_from_lthr(178, is_running=True)
        locked_records = _make_flat_records(160, speed=3.1, hr=165.0, cadence=82.5)
        act = {
            "activity_id": 99,
            "date": "2026-11-10",
            "total_distance": 10000.0,
            "moving_time": 3225.0,
            "total_ascent": 20.0,
            "avg_speed": 3.1,
            "avg_heart_rate": 165.0,
            "session_data": {},
        }
        res = analyze_running_session(act, locked_records, zones)
        assert res["cadence_locked"] is True
        assert res["ef"] is None
        assert res["avg_hr"] is None
