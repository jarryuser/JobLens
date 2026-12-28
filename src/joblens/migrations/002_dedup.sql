ALTER TABLE jobs ADD COLUMN requires_review boolean NOT NULL DEFAULT false;

CREATE TABLE dedup_decisions (
    id uuid PRIMARY KEY,
    left_record_id uuid NOT NULL,
    right_record_id uuid NOT NULL,
    left_version_id uuid NOT NULL,
    right_version_id uuid NOT NULL,
    rule_version text NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('merge', 'keep_separate', 'insufficient_evidence')),
    reason_code text NOT NULL,
    reason text NOT NULL,
    evidence jsonb NOT NULL,
    previous_memberships jsonb NOT NULL DEFAULT '{}'::jsonb,
    context_key text NOT NULL DEFAULT '',
    context_versions jsonb NOT NULL DEFAULT '{}'::jsonb,
    stale boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (left_record_id < right_record_id),
    FOREIGN KEY (left_record_id, left_version_id)
        REFERENCES record_versions (source_record_id, id),
    FOREIGN KEY (right_record_id, right_version_id)
        REFERENCES record_versions (source_record_id, id),
    UNIQUE (left_version_id, right_version_id, rule_version, outcome, reason_code, context_key)
);

CREATE INDEX dedup_decisions_left_idx ON dedup_decisions (left_record_id);
CREATE INDEX dedup_decisions_right_idx ON dedup_decisions (right_record_id);
