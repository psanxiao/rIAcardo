"""
Pure compiler that translates rIAcardo's intermediate WorkoutStructure DSL and
athlete preferences into Garmin Connect typed workout payloads
(CyclingWorkout / RunningWorkout from garminconnect.workout).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from garminconnect.workout import (
    ConditionType,
    CyclingWorkout,
    ExecutableStep,
    RunningWorkout,
    SportType,
    StepType,
    TargetType,
    WorkoutSegment,
    create_repeat_group,
)

from api.services.core_calculations import (
    DEFAULT_FTP,
    DEFAULT_HR_MAX,
    DEFAULT_LTHR,
    DEFAULT_THRESHOLD_PACE,
    compute_hr_zones_from_lthr,
    resolve_lthr_for_sport,
)
from api.services.workout_structure import (
    WorkoutRepeat,
    WorkoutStep,
    WorkoutStructure,
    is_garmin_supported_sport,
    normalize_workout_structure,
)

# Running pace zone percentages relative to threshold pace (m/s)
# Higher m/s = faster pace.
RUNNING_PACE_ZONE_FACTORS = {
    "Z1": (0.70, 0.79),
    "Z2": (0.79, 0.87),
    "Z3": (0.87, 0.94),
    "Z4": (0.94, 1.01),
    "Z5": (1.01, 1.12),
}

# Cycling Coggan power zone percentages relative to FTP
CYCLING_POWER_ZONE_FACTORS = {
    "Z1": (0.35, 0.55),
    "Z2": (0.56, 0.75),
    "Z3": (0.76, 0.90),
    "Z4": (0.91, 1.05),
    "Z5": (1.06, 1.20),
    "Z6": (1.21, 1.50),
    "Z7": (1.51, 1.85),
}

# Friel HR zone percentages relative to LTHR
HR_ZONE_FACTORS = {
    "Z1": (0.65, 0.84),
    "Z2": (0.85, 0.89),
    "Z3": (0.90, 0.94),
    "Z4": (0.95, 1.00),
    "Z5": (1.01, 1.10),
}

_STEP_TYPE_MAP = {
    "warmup": (StepType.WARMUP, "warmup", 1),
    "cooldown": (StepType.COOLDOWN, "cooldown", 2),
    "interval": (StepType.INTERVAL, "interval", 3),
    "active": (StepType.INTERVAL, "interval", 3),
    "recovery": (StepType.RECOVERY, "recovery", 4),
}

_ZONE_RANGE_RE = re.compile(r"^Z([1-7])(?:-Z([1-7]))?$")


def _extract_zones_dict(raw_zones: Any) -> dict[str, tuple[float, float]]:
    """Normalizes power_zones / hr_zones stored as list[dict] or dict[str, tuple]."""
    out: dict[str, tuple[float, float]] = {}
    if isinstance(raw_zones, list):
        for z in raw_zones:
            if not isinstance(z, dict):
                continue
            name = str(z.get("name", "")).upper().strip()
            lo = z.get("min")
            hi = z.get("max")
            if name and lo is not None and hi is not None:
                try:
                    out[name] = (float(lo), float(hi))
                except (TypeError, ValueError):
                    pass
    elif isinstance(raw_zones, dict):
        for name, bounds in raw_zones.items():
            if isinstance(bounds, (list, tuple)) and len(bounds) == 2:
                try:
                    out[str(name).upper().strip()] = (float(bounds[0]), float(bounds[1]))
                except (TypeError, ValueError):
                    pass
    return out


def _parse_zone_span(zone_label: str, max_zone: int) -> Optional[tuple[str, str]]:
    m = _ZONE_RANGE_RE.match(zone_label.strip().upper())
    if not m:
        return None
    z1 = min(int(m.group(1)), max_zone)
    z2 = min(int(m.group(2)), max_zone) if m.group(2) else z1
    lo, hi = min(z1, z2), max(z1, z2)
    return f"Z{lo}", f"Z{hi}"


def _resolve_power_range(zone_label: str, prefs: dict) -> Optional[tuple[float, float]]:
    ftp = float(prefs.get("ftp") or DEFAULT_FTP)
    if ftp <= 0:
        return None
    span = _parse_zone_span(zone_label, max_zone=7)
    if not span:
        return None
    z_lo, z_hi = span
    custom = _extract_zones_dict(prefs.get("power_zones") or prefs.get("power_zones_custom"))

    if z_lo in custom and z_hi in custom:
        low = custom[z_lo][0]
        high = custom[z_hi][1]
    else:
        low = round(ftp * CYCLING_POWER_ZONE_FACTORS[z_lo][0])
        high = round(ftp * CYCLING_POWER_ZONE_FACTORS[z_hi][1])

    # Avoid Garmin watch displaying 0 W or 9999 W on Z1 / Z7 extremes
    if low <= 0:
        low = max(50.0, round(ftp * 0.35))
    if high >= 2500:
        high = round(ftp * 1.85)
    if low >= high:
        high = low + 15.0
    return float(round(low)), float(round(high))


def _resolve_hr_range(zone_label: str, prefs: dict, is_cycling: bool = True) -> Optional[tuple[float, float]]:
    sport = "cycling" if is_cycling else "running"
    lthr = float(resolve_lthr_for_sport(prefs, sport, default=DEFAULT_LTHR))
    hr_max = float(prefs.get("hr_max") or DEFAULT_HR_MAX)
    if lthr <= 0:
        return None
    span = _parse_zone_span(zone_label, max_zone=5)
    if not span:
        return None
    z_lo, z_hi = span

    if not is_cycling:
        custom = _extract_zones_dict(prefs.get("run_hr_zones"))
        if not custom and prefs.get("run_lthr"):
            custom = _extract_zones_dict(compute_hr_zones_from_lthr(int(round(lthr)), is_running=True))
        if not custom:
            custom = _extract_zones_dict(prefs.get("hr_zones") or prefs.get("hr_zones_custom"))
    else:
        custom = _extract_zones_dict(prefs.get("hr_zones") or prefs.get("hr_zones_custom"))

    if z_lo in custom and z_hi in custom:
        low = custom[z_lo][0]
        high = custom[z_hi][1]
    else:
        low = round(lthr * HR_ZONE_FACTORS[z_lo][0])
        high = round(lthr * HR_ZONE_FACTORS[z_hi][1])

    if low < 80:
        low = max(85.0, round(lthr * 0.65))
    if high > hr_max:
        high = hr_max
    if low >= high:
        high = min(hr_max, low + 8.0)
    return float(round(low)), float(round(high))


def _resolve_pace_range(zone_label: str, prefs: dict) -> Optional[tuple[float, float]]:
    """
    Returns (slow_mps, fast_mps) in meters/second for Garmin TargetType.PACE_ZONE.
    """
    tp = float(prefs.get("threshold_pace") or DEFAULT_THRESHOLD_PACE)
    if tp <= 0:
        return None
    span = _parse_zone_span(zone_label, max_zone=5)
    if not span:
        return None
    z_lo, z_hi = span
    slow = round(tp * RUNNING_PACE_ZONE_FACTORS[z_lo][0], 2)
    fast = round(tp * RUNNING_PACE_ZONE_FACTORS[z_hi][1], 2)
    if slow >= fast:
        fast = round(slow + 0.15, 2)
    return float(slow), float(fast)


def _resolve_step_target(
    step: WorkoutStep,
    is_cycling: bool,
    prefs: dict,
    preferred_metric: str,
) -> tuple[dict[str, Any], Optional[float], Optional[float]]:
    """
    Computes Garmin (targetType dict, targetValueOne, targetValueTwo) for a step.
    """
    no_target = {
        "workoutTargetTypeId": TargetType.NO_TARGET,
        "workoutTargetTypeKey": "no.target",
    }
    t = step.target
    if not t or t.metric == "none":
        return no_target, None, None

    # Honor user's preferred metric when a zone label is provided (e.g. cyclist
    # without power meter choosing 'hr', or runner preferring 'hr' over 'pace').
    effective_metric = t.metric
    if t.zone is not None:
        if is_cycling and preferred_metric == "hr":
            effective_metric = "hr"
        elif not is_cycling and preferred_metric == "hr":
            effective_metric = "hr"
        elif is_cycling and effective_metric == "pace":
            effective_metric = preferred_metric if preferred_metric in ("power", "hr") else "power"
        elif not is_cycling and effective_metric == "power":
            effective_metric = preferred_metric if preferred_metric in ("pace", "hr") else "pace"

    low: Optional[float] = None
    high: Optional[float] = None

    if t.min is not None and t.max is not None and effective_metric == t.metric:
        low, high = float(t.min), float(t.max)
    elif t.zone:
        if effective_metric == "power":
            bounds = _resolve_power_range(t.zone, prefs)
        elif effective_metric == "pace":
            bounds = _resolve_pace_range(t.zone, prefs)
        elif effective_metric == "hr":
            bounds = _resolve_hr_range(t.zone, prefs, is_cycling=is_cycling)
        else:
            bounds = None
        if bounds:
            low, high = bounds

    if low is None or high is None or low <= 0 or high <= 0:
        return no_target, None, None

    if low > high:
        low, high = high, low

    if effective_metric == "power":
        return (
            {"workoutTargetTypeId": TargetType.POWER_ZONE, "workoutTargetTypeKey": "power.zone"},
            round(low, 0),
            round(high, 0),
        )
    if effective_metric == "pace":
        return (
            {"workoutTargetTypeId": TargetType.PACE_ZONE, "workoutTargetTypeKey": "pace.zone"},
            round(low, 2),
            round(high, 2),
        )
    if effective_metric == "hr":
        return (
            {"workoutTargetTypeId": TargetType.HEART_RATE_ZONE, "workoutTargetTypeKey": "heart.rate.zone"},
            round(low, 0),
            round(high, 0),
        )
    return no_target, None, None


def _compile_executable_step(
    step: WorkoutStep,
    step_order: int,
    is_cycling: bool,
    prefs: dict,
    preferred_metric: str,
    child_step_id: Optional[int] = None,
) -> ExecutableStep:
    st_id, st_key, st_disp = _STEP_TYPE_MAP.get(step.kind, _STEP_TYPE_MAP["active"])

    if step.distance_m and not step.duration_sec:
        end_cond = {
            "conditionTypeId": ConditionType.DISTANCE,
            "conditionTypeKey": "distance",
            "displayOrder": 3,
            "displayable": True,
        }
        end_val = float(step.distance_m)
    else:
        end_cond = {
            "conditionTypeId": ConditionType.TIME,
            "conditionTypeKey": "time",
            "displayOrder": 2,
            "displayable": True,
        }
        end_val = float(step.duration_sec or 300)

    target_type, val_one, val_two = _resolve_step_target(step, is_cycling, prefs, preferred_metric)

    kwargs: dict[str, Any] = {
        "stepOrder": step_order,
        "stepType": {"stepTypeId": st_id, "stepTypeKey": st_key, "displayOrder": st_disp},
        "endCondition": end_cond,
        "endConditionValue": end_val,
        "targetType": target_type,
    }
    if val_one is not None and val_two is not None:
        kwargs["targetValueOne"] = val_one
        kwargs["targetValueTwo"] = val_two
    if step.description:
        kwargs["description"] = step.description[:100]
    if child_step_id is not None:
        kwargs["childStepId"] = child_step_id

    return ExecutableStep(**kwargs)


def build_garmin_workout(
    title: str,
    workout_type: str,
    structure: Optional[dict],
    prefs: Optional[dict] = None,
    duration_min: int = 0,
    description: str = "",
) -> Optional[CyclingWorkout | RunningWorkout]:
    """
    Compiles a planned workout into a Garmin Connect CyclingWorkout or
    RunningWorkout ready for upload. Returns None for unsupported sports
    (e.g. rest, strength).
    """
    if not is_garmin_supported_sport(workout_type):
        return None

    prefs = prefs or {}
    wtype = str(workout_type).strip().lower()
    is_cycling = wtype in ("ride", "cycling", "bike")

    if is_cycling:
        preferred_metric = str(prefs.get("garmin_cycling_target") or "power").lower()
        if preferred_metric == "power" and not prefs.get("ftp"):
            # Still fall back to DEFAULT_FTP if user hasn't configured hr preference explicitly;
            # only switch to hr if explicitly requested.
            preferred_metric = "power"
    else:
        preferred_metric = str(prefs.get("garmin_running_target") or "pace").lower()

    norm = normalize_workout_structure(
        structure,
        workout_type=workout_type,
        duration_min=duration_min,
        title=title,
        description=description,
    )
    if not norm:
        return None

    parsed = WorkoutStructure.model_validate(norm)

    garmin_steps = []
    order_counter = 1
    repeat_group_id = 1

    for item in parsed.steps:
        if isinstance(item, WorkoutRepeat):
            group_order = order_counter
            order_counter += 1
            cid = repeat_group_id
            repeat_group_id += 1
            inner_steps = []
            for inner in item.steps:
                inner_steps.append(
                    _compile_executable_step(
                        inner,
                        step_order=order_counter,
                        is_cycling=is_cycling,
                        prefs=prefs,
                        preferred_metric=preferred_metric,
                        child_step_id=cid,
                    )
                )
                order_counter += 1
            rg = create_repeat_group(
                iterations=item.iterations,
                workout_steps=inner_steps,
                step_order=group_order,
            )
            rg.childStepId = cid
            garmin_steps.append(rg)
        else:
            garmin_steps.append(
                _compile_executable_step(
                    item,
                    step_order=order_counter,
                    is_cycling=is_cycling,
                    prefs=prefs,
                    preferred_metric=preferred_metric,
                )
            )
            order_counter += 1

    clean_title = (title or ("Ciclismo" if is_cycling else "Running")).strip()
    if not clean_title.startswith("[rIAcardo]"):
        workout_name = f"[rIAcardo] {clean_title}"[:80]
    else:
        workout_name = clean_title[:80]

    est_sec = max(parsed.estimated_duration_sec(), int(duration_min or 0) * 60, 300)

    if is_cycling:
        return CyclingWorkout(
            workoutName=workout_name,
            description=(description or "")[:255] or None,
            estimatedDurationInSecs=est_sec,
            workoutSegments=[
                WorkoutSegment(
                    segmentOrder=1,
                    sportType={"sportTypeId": SportType.CYCLING, "sportTypeKey": "cycling"},
                    workoutSteps=garmin_steps,
                )
            ],
        )

    return RunningWorkout(
        workoutName=workout_name,
        description=(description or "")[:255] or None,
        estimatedDurationInSecs=est_sec,
        workoutSegments=[
            WorkoutSegment(
                segmentOrder=1,
                sportType={"sportTypeId": SportType.RUNNING, "sportTypeKey": "running"},
                workoutSteps=garmin_steps,
            )
        ],
    )
