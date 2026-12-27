"""
Intermediate structured workout DSL (Garmin-agnostic).

The AI Coach produces a compact JSON step list per workout. This module
validates and normalizes that structure and provides safe fallbacks so that
every ride/run planned workout can be rendered visually in the UI and compiled
cleanly into a Garmin Connect structured workout.
"""
from __future__ import annotations

import re
from typing import Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator, model_validator

VALID_STEP_KINDS = ("warmup", "interval", "active", "recovery", "cooldown")
VALID_METRICS = ("power", "hr", "pace", "none")

_ZONE_RE = re.compile(r"^Z([1-7])(?:\s*-\s*Z?([1-7]))?$", re.IGNORECASE)


def normalize_zone_label(raw: Optional[str]) -> Optional[str]:
    """Normalizes strings like 'z2', 'Z4-Z5', 'z1 - 2' into 'Z2' or 'Z4-Z5'."""
    if not raw or not isinstance(raw, str):
        return None
    m = _ZONE_RE.match(raw.strip())
    if not m:
        return None
    z1 = int(m.group(1))
    z2 = int(m.group(2)) if m.group(2) else None
    if z2 is not None:
        lo, hi = min(z1, z2), max(z1, z2)
        return f"Z{lo}" if lo == hi else f"Z{lo}-Z{hi}"
    return f"Z{z1}"


class WorkoutTarget(BaseModel):
    metric: Literal["power", "hr", "pace", "none"] = "none"
    zone: Optional[str] = None
    min: Optional[float] = None
    max: Optional[float] = None

    @field_validator("metric", mode="before")
    @classmethod
    def _coerce_metric(cls, v):
        if not v:
            return "none"
        s = str(v).strip().lower()
        if s in ("watts", "watt", "w", "potencia"):
            return "power"
        if s in ("heart_rate", "heartrate", "fc", "bpm", "pulso"):
            return "hr"
        if s in ("ritmo", "speed", "velocidad"):
            return "pace"
        return s if s in VALID_METRICS else "none"

    @field_validator("zone", mode="before")
    @classmethod
    def _coerce_zone(cls, v):
        return normalize_zone_label(v)

    @model_validator(mode="after")
    def _ensure_min_max_order(self):
        if self.min is not None and self.max is not None and self.min > self.max:
            self.min, self.max = self.max, self.min
        if self.metric != "none" and self.zone is None and (self.min is None or self.max is None):
            # Target without zone or explicit range -> degrade gracefully to no target
            self.metric = "none"
        return self


class WorkoutStep(BaseModel):
    kind: Literal["warmup", "interval", "active", "recovery", "cooldown"] = "active"
    duration_sec: Optional[int] = Field(default=None, ge=10, le=36000)
    distance_m: Optional[int] = Field(default=None, ge=50, le=300000)
    target: WorkoutTarget = Field(default_factory=WorkoutTarget)
    description: Optional[str] = Field(default=None, max_length=120)

    @field_validator("kind", mode="before")
    @classmethod
    def _coerce_kind(cls, v):
        if not v:
            return "active"
        s = str(v).strip().lower()
        aliases = {
            "warm_up": "warmup",
            "calentamiento": "warmup",
            "work": "interval",
            "serie": "interval",
            "series": "interval",
            "main": "active",
            "steady": "active",
            "endurance": "active",
            "rest": "recovery",
            "recuperacion": "recovery",
            "recuperación": "recovery",
            "cool_down": "cooldown",
            "enfriamiento": "cooldown",
        }
        s = aliases.get(s, s)
        return s if s in VALID_STEP_KINDS else "active"

    @field_validator("duration_sec", mode="before")
    @classmethod
    def _coerce_duration(cls, v):
        if v is None or v == "":
            return None
        try:
            val = int(round(float(v)))
            return max(10, min(val, 36000))
        except (TypeError, ValueError):
            return None

    @field_validator("distance_m", mode="before")
    @classmethod
    def _coerce_distance(cls, v):
        if v is None or v == "":
            return None
        try:
            val = int(round(float(v)))
            return max(50, min(val, 300000))
        except (TypeError, ValueError):
            return None

    @field_validator("description", mode="before")
    @classmethod
    def _coerce_desc(cls, v):
        if v is None:
            return None
        s = str(v).strip()
        return s[:120] if s else None

    @model_validator(mode="after")
    def _ensure_condition(self):
        if self.duration_sec is None and self.distance_m is None:
            self.duration_sec = 300
        return self


class WorkoutRepeat(BaseModel):
    kind: Literal["repeat"] = "repeat"
    iterations: int = Field(ge=1, le=50)
    steps: list[WorkoutStep] = Field(min_length=1)


StepOrRepeat = Union[WorkoutRepeat, WorkoutStep]


class WorkoutStructure(BaseModel):
    steps: list[StepOrRepeat] = Field(min_length=1)

    def estimated_duration_sec(self) -> int:
        total = 0
        for item in self.steps:
            if isinstance(item, WorkoutRepeat):
                inner = sum(s.duration_sec or 180 for s in item.steps)
                total += item.iterations * inner
            else:
                total += item.duration_sec or 300
        return total


def is_garmin_supported_sport(workout_type: Optional[str]) -> bool:
    """True for workout types that can be pushed as structured Garmin workouts."""
    if not workout_type:
        return False
    return str(workout_type).strip().lower() in ("ride", "cycling", "bike", "run", "running", "trail")


def build_fallback_structure(
    workout_type: str,
    duration_min: int,
    title: str = "",
    description: str = "",
) -> Optional[dict]:
    """
    Constructs a clean, sensible default workout structure when the LLM did not
    supply structured steps (or supplied invalid ones).
    """
    if not is_garmin_supported_sport(workout_type):
        return None

    wtype = str(workout_type).strip().lower()
    is_ride = wtype in ("ride", "cycling", "bike")
    metric = "power" if is_ride else "pace"
    total_sec = max(10, int(duration_min or 45)) * 60

    text = f"{title} {description}".lower()
    is_recovery = any(k in text for k in ("recuper", "suave", "easy", "z1", "regenerat"))
    is_tempo = any(k in text for k in ("tempo", "z3", "progresi"))
    is_threshold = any(k in text for k in ("umbral", "threshold", "series", "interval", "vo2", "z4", "z5"))

    if total_sec < 25 * 60:
        zone = "Z1" if is_recovery else "Z2"
        steps = [
            WorkoutStep(
                kind="active",
                duration_sec=total_sec,
                target=WorkoutTarget(metric=metric, zone=zone),
                description=(title or "Bloque principal")[:80],
            )
        ]
    else:
        warm_sec = 600 if total_sec >= 40 * 60 else 300
        cool_sec = 600 if total_sec >= 50 * 60 else 300
        main_sec = max(300, total_sec - warm_sec - cool_sec)
        main_zone = "Z1" if is_recovery else ("Z4" if is_threshold else ("Z3" if is_tempo else "Z2"))
        steps = [
            WorkoutStep(
                kind="warmup",
                duration_sec=warm_sec,
                target=WorkoutTarget(metric=metric, zone="Z1-Z2"),
                description="Calentamiento progresivo",
            ),
            WorkoutStep(
                kind="active",
                duration_sec=main_sec,
                target=WorkoutTarget(metric=metric, zone=main_zone),
                description=(title or "Bloque principal")[:80],
            ),
            WorkoutStep(
                kind="cooldown",
                duration_sec=cool_sec,
                target=WorkoutTarget(metric=metric, zone="Z1"),
                description="Vuelta a la calma",
            ),
        ]

    return WorkoutStructure(steps=steps).model_dump(exclude_none=True)


def normalize_workout_structure(
    raw_steps,
    workout_type: str,
    duration_min: int = 0,
    title: str = "",
    description: str = "",
) -> Optional[dict]:
    """
    Validates a raw LLM step list (or {"steps": [...]}) into a clean dict
    compatible with JSONB storage. Falls back to a sensible default structure
    for ride/run workouts if raw_steps is missing or malformed.
    """
    if not is_garmin_supported_sport(workout_type):
        return None

    steps_payload = None
    if isinstance(raw_steps, dict) and isinstance(raw_steps.get("steps"), list):
        steps_payload = raw_steps["steps"]
    elif isinstance(raw_steps, list):
        steps_payload = raw_steps

    if steps_payload:
        parsed_steps: list[StepOrRepeat] = []
        for item in steps_payload:
            if not isinstance(item, dict):
                continue
            try:
                if str(item.get("kind", "")).strip().lower() == "repeat":
                    parsed_steps.append(WorkoutRepeat.model_validate(item))
                else:
                    parsed_steps.append(WorkoutStep.model_validate(item))
            except Exception:
                continue

        if parsed_steps:
            return WorkoutStructure(steps=parsed_steps).model_dump(exclude_none=True)

    return build_fallback_structure(workout_type, duration_min, title=title, description=description)
