from fastapi import APIRouter, HTTPException, Depends, Body
from typing import Dict, Any, Optional
from api.dependencies.database import get_db_connection
from api.dependencies.auth import get_current_user
from api.services.settings_service import get_settings, update_settings
from api.services.planning_service import (
    get_plan_schedule,
    update_plan_schedule,
    PlanningValidationError,
)
from api.services.threshold_detector import (
    list_threshold_suggestions,
    evaluate_threshold_suggestions,
    accept_threshold_suggestion,
    dismiss_threshold_suggestion,
)

router = APIRouter(prefix="/api/settings", tags=["Settings"])

@router.get("")
def read_settings(user_id: str = Depends(get_current_user)):
    """Fetches user preferences."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        return get_settings(conn, user_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch settings: {str(e)}")
    finally:
        conn.close()

@router.post("")
def save_settings(new_settings: Dict[str, Any], user_id: str = Depends(get_current_user)):
    """Updates user preferences."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        return update_settings(conn, user_id, new_settings)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update settings: {str(e)}")
    finally:
        conn.close()

@router.get("/plan")
def read_plan_schedule(user_id: str = Depends(get_current_user)):
    """Fetches the automatic planning schedule preferences."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        return get_plan_schedule(conn, user_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch planning schedule: {str(e)}")
    finally:
        conn.close()

@router.post("/plan")
def save_plan_schedule(new_schedule: Dict[str, Any], user_id: str = Depends(get_current_user)):
    """Updates the automatic planning schedule preferences."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        return update_plan_schedule(conn, user_id, new_schedule)
    except PlanningValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update planning schedule: {str(e)}")
    finally:
        conn.close()


@router.get("/threshold-suggestions")
def read_threshold_suggestions(user_id: str = Depends(get_current_user)):
    """Returns pending automated threshold suggestions for the current athlete."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        return list_threshold_suggestions(conn, user_id, status="PENDING")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch threshold suggestions: {str(e)}")
    finally:
        conn.close()


@router.post("/threshold-suggestions/check")
def check_threshold_suggestions(user_id: str = Depends(get_current_user)):
    """Runs threshold detection on demand and returns pending suggestions."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        return evaluate_threshold_suggestions(conn, user_id, notify=False)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to evaluate threshold suggestions: {str(e)}")
    finally:
        conn.close()


@router.post("/threshold-suggestions/{suggestion_id}/accept")
def accept_suggestion(
    suggestion_id: int,
    body: Optional[Dict[str, Any]] = Body(default=None),
    user_id: str = Depends(get_current_user),
):
    """Applies a pending threshold suggestion and optionally recalculates zones."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    recalc_zones = True if not body else bool(body.get("recalc_zones", True))
    try:
        res = accept_threshold_suggestion(conn, user_id, suggestion_id, recalc_zones=recalc_zones)
        if not res:
            raise HTTPException(status_code=404, detail="Threshold suggestion not found or already resolved")
        return res
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to accept threshold suggestion: {str(e)}")
    finally:
        conn.close()


@router.post("/threshold-suggestions/{suggestion_id}/dismiss")
def dismiss_suggestion(suggestion_id: int, user_id: str = Depends(get_current_user)):
    """Dismisses a pending threshold suggestion (starts cooldown)."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        ok = dismiss_threshold_suggestion(conn, user_id, suggestion_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Threshold suggestion not found or already resolved")
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to dismiss threshold suggestion: {str(e)}")
    finally:
        conn.close()
