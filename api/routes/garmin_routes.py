from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks, Request
from pydantic import BaseModel
from typing import Optional
from api.dependencies.database import get_db_connection
from api.dependencies.auth import get_current_user
from api.dependencies.crypto import encrypt
from api.services.garmin_service import garmin_login, garmin_logout
from api.services.sync_service import background_sync_worker
from api.services.garmin_workout_service import (
    GarminWorkoutValidationError,
    get_garmin_workout_prefs,
    push_planned_workout_to_garmin,
    remove_planned_workout_from_garmin,
    sync_plan_to_garmin,
    update_garmin_workout_prefs,
)
from api.dependencies.limiter import limiter

router = APIRouter(prefix="/api/garmin", tags=["Garmin Integration"])

class GarminConnectRequest(BaseModel):
    email: str
    password: str

class SyncRequest(BaseModel):
    days_back: int = 30

class GarminWorkoutSettingsRequest(BaseModel):
    enabled: Optional[bool] = None
    cycling_target: Optional[str] = None
    running_target: Optional[str] = None

class SyncPlanRequest(BaseModel):
    force_resync: bool = False

@router.post("/connect")
def connect_garmin(request: GarminConnectRequest, user_id: str = Depends(get_current_user)):
    """Connects a Garmin account by validating credentials and storing them."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        # Try to login to validate credentials
        garmin_login(user_id, request.email, request.password)

        # Save credentials to DB (password encrypted)
        encrypted_pw = encrypt(request.password)
        with conn.cursor() as cursor:
            cursor.execute(
                """UPDATE public.users 
                   SET garmin_email = %s, garmin_password = %s, garmin_connected = TRUE
                   WHERE user_id = %s""",
                (request.email, encrypted_pw, user_id)
            )
        conn.commit()

        return {"status": "connected", "message": "Garmin Connect vinculado correctamente."}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error al conectar con Garmin: {str(e)}")
    finally:
        conn.close()

@router.post("/disconnect")
def disconnect_garmin(user_id: str = Depends(get_current_user)):
    """Disconnects Garmin account and clears stored credentials."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        garmin_logout(user_id)
        with conn.cursor() as cursor:
            cursor.execute(
                """UPDATE public.users 
                   SET garmin_email = NULL, garmin_password = NULL, garmin_connected = FALSE
                   WHERE user_id = %s""",
                (user_id,)
            )
        conn.commit()
        return {"status": "disconnected", "message": "Garmin desconectado."}
    finally:
        conn.close()

@router.get("/status")
def get_garmin_status(user_id: str = Depends(get_current_user)):
    """Returns the connection and sync status for Garmin."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """SELECT garmin_connected, garmin_email IS NOT NULL,
                          sync_status, history_synced, sync_error
                   FROM public.users WHERE user_id = %s""",
                (user_id,)
            )
            row = cursor.fetchone()
            if row:
                connected, has_email, sync_status, history_synced, sync_error = row
                return {
                    "connected": connected and has_email,
                    "sync_status": sync_status or 'IDLE',
                    "history_synced": history_synced,
                    "sync_error": sync_error
                }
            return {"connected": False, "sync_status": "IDLE"}
    finally:
        conn.close()

@router.post("/sync")
@limiter.limit("2/minute")
async def sync_garmin(
    request: Request,
    background_tasks: BackgroundTasks,
    sync_req: SyncRequest,
    user_id: str = Depends(get_current_user)
):
    """Triggers a background Garmin sync."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT sync_status FROM public.users WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
            if row and row[0] in ('SYNCING', 'RATE_LIMITED'):
                return {"status": "already_syncing", "message": "Sincronización ya en curso."}

        from api.services.sync_service import update_user_sync_status
        update_user_sync_status(user_id, 'SYNCING')

        background_tasks.add_task(background_sync_worker, user_id, sync_req.days_back)

        return {"status": "started", "message": "Sincronización iniciada en segundo plano."}
    finally:
        conn.close()

@router.post("/stop-sync")
async def stop_sync(user_id: str = Depends(get_current_user)):
    """Signals the background sync worker to stop."""
    from api.services.sync_service import update_user_sync_status
    update_user_sync_status(user_id, 'IDLE')
    return {"status": "stopping", "message": "Sincronización detenida."}


@router.get("/workout-settings")
def read_workout_settings(user_id: str = Depends(get_current_user)):
    """Returns per-user preferences for syncing planned workouts to Garmin Connect."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        return get_garmin_workout_prefs(conn, user_id)
    finally:
        conn.close()


@router.post("/workout-settings")
def save_workout_settings(
    payload: GarminWorkoutSettingsRequest,
    user_id: str = Depends(get_current_user),
):
    """Updates per-user preferences for syncing planned workouts to Garmin Connect."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        return update_garmin_workout_prefs(conn, user_id, payload.model_dump(exclude_none=True))
    except GarminWorkoutValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@router.post("/sync-plan")
@limiter.limit("3/minute")
def sync_plan_workouts_to_garmin(
    request: Request,
    payload: SyncPlanRequest = SyncPlanRequest(),
    user_id: str = Depends(get_current_user),
):
    """Uploads and schedules upcoming planned workouts to Garmin Connect."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        res = sync_plan_to_garmin(user_id, force_resync=payload.force_resync, conn=conn)
        if res.get("status") == "not_connected":
            raise HTTPException(status_code=400, detail="Garmin Connect no está conectado.")
        if res.get("status") == "error":
            raise HTTPException(status_code=502, detail=res.get("error", "Error al sincronizar con Garmin."))
        return res
    finally:
        conn.close()


@router.post("/workouts/{planned_workout_id}/push")
@limiter.limit("10/minute")
def push_single_workout_to_garmin(
    request: Request,
    planned_workout_id: int,
    user_id: str = Depends(get_current_user),
):
    """Uploads and schedules a single planned workout to Garmin Connect."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        res = push_planned_workout_to_garmin(conn, user_id, planned_workout_id)
        st = res.get("status")
        if st == "not_found":
            raise HTTPException(status_code=404, detail=res.get("error", "Entrenamiento no encontrado."))
        if st == "not_connected":
            raise HTTPException(status_code=400, detail=res.get("error", "Garmin Connect no está conectado."))
        if st == "failed":
            raise HTTPException(status_code=502, detail=res.get("error", "Error al enviar el entreno a Garmin."))
        return res
    finally:
        conn.close()


@router.delete("/workouts/{planned_workout_id}")
def delete_single_workout_from_garmin(
    planned_workout_id: int,
    user_id: str = Depends(get_current_user),
):
    """Unschedules and deletes a synced planned workout from Garmin Connect."""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    try:
        res = remove_planned_workout_from_garmin(conn, user_id, planned_workout_id)
        st = res.get("status")
        if st == "not_found":
            raise HTTPException(status_code=404, detail=res.get("error", "Entrenamiento no encontrado."))
        if st == "not_connected":
            raise HTTPException(status_code=400, detail=res.get("error", "Garmin Connect no está conectado."))
        return res
    finally:
        conn.close()
