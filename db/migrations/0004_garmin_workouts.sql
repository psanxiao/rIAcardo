-- Structured planned workouts and Garmin Connect workout sync metadata.

ALTER TABLE public.planned_workouts
    ADD COLUMN IF NOT EXISTS structure JSONB,
    ADD COLUMN IF NOT EXISTS garmin_workout_id BIGINT,
    ADD COLUMN IF NOT EXISTS garmin_schedule_id BIGINT,
    ADD COLUMN IF NOT EXISTS garmin_sync_status VARCHAR(30) DEFAULT 'PENDING',
    ADD COLUMN IF NOT EXISTS garmin_sync_error TEXT;
