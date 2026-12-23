-- Run as the owner of a dedicated, empty synthetic database.
-- Group roles have no credentials. Provision separate logins outside this migration.
CREATE ROLE rai_ingest NOLOGIN;
CREATE ROLE rai_runtime NOLOGIN;
CREATE ROLE rai_reviewer NOLOGIN;
CREATE ROLE rai_evaluator NOLOGIN;

CREATE SCHEMA investigation;
CREATE SCHEMA scoring;
REVOKE ALL ON SCHEMA investigation, scoring FROM PUBLIC;
GRANT USAGE ON SCHEMA investigation TO rai_ingest, rai_runtime, rai_reviewer;
GRANT USAGE ON SCHEMA scoring TO rai_evaluator;

CREATE TABLE investigation.case_scope (
    actor name NOT NULL,
    case_id text NOT NULL,
    cutoff timestamptz NOT NULL,
    watermark bigint NOT NULL CHECK (watermark >= 0),
    allow_overlap boolean NOT NULL DEFAULT false,
    PRIMARY KEY (actor, case_id)
);
CREATE TABLE investigation.observation (
    case_id text NOT NULL,
    ref text NOT NULL,
    kind text NOT NULL,
    source text NOT NULL,
    occurred timestamptz NOT NULL,
    recorded timestamptz NOT NULL CHECK (recorded >= occurred),
    sequence bigint NOT NULL CHECK (sequence > 0),
    value text NOT NULL,
    amount_minor bigint,
    parent text,
    currency text NOT NULL CHECK (currency = 'INR'),
    PRIMARY KEY (case_id, ref),
    UNIQUE (case_id, sequence),
    CHECK (CASE WHEN kind IN ('settled_refund', 'settled_capture')
        THEN amount_minor IS NOT NULL AND amount_minor > 0 ELSE amount_minor IS NULL END),
    CHECK (kind <> 'invoice_overlap' OR value = 'overlap')
);
CREATE INDEX by_case_time ON investigation.observation (case_id, recorded, sequence);
-- If evidence is restricted, suspend the whole case rather than implying that
-- its remaining ledger history is complete. Only an owner can release the hold.
CREATE TABLE investigation.restriction (
    case_id text PRIMARY KEY,
    restricted_at timestamptz NOT NULL DEFAULT current_timestamp
);
CREATE TABLE investigation.document (
    case_id text NOT NULL,
    ref text NOT NULL,
    version integer NOT NULL CHECK (version = 1),
    body text NOT NULL,
    PRIMARY KEY (case_id, ref, version),
    FOREIGN KEY (case_id, ref) REFERENCES investigation.observation
);
CREATE TABLE investigation.transaction_record (
    transaction_id text PRIMARY KEY,
    customer_id text NOT NULL,
    merchant_id text NOT NULL,
    purchased timestamptz NOT NULL,
    amount_minor bigint NOT NULL CHECK (amount_minor > 0),
    case_id text UNIQUE
);
CREATE TABLE scoring.answer (
    case_id text PRIMARY KEY,
    truth jsonb NOT NULL CHECK (jsonb_typeof(truth) = 'object')
);
GRANT INSERT ON investigation.observation, investigation.document,
    investigation.transaction_record TO rai_ingest;
GRANT SELECT, INSERT ON scoring.answer TO rai_evaluator;

-- The owner controls the maximum visible snapshot. Caller inputs can only narrow it.
CREATE FUNCTION investigation.read_case(wanted text, as_of timestamptz, mark bigint)
RETURNS SETOF investigation.observation
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT o.* FROM investigation.observation o
    JOIN investigation.case_scope s ON o.case_id = s.case_id
    WHERE s.actor = session_user AND o.case_id = wanted
      AND o.recorded <= s.cutoff AND o.recorded <= as_of
      AND o.sequence <= s.watermark AND o.sequence <= mark
      AND NOT EXISTS (SELECT 1 FROM investigation.restriction r WHERE r.case_id=o.case_id)
      AND (o.kind <> 'invoice_overlap' OR s.allow_overlap)
    ORDER BY o.sequence
$$;
CREATE FUNCTION investigation.read_documents(wanted text, as_of timestamptz, mark bigint)
RETURNS SETOF investigation.document
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT d.* FROM investigation.document d JOIN
    investigation.read_case(wanted, as_of, mark) o USING (case_id, ref)
    ORDER BY d.ref, d.version
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA investigation FROM PUBLIC;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA investigation TO rai_runtime, rai_reviewer;
