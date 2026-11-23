CREATE TABLE screening_cases (
    case_number VARCHAR(32) PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL,
    answers JSONB NOT NULL,
    case_details JSONB NOT NULL,
    attachment_kinds JSONB NOT NULL,
    report JSONB NOT NULL
);

CREATE INDEX screening_cases_created_at_idx ON screening_cases (created_at DESC);
