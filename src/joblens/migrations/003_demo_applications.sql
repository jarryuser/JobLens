ALTER TABLE source_records ADD CONSTRAINT source_records_id_dataset_key UNIQUE (id, dataset);

CREATE TABLE demo_applications (
    id uuid PRIMARY KEY,
    source_record_id uuid NOT NULL UNIQUE,
    dataset text NOT NULL DEFAULT 'demo' CHECK (dataset = 'demo'),
    status text NOT NULL CHECK (status IN ('applied', 'interview', 'rejected', 'offer')),
    applied_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (source_record_id, dataset) REFERENCES source_records (id, dataset)
);
