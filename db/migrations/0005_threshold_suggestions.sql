-- Automated threshold change suggestions detected from recent activities.
-- Athletes can accept (updating settings + zones) or dismiss (with cooldown).

CREATE TABLE IF NOT EXISTS public.threshold_suggestions (
    id SERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    metric VARCHAR(30) NOT NULL,  -- 'ftp', 'lthr', 'run_lthr', 'threshold_pace'
    current_value DOUBLE PRECISION,
    suggested_value DOUBLE PRECISION NOT NULL,
    confidence VARCHAR(20) NOT NULL DEFAULT 'medium',  -- 'high', 'medium'
    reason TEXT NOT NULL,
    source_activity_id BIGINT REFERENCES public.activities(activity_id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',  -- 'PENDING', 'ACCEPTED', 'DISMISSED'
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    resolved_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS idx_threshold_suggestions_user_status
    ON public.threshold_suggestions (user_id, status, created_at DESC);
