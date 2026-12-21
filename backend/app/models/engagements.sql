-- PROVISIONAL. Module 4 owns the engagements table; this copy uses Module 4's
-- columns (case_id renamed to case_ref per NormalizedMessage v1) so Module 2 can
-- read engagement state on Day 1. Replace with Module 4's migration when it lands.
CREATE TABLE IF NOT EXISTS engagements (
    id          text PRIMARY KEY,
    case_ref    text NOT NULL,
    target      text,
    platform    text,
    objective   text,
    scope_json  jsonb NOT NULL DEFAULT '{}'::jsonb,
    state       text NOT NULL CHECK (state IN (
                    'draft', 'pending_approval', 'active', 'paused',
                    'taken_over', 'completed', 'terminated')),
    approved_by text,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
