-- RFA schema, revision 0001.
-- Applied by Alembic as role rfa_migrator (owner of every object below).
-- Prerequisites, created once by deploy/db/bootstrap (superuser): the extensions vector and pgcrypto,
-- and the roles rfa_api, rfa_worker, rfa_ingest, rfa_retention, rfa_scheduler (LOGIN) and rfa_definer (NOLOGIN, BYPASSRLS).
--
-- Unit isolation is enforced twice: services filter by unit, and row-level security (RLS) returns nothing
-- for a unit that is not in the transaction-local setting rfa.unit_ids (set with SET LOCAL by the service layer).

-- ---------------------------------------------------------------- units, users, sessions
CREATE TABLE unit (
    id         text PRIMARY KEY CHECK (id ~ '^U[0-9]{2}$'),
    name       text NOT NULL,
    is_active  boolean NOT NULL DEFAULT true
);

CREATE TABLE unit_alias (
    source   text NOT NULL,
    alias    text NOT NULL,
    unit_id  text NOT NULL REFERENCES unit (id),
    PRIMARY KEY (source, alias)
);
CREATE INDEX unit_alias_unit ON unit_alias (unit_id);

CREATE TABLE app_user (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    username              text NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9_.-]{3,64}$'),
    password_hash         text NOT NULL,
    role                  text NOT NULL CHECK (role IN ('analyst', 'leader', 'admin', 'probe')),
    is_active             boolean NOT NULL DEFAULT true,
    must_change_password  boolean NOT NULL DEFAULT true,
    created_at            timestamptz NOT NULL DEFAULT now(),
    password_changed_at   timestamptz
);

CREATE TABLE user_unit_assignment (
    user_id  uuid NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
    unit_id  text NOT NULL REFERENCES unit (id),
    PRIMARY KEY (user_id, unit_id)
);
CREATE INDEX user_unit_assignment_unit ON user_unit_assignment (unit_id);

-- Only the SHA-256 of the 256-bit session token is stored.
CREATE TABLE session (
    token_sha256     bytea PRIMARY KEY,
    user_id          uuid NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
    csrf_token       text NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    last_seen_at     timestamptz NOT NULL DEFAULT now(),
    absolute_expiry  timestamptz NOT NULL,
    revoked_at       timestamptz
);
CREATE INDEX session_by_user ON session (user_id);

CREATE TABLE login_throttle (
    username         text NOT NULL,
    client_ip        text NOT NULL,
    failures         int NOT NULL DEFAULT 0,
    next_allowed_at  timestamptz,
    updated_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (username, client_ip)
);

-- ---------------------------------------------------------------- snapshots and ingestion
CREATE TABLE data_snapshot (
    snapshot_version  text PRIMARY KEY,
    as_of             date NOT NULL,
    generator_seed    int,
    dataset_sha256    text,
    quality           jsonb NOT NULL DEFAULT '{}'::jsonb,
    published_at      timestamptz,
    is_current        boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX data_snapshot_one_current ON data_snapshot (is_current) WHERE is_current;

CREATE TABLE ingestion_run (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source            text NOT NULL CHECK (source IN ('readiness', 'budget', 'maintenance', 'personnel')),
    file_name         text NOT NULL,
    file_sha256       text NOT NULL,
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz,
    rows_total        int NOT NULL DEFAULT 0,
    rows_accepted     int NOT NULL DEFAULT 0,
    rows_quarantined  int NOT NULL DEFAULT 0,
    status            text NOT NULL CHECK (status IN ('running', 'staged', 'published', 'skipped', 'failed')),
    snapshot_version  text,
    message           text,
    UNIQUE (source, file_sha256)
);

CREATE TABLE quarantine_record (
    id                bigserial PRIMARY KEY,
    ingestion_run_id  uuid NOT NULL REFERENCES ingestion_run (id) ON DELETE CASCADE,
    row_number        int NOT NULL,
    reason_code       text NOT NULL,
    raw_row           jsonb NOT NULL
);
CREATE INDEX quarantine_record_run ON quarantine_record (ingestion_run_id);

-- Monthly source tables: one row per unit, month and snapshot.
CREATE TABLE readiness_monthly (
    unit_id           text NOT NULL REFERENCES unit (id),
    reporting_month   date NOT NULL,
    ready_assets      int NOT NULL CHECK (ready_assets >= 0),
    assigned_assets   int NOT NULL CHECK (assigned_assets > 0),
    readiness_pct     numeric(6, 3) NOT NULL CHECK (readiness_pct BETWEEN 0 AND 100),
    source_record_id  text NOT NULL,
    snapshot_version  text NOT NULL REFERENCES data_snapshot (snapshot_version),
    CHECK (ready_assets <= assigned_assets),
    PRIMARY KEY (unit_id, reporting_month, snapshot_version)
);

CREATE TABLE budget_monthly (
    unit_id           text NOT NULL REFERENCES unit (id),
    reporting_month   date NOT NULL,
    planned_aed       numeric(14, 2) NOT NULL CHECK (planned_aed >= 0),
    actual_aed        numeric(14, 2) NOT NULL CHECK (actual_aed >= 0),
    source_record_id  text NOT NULL,
    snapshot_version  text NOT NULL REFERENCES data_snapshot (snapshot_version),
    PRIMARY KEY (unit_id, reporting_month, snapshot_version)
);

CREATE TABLE maintenance_monthly (
    unit_id             text NOT NULL REFERENCES unit (id),
    reporting_month     date NOT NULL,
    open_work_orders    int NOT NULL CHECK (open_work_orders >= 0),
    closed_work_orders  int NOT NULL CHECK (closed_work_orders >= 0),
    backlog_days        numeric(6, 1) NOT NULL CHECK (backlog_days >= 0),
    source_record_id    text NOT NULL,
    snapshot_version    text NOT NULL REFERENCES data_snapshot (snapshot_version),
    PRIMARY KEY (unit_id, reporting_month, snapshot_version)
);

CREATE TABLE personnel_monthly (
    unit_id           text NOT NULL REFERENCES unit (id),
    reporting_month   date NOT NULL,
    authorised        int NOT NULL CHECK (authorised > 0),
    assigned          int NOT NULL CHECK (assigned >= 0),
    trained           int NOT NULL CHECK (trained >= 0),
    source_record_id  text NOT NULL,
    snapshot_version  text NOT NULL REFERENCES data_snapshot (snapshot_version),
    CHECK (trained <= assigned),
    PRIMARY KEY (unit_id, reporting_month, snapshot_version)
);

-- ---------------------------------------------------------------- evidence and documents
-- Record cards are content-versioned: EV-<SRC>-<UNIT>-<YYYY-MM>@v<N>, where N changes only when the text changes,
-- so one card row is shared by every snapshot that contains it (snapshot_evidence).
CREATE TABLE evidence_item (
    evidence_id      text PRIMARY KEY,
    unit_id          text NOT NULL REFERENCES unit (id),
    source           text NOT NULL,
    reporting_month  date NOT NULL,
    version          int NOT NULL CHECK (version >= 1),
    content_sha256   text NOT NULL,
    body_en          text NOT NULL,
    body_ar          text NOT NULL,
    tsv_en           tsvector GENERATED ALWAYS AS (to_tsvector('english', body_en)) STORED,
    tsv_ar           tsvector GENERATED ALWAYS AS (to_tsvector('arabic', body_ar)) STORED,
    tsv_ids          tsvector GENERATED ALWAYS AS (
                         to_tsvector('simple', unit_id || ' ' || source || ' ' || split_part(evidence_id, '@', 1))) STORED,
    emb_en           vector(1024) NOT NULL,
    emb_ar           vector(1024) NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX evidence_item_unit ON evidence_item (unit_id);
CREATE INDEX evidence_item_tsv_en ON evidence_item USING gin (tsv_en);
CREATE INDEX evidence_item_tsv_ar ON evidence_item USING gin (tsv_ar);
CREATE INDEX evidence_item_tsv_ids ON evidence_item USING gin (tsv_ids);

CREATE TABLE snapshot_evidence (
    snapshot_version  text NOT NULL REFERENCES data_snapshot (snapshot_version),
    evidence_id       text NOT NULL REFERENCES evidence_item (evidence_id),
    unit_id           text NOT NULL,
    PRIMARY KEY (snapshot_version, evidence_id)
);
CREATE INDEX snapshot_evidence_unit ON snapshot_evidence (snapshot_version, unit_id);

-- Embedded cards wait here until the publish transaction; no RLS (only the ingest role touches it).
CREATE TABLE evidence_item_staging (
    evidence_id      text PRIMARY KEY,
    unit_id          text NOT NULL,
    source           text NOT NULL,
    reporting_month  date NOT NULL,
    version          int NOT NULL,
    content_sha256   text NOT NULL,
    body_en          text NOT NULL,
    body_ar          text NOT NULL,
    emb_en           vector(1024) NOT NULL,
    emb_ar           vector(1024) NOT NULL
);

CREATE TABLE document (
    doc_id     text PRIMARY KEY,
    title      text NOT NULL,
    language   text NOT NULL CHECK (language IN ('en', 'ar')),
    sha256     text NOT NULL,
    licence    text NOT NULL,
    is_active  boolean NOT NULL DEFAULT true
);

CREATE TABLE document_chunk (
    chunk_id       text PRIMARY KEY,
    doc_id         text NOT NULL REFERENCES document (doc_id),
    ordinal        int NOT NULL,
    heading        text NOT NULL,
    body           text NOT NULL,
    language       text NOT NULL CHECK (language IN ('en', 'ar')),
    index_version  text NOT NULL,
    tsv            tsvector GENERATED ALWAYS AS (
                       CASE WHEN language = 'ar' THEN to_tsvector('arabic', heading || ' ' || body)
                            ELSE to_tsvector('english', heading || ' ' || body) END) STORED,
    tsv_ids        tsvector GENERATED ALWAYS AS (to_tsvector('simple', doc_id)) STORED,
    embedding      vector(1024) NOT NULL
);
CREATE INDEX document_chunk_tsv ON document_chunk USING gin (tsv);
CREATE INDEX document_chunk_tsv_ids ON document_chunk USING gin (tsv_ids);
CREATE INDEX document_chunk_hnsw ON document_chunk USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);

-- ---------------------------------------------------------------- forecasts and thresholds
CREATE TABLE forecast_run (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    unit_id           text NOT NULL REFERENCES unit (id),
    as_of             date NOT NULL,
    snapshot_version  text NOT NULL,
    policy_version    text NOT NULL,
    manifest_id       text NOT NULL,
    model_used        text NOT NULL,
    model_spec        text NOT NULL,
    band_method       text NOT NULL,
    quantiles         jsonb NOT NULL,
    history_months    int NOT NULL,
    short_history     boolean NOT NULL,
    fallback          boolean NOT NULL,
    clipped           boolean NOT NULL,
    cv_mae            jsonb NOT NULL DEFAULT '{}'::jsonb,
    duration_ms       int NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    expires_at        timestamptz NOT NULL,
    UNIQUE (unit_id, as_of, snapshot_version, policy_version, manifest_id)
);

CREATE TABLE forecast_calibration (
    snapshot_version  text NOT NULL REFERENCES data_snapshot (snapshot_version),
    policy_version    text NOT NULL,
    h                 int NOT NULL CHECK (h BETWEEN 1 AND 12),
    q10               double precision NOT NULL,
    q90               double precision NOT NULL,
    n_residuals       int NOT NULL,
    members           int NOT NULL,
    PRIMARY KEY (snapshot_version, policy_version, h)
);

-- unit_id NULL = the default threshold for every unit; every change is a new row, so history is kept.
CREATE TABLE threshold_config (
    id             bigserial PRIMARY KEY,
    unit_id        text REFERENCES unit (id),
    threshold_pct  numeric(5, 2) NOT NULL CHECK (threshold_pct BETWEEN 0 AND 100),
    valid_from     timestamptz NOT NULL DEFAULT clock_timestamp(),
    set_by         uuid
);
CREATE INDEX threshold_config_lookup ON threshold_config (unit_id, valid_from DESC);

-- ---------------------------------------------------------------- assistant jobs
CREATE TABLE assistant_job (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           uuid NOT NULL REFERENCES app_user (id),
    unit_id           text NOT NULL REFERENCES unit (id),
    kind              text NOT NULL CHECK (kind IN ('answer', 'brief')),
    language          text NOT NULL CHECK (language IN ('en', 'ar')),
    question          text NOT NULL CHECK (char_length(question) BETWEEN 3 AND 1000),
    horizon_months    int NOT NULL CHECK (horizon_months IN (3, 6, 12)),
    status            text NOT NULL DEFAULT 'queued'
                      CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
    error_code        text,
    claimed_by        text,
    queue_position    int,
    created_at        timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at        timestamptz,
    heartbeat_at      timestamptz,
    finished_at       timestamptz,
    deadline_at       timestamptz NOT NULL,
    generation_ms     int,
    manifest_id       text NOT NULL,
    snapshot_version  text,
    index_version     text
);
CREATE INDEX assistant_job_queue ON assistant_job (created_at) WHERE status = 'queued';
CREATE INDEX assistant_job_running ON assistant_job (heartbeat_at) WHERE status = 'running';
CREATE UNIQUE INDEX assistant_job_one_active_per_user ON assistant_job (user_id) WHERE status IN ('queued', 'running');

CREATE TABLE assistant_result (
    job_id              uuid PRIMARY KEY REFERENCES assistant_job (id) ON DELETE CASCADE,
    unit_id             text NOT NULL,
    output              jsonb NOT NULL,
    alias_map           jsonb NOT NULL,
    evidence_ids        text[] NOT NULL,
    checks              jsonb NOT NULL,
    timing              jsonb NOT NULL,
    forecast            jsonb,
    model               text NOT NULL,
    retrieval_degraded  boolean NOT NULL DEFAULT false
);

CREATE TABLE assistant_result_raw (
    job_id        uuid PRIMARY KEY REFERENCES assistant_job (id) ON DELETE CASCADE,
    unit_id       text NOT NULL,
    raw_text      text NOT NULL,
    failure_code  text NOT NULL,
    expires_at    timestamptz NOT NULL DEFAULT now() + interval '7 days'
);

-- Generation times feed the admission rule (G = p95, G_max = maximum of the last 50); no unit data.
CREATE TABLE generation_sample (
    id             bigserial PRIMARY KEY,
    at             timestamptz NOT NULL DEFAULT now(),
    generation_ms  int NOT NULL CHECK (generation_ms >= 0)
);

CREATE TABLE idempotency_record (
    user_id         uuid NOT NULL,
    key             text NOT NULL,
    request_sha256  text NOT NULL,
    status_code     int NOT NULL,
    response        jsonb NOT NULL,
    expires_at      timestamptz NOT NULL DEFAULT now() + interval '24 hours',
    PRIMARY KEY (user_id, key)
);

CREATE TABLE circuit_state (
    name                  text PRIMARY KEY,
    open_until            timestamptz,
    consecutive_failures  int NOT NULL DEFAULT 0
);
INSERT INTO circuit_state (name) VALUES ('llm');

-- ---------------------------------------------------------------- briefs (append-only revisions)
CREATE TABLE brief (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    unit_id              text NOT NULL REFERENCES unit (id),
    title                text NOT NULL CHECK (char_length(title) BETWEEN 3 AND 120),
    created_by           uuid NOT NULL REFERENCES app_user (id),
    status               text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'rejected')),
    ai_sourced           boolean NOT NULL DEFAULT false,
    current_revision_no  int NOT NULL DEFAULT 1,
    autosave_body        text,
    autosaved_at         timestamptz,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX brief_unit_status ON brief (unit_id, status);

CREATE TABLE brief_revision (
    brief_id        uuid NOT NULL REFERENCES brief (id) ON DELETE CASCADE,
    revision_no     int NOT NULL CHECK (revision_no >= 1),
    unit_id         text NOT NULL,
    body_markdown   text NOT NULL CHECK (char_length(body_markdown) BETWEEN 1 AND 20000),
    source_job_id   uuid,
    content_sha256  text NOT NULL,
    created_by      uuid NOT NULL REFERENCES app_user (id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (brief_id, revision_no)
);

CREATE TABLE brief_revision_evidence (
    brief_id          uuid NOT NULL,
    revision_no       int NOT NULL,
    evidence_id       text NOT NULL,
    unit_id           text NOT NULL,
    alias             text NOT NULL,
    body_en           text NOT NULL,
    body_ar           text NOT NULL,
    snapshot_version  text NOT NULL,
    frozen_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (brief_id, revision_no, evidence_id),
    FOREIGN KEY (brief_id, revision_no) REFERENCES brief_revision (brief_id, revision_no) ON DELETE CASCADE
);

CREATE TABLE brief_transition (
    id           bigserial PRIMARY KEY,
    brief_id     uuid NOT NULL,
    revision_no  int NOT NULL,
    unit_id      text NOT NULL,
    action       text NOT NULL CHECK (action IN ('approve', 'reject')),
    reason       text,
    approver_id  uuid NOT NULL REFERENCES app_user (id),
    at           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (brief_id, revision_no),
    FOREIGN KEY (brief_id, revision_no) REFERENCES brief_revision (brief_id, revision_no) ON DELETE CASCADE
);

-- ---------------------------------------------------------------- feedback, probe, deletion, audit, releases
CREATE TABLE feedback (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    unit_id        text NOT NULL REFERENCES unit (id),
    user_id        uuid NOT NULL REFERENCES app_user (id),
    target_type    text NOT NULL CHECK (target_type IN ('job', 'brief_revision')),
    target_id      text NOT NULL,
    category       text NOT NULL CHECK (category IN ('wrong_fact', 'wrong_citation', 'wrong_language', 'unhelpful', 'other')),
    comment        text NOT NULL DEFAULT '' CHECK (char_length(comment) <= 1000),
    triage_status  text NOT NULL DEFAULT 'new' CHECK (triage_status IN ('new', 'triaged', 'regression_case', 'dismissed')),
    triage_note    text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    triaged_at     timestamptz
);
CREATE INDEX feedback_status ON feedback (triage_status);

CREATE TABLE probe_result (
    id              bigserial PRIMARY KEY,
    at              timestamptz NOT NULL DEFAULT now(),
    success         boolean NOT NULL,
    latency_ms      int NOT NULL,
    step_failed     text,
    detail          text
);
CREATE INDEX probe_result_at ON probe_result USING brin (at);

CREATE TABLE deletion_request (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_ref      text NOT NULL,
    scope         text NOT NULL CHECK (scope IN ('my_questions_and_results')),
    requested_at  timestamptz NOT NULL DEFAULT now(),
    applied_at    timestamptz,
    counts        jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX deletion_request_requested ON deletion_request (requested_at);

-- actor_ref is an HMAC pseudonym of the user id; details never holds free text.
CREATE TABLE audit_event (
    id           bigserial PRIMARY KEY,
    at           timestamptz NOT NULL DEFAULT now(),
    actor_ref    text NOT NULL,
    action       text NOT NULL,
    object_type  text NOT NULL,
    object_id    text NOT NULL,
    unit_id      text,
    request_id   text NOT NULL,
    manifest_id  text,
    details      jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX audit_event_object ON audit_event (object_type, object_id);
CREATE INDEX audit_event_at ON audit_event USING brin (at);

CREATE TABLE release_manifest (
    id            text PRIMARY KEY,
    manifest      jsonb NOT NULL,
    is_active     boolean NOT NULL DEFAULT false,
    activated_at  timestamptz
);
CREATE UNIQUE INDEX release_manifest_one_active ON release_manifest (is_active) WHERE is_active;

-- ---------------------------------------------------------------- four-eyes approval (ADR-16)
-- The approver must not have authored ANY revision since the brief's first AI-sourced revision.
CREATE FUNCTION rfa_four_eyes() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    first_ai int;
BEGIN
    IF NEW.action <> 'approve' THEN
        RETURN NEW;
    END IF;
    SELECT min(revision_no) INTO first_ai
      FROM brief_revision WHERE brief_id = NEW.brief_id AND source_job_id IS NOT NULL;
    IF first_ai IS NOT NULL AND EXISTS (
           SELECT 1 FROM brief_revision
            WHERE brief_id = NEW.brief_id
              AND revision_no BETWEEN first_ai AND NEW.revision_no
              AND created_by = NEW.approver_id) THEN
        RAISE EXCEPTION 'self_approval_forbidden' USING ERRCODE = 'RF001';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER brief_transition_four_eyes BEFORE INSERT ON brief_transition
    FOR EACH ROW EXECUTE FUNCTION rfa_four_eyes();

CREATE FUNCTION rfa_mark_ai_sourced() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NEW.source_job_id IS NOT NULL THEN
        UPDATE brief SET ai_sourced = true WHERE id = NEW.brief_id;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER brief_revision_ai_flag AFTER INSERT ON brief_revision
    FOR EACH ROW EXECUTE FUNCTION rfa_mark_ai_sourced();

-- ---------------------------------------------------------------- row-level security (ADR-13)
CREATE FUNCTION rfa_allowed_units() RETURNS text[]
LANGUAGE sql STABLE AS $$
    SELECT string_to_array(coalesce(nullif(current_setting('rfa.unit_ids', true), ''), '-'), ',')
$$;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'readiness_monthly', 'budget_monthly', 'maintenance_monthly', 'personnel_monthly',
        'evidence_item', 'snapshot_evidence', 'forecast_run',
        'assistant_job', 'assistant_result', 'assistant_result_raw', 'feedback',
        'brief', 'brief_revision', 'brief_revision_evidence', 'brief_transition'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY unit_scope ON %I USING (unit_id = ANY (rfa_allowed_units())) '
                       'WITH CHECK (unit_id = ANY (rfa_allowed_units()))', t);
    END LOOP;
END $$;

ALTER TABLE threshold_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE threshold_config FORCE ROW LEVEL SECURITY;
-- Default rows (unit_id IS NULL) are visible to everyone; writes are restricted by grants (admin path only).
CREATE POLICY unit_scope ON threshold_config
    USING (unit_id IS NULL OR unit_id = ANY (rfa_allowed_units()))
    WITH CHECK (unit_id IS NULL OR unit_id = ANY (rfa_allowed_units()));

-- ---------------------------------------------------------------- narrow SECURITY DEFINER functions
-- The only cross-unit reads; they return identifiers and counts, never row content.
CREATE FUNCTION rfa_claim_job(p_worker text)
RETURNS TABLE (job_id uuid, user_id uuid, unit_id text, deadline_at timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE assistant_job j
       SET status = 'running', claimed_by = p_worker, started_at = clock_timestamp(), heartbeat_at = clock_timestamp()
     WHERE j.id = (SELECT q.id FROM assistant_job q
                    WHERE q.status = 'queued'
                    ORDER BY q.created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1)
    RETURNING j.id, j.user_id, j.unit_id, j.deadline_at
$$;

CREATE FUNCTION rfa_queue_state(p_user uuid)
RETURNS TABLE (running int, queued int, mine int, g_p95_ms int, g_max_ms int, samples int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH s AS (SELECT generation_ms FROM generation_sample ORDER BY id DESC LIMIT 50)
    SELECT (SELECT count(*) FROM assistant_job WHERE status = 'running')::int,
           (SELECT count(*) FROM assistant_job WHERE status = 'queued')::int,
           (SELECT count(*) FROM assistant_job WHERE user_id = p_user AND status IN ('queued', 'running'))::int,
           (SELECT percentile_disc(0.95) WITHIN GROUP (ORDER BY generation_ms) FROM s)::int,
           (SELECT max(generation_ms) FROM s)::int,
           (SELECT count(*) FROM s)::int
$$;

-- Stale running jobs (worker crash): fail them so the user can resubmit (F7). Returns the number reaped.
CREATE FUNCTION rfa_reap_jobs(p_stale_s int)
RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH reaped AS (
        UPDATE assistant_job
           SET status = 'failed', error_code = 'worker_interrupted', finished_at = clock_timestamp()
         WHERE (status = 'running' AND heartbeat_at < clock_timestamp() - make_interval(secs => p_stale_s))
            OR (status = 'queued' AND deadline_at < clock_timestamp())
        RETURNING 1)
    SELECT count(*)::int FROM reaped
$$;

-- FR-11: delete every question and result of one user, whatever unit it belonged to (an assignment may have been
-- removed since). Refuses while one of the user's jobs is running. Briefs keep their frozen evidence.
CREATE FUNCTION rfa_delete_user_jobs(p_user uuid)
RETURNS TABLE (jobs int, results int, raw_outputs int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    n_jobs int;
    n_results int;
    n_raw int;
BEGIN
    IF EXISTS (SELECT 1 FROM assistant_job WHERE user_id = p_user AND status = 'running') THEN
        RAISE EXCEPTION 'job_running' USING ERRCODE = 'RF002';
    END IF;
    SELECT count(*) INTO n_results FROM assistant_result r JOIN assistant_job j ON j.id = r.job_id WHERE j.user_id = p_user;
    SELECT count(*) INTO n_raw FROM assistant_result_raw r JOIN assistant_job j ON j.id = r.job_id WHERE j.user_id = p_user;
    DELETE FROM assistant_job WHERE user_id = p_user;   -- cascades to assistant_result and assistant_result_raw
    GET DIAGNOSTICS n_jobs = ROW_COUNT;
    RETURN QUERY SELECT n_jobs, n_results, n_raw;
END $$;

ALTER FUNCTION rfa_four_eyes() OWNER TO rfa_definer;
ALTER FUNCTION rfa_mark_ai_sourced() OWNER TO rfa_definer;
ALTER FUNCTION rfa_claim_job(text) OWNER TO rfa_definer;
ALTER FUNCTION rfa_queue_state(uuid) OWNER TO rfa_definer;
ALTER FUNCTION rfa_reap_jobs(int) OWNER TO rfa_definer;
ALTER FUNCTION rfa_delete_user_jobs(uuid) OWNER TO rfa_definer;
REVOKE ALL ON FUNCTION rfa_claim_job(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION rfa_queue_state(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION rfa_reap_jobs(int) FROM PUBLIC;
REVOKE ALL ON FUNCTION rfa_delete_user_jobs(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION rfa_claim_job(text) TO rfa_worker;
GRANT EXECUTE ON FUNCTION rfa_queue_state(uuid) TO rfa_api;
GRANT EXECUTE ON FUNCTION rfa_reap_jobs(int) TO rfa_scheduler;
GRANT EXECUTE ON FUNCTION rfa_delete_user_jobs(uuid) TO rfa_api, rfa_retention;

-- ---------------------------------------------------------------- privileges (least privilege per role)
GRANT USAGE ON SCHEMA public TO rfa_api, rfa_worker, rfa_ingest, rfa_retention, rfa_scheduler;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rfa_definer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO rfa_api, rfa_worker, rfa_ingest, rfa_scheduler, rfa_definer;

-- api: serves user requests; RLS applies.
GRANT SELECT ON unit, unit_alias, data_snapshot, readiness_monthly, budget_monthly, maintenance_monthly, personnel_monthly,
    evidence_item, snapshot_evidence, document, document_chunk, forecast_calibration, assistant_result,
    brief_revision_evidence, probe_result, ingestion_run, quarantine_record, release_manifest TO rfa_api;
GRANT SELECT, INSERT, UPDATE ON app_user, session, login_throttle, assistant_job, brief, idempotency_record,
    forecast_run, feedback, deletion_request TO rfa_api;
GRANT SELECT, INSERT, DELETE ON user_unit_assignment TO rfa_api;
GRANT SELECT, INSERT ON brief_revision, brief_revision_evidence, brief_transition, threshold_config, audit_event TO rfa_api;
GRANT SELECT ON circuit_state TO rfa_api;

-- worker: runs assistant jobs; RLS applies (the job's unit is set before any read).
GRANT SELECT ON unit, user_unit_assignment, app_user, data_snapshot, readiness_monthly, evidence_item, snapshot_evidence,
    document, document_chunk, forecast_calibration, threshold_config TO rfa_worker;
GRANT SELECT, UPDATE ON assistant_job, circuit_state TO rfa_worker;
GRANT SELECT, INSERT, UPDATE ON forecast_run TO rfa_worker;
GRANT INSERT ON assistant_result, assistant_result_raw, generation_sample, audit_event TO rfa_worker;

-- ingest: bulk load and publish (BYPASSRLS role).
GRANT SELECT ON unit, unit_alias TO rfa_ingest;
GRANT SELECT, INSERT, UPDATE ON data_snapshot, ingestion_run, forecast_calibration, forecast_run, document, document_chunk,
    evidence_item TO rfa_ingest;
GRANT SELECT, INSERT ON quarantine_record, readiness_monthly, budget_monthly, maintenance_monthly, personnel_monthly,
    snapshot_evidence, audit_event, threshold_config TO rfa_ingest;
GRANT SELECT, INSERT, UPDATE, DELETE ON evidence_item_staging TO rfa_ingest;
GRANT DELETE ON document_chunk, forecast_calibration, quarantine_record TO rfa_ingest;

-- retention: nightly purge (BYPASSRLS role).
GRANT SELECT, DELETE ON assistant_job, assistant_result, assistant_result_raw, session, idempotency_record, login_throttle,
    forecast_run, generation_sample, probe_result TO rfa_retention;
GRANT SELECT ON data_snapshot, snapshot_evidence, brief_revision_evidence, forecast_calibration TO rfa_retention;
GRANT DELETE ON readiness_monthly, budget_monthly, maintenance_monthly, personnel_monthly, snapshot_evidence,
    evidence_item, forecast_calibration TO rfa_retention;
GRANT SELECT ON readiness_monthly, budget_monthly, maintenance_monthly, personnel_monthly, evidence_item TO rfa_retention;
GRANT INSERT ON audit_event TO rfa_retention;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO rfa_retention;

-- scheduler: probe results, reaper, circuit state reads.
GRANT INSERT, SELECT ON probe_result TO rfa_scheduler;
GRANT SELECT ON circuit_state, data_snapshot TO rfa_scheduler;
GRANT INSERT ON audit_event TO rfa_scheduler;
