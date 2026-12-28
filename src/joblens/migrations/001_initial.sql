CREATE TABLE import_runs (
    id uuid PRIMARY KEY,
    dataset text NOT NULL CHECK (dataset IN ('live', 'demo')),
    source text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'partial', 'failed')),
    seen integer NOT NULL DEFAULT 0 CHECK (seen >= 0),
    new integer NOT NULL DEFAULT 0 CHECK (new >= 0),
    changed integer NOT NULL DEFAULT 0 CHECK (changed >= 0),
    unchanged integer NOT NULL DEFAULT 0 CHECK (unchanged >= 0),
    rejected integer NOT NULL DEFAULT 0 CHECK (rejected >= 0),
    errors jsonb NOT NULL DEFAULT '[]'::jsonb
);

CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    dataset text NOT NULL CHECK (dataset IN ('live', 'demo')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (id, dataset)
);

CREATE TABLE source_records (
    id uuid PRIMARY KEY,
    dataset text NOT NULL CHECK (dataset IN ('live', 'demo')),
    source text NOT NULL,
    external_id text NOT NULL CHECK (length(external_id) > 0),
    source_url text NOT NULL,
    job_id uuid NOT NULL,
    current_version_id uuid,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    UNIQUE (dataset, source, external_id),
    FOREIGN KEY (job_id, dataset) REFERENCES jobs (id, dataset),
    CHECK (first_seen_at <= last_seen_at)
);

CREATE TABLE record_versions (
    id uuid PRIMARY KEY,
    source_record_id uuid NOT NULL REFERENCES source_records (id),
    import_run_id uuid NOT NULL REFERENCES import_runs (id),
    normalization_version text NOT NULL,
    content_hash text NOT NULL,
    normalized_data jsonb NOT NULL,
    raw_payload jsonb NOT NULL,
    observed_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (source_record_id, id)
);

ALTER TABLE source_records ADD CONSTRAINT current_version_belongs_to_record
    FOREIGN KEY (id, current_version_id)
    REFERENCES record_versions (source_record_id, id)
    DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX record_versions_record_idx ON record_versions (source_record_id);
CREATE INDEX source_records_job_idx ON source_records (job_id);
CREATE INDEX import_runs_started_idx ON import_runs (started_at DESC);
