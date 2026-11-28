-- Scholarship Review Assistant: schema, RLS, triggers (CLAUDE.md section 6).
-- Runs as the OWNER role. The runtime role "app" is non-owner, no BYPASSRLS, and has no DELETE anywhere.

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app') THEN
    CREATE ROLE app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END $$;

CREATE OR REPLACE FUNCTION app_tenant() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$;

CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN NEW.updated_at := now(); RETURN NEW; END $$;

CREATE TABLE tenants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1
);

-- Common columns (section 6.1) are repeated literally on every table.

CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  email text NOT NULL CHECK (length(email) BETWEEN 3 AND 254),
  password_hash text NOT NULL,
  role text NOT NULL CHECK (role IN ('admin','committee','reviewer','applicant')),
  active boolean NOT NULL DEFAULT true,
  failed_logins int NOT NULL DEFAULT 0,
  locked_until timestamptz,
  UNIQUE (tenant_id, id)
);
CREATE UNIQUE INDEX users_email_uq ON users (tenant_id, lower(email));

CREATE TABLE auth_tokens (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  user_id uuid NOT NULL,
  token_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, user_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE scholarships (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  name text NOT NULL,
  rule_version text NOT NULL,
  budget numeric(14,2) NOT NULL CHECK (budget >= 0),
  status text NOT NULL CHECK (status IN ('draft','open','closed','allocated')),
  rules jsonb NOT NULL,
  rubric jsonb NOT NULL,
  mask_fields jsonb NOT NULL DEFAULT '[]'::jsonb,
  UNIQUE (tenant_id, id)
);

-- evidence and masked_view are stored AES-256-GCM encrypted (envelope); see docs/DECISIONS.md.
CREATE TABLE scholarship_applications (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  scholarship_id uuid NOT NULL,
  applicant_ref text NOT NULL,
  applicant_user_id uuid NOT NULL,
  evidence_enc bytea NOT NULL,
  masked_view_enc bytea NOT NULL,
  requested_amount numeric(14,2) NOT NULL CHECK (requested_amount >= 0),
  status text NOT NULL CHECK (status IN ('submitted','validated','ineligible','eligible','assigned',
     'under_review','reviewed','proposed','approved','rejected','appealed','rejected_final','published')),
  eligibility_result jsonb,
  submitted_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, scholarship_id, applicant_user_id),
  FOREIGN KEY (tenant_id, scholarship_id) REFERENCES scholarships (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, applicant_user_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT
);
CREATE INDEX apps_ref_idx ON scholarship_applications (tenant_id, applicant_ref);

CREATE TABLE conflicts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  reviewer_id uuid NOT NULL,
  application_id uuid,
  applicant_ref text,
  reason text NOT NULL,
  declared_by uuid NOT NULL,
  declared_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  CHECK (application_id IS NOT NULL OR applicant_ref IS NOT NULL),
  FOREIGN KEY (tenant_id, reviewer_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, application_id) REFERENCES scholarship_applications (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, declared_by) REFERENCES users (tenant_id, id) ON DELETE RESTRICT
);
CREATE INDEX conflicts_reviewer_idx ON conflicts (tenant_id, reviewer_id);

CREATE TABLE reviewer_assignments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  application_id uuid NOT NULL,
  reviewer_id uuid NOT NULL,
  status text NOT NULL DEFAULT 'assigned' CHECK (status IN ('assigned','completed')),
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, application_id, reviewer_id),
  FOREIGN KEY (tenant_id, application_id) REFERENCES scholarship_applications (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, reviewer_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT
);

-- A review can only exist for an existing assignment (composite FK) and never for a conflicted pair (trigger).
CREATE TABLE reviews (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  application_id uuid NOT NULL,
  reviewer_id uuid NOT NULL,
  scores jsonb NOT NULL,
  weighted_total numeric(10,4) NOT NULL,
  rule_version text NOT NULL,
  signature bytea,
  signed_payload_hash text,
  signer_key_id text,
  signed_at timestamptz,
  status text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted')),
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, application_id, reviewer_id),
  FOREIGN KEY (tenant_id, application_id, reviewer_id)
    REFERENCES reviewer_assignments (tenant_id, application_id, reviewer_id) ON DELETE RESTRICT
);

-- documents / extractions / suggestions: schema only in Phase 2; logic arrives in Phase 3.
CREATE TABLE documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  application_id uuid NOT NULL,
  object_key text NOT NULL,
  sha256 text NOT NULL,
  mime text NOT NULL,
  size_bytes bigint NOT NULL,
  page_count int,
  status text NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, application_id) REFERENCES scholarship_applications (tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE extractions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  document_id uuid NOT NULL,
  fields jsonb NOT NULL,
  confidence jsonb NOT NULL,
  source_spans jsonb NOT NULL,
  model_version text,
  status text NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE suggestions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  application_id uuid NOT NULL,
  category text NOT NULL,
  priority text NOT NULL,
  confidence numeric(5,4),
  model_version text,
  status text NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, application_id) REFERENCES scholarship_applications (tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE scores_snapshots (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  scholarship_id uuid NOT NULL,
  payload jsonb NOT NULL,
  payload_hash text NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, scholarship_id) REFERENCES scholarships (tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE award_plans (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  scholarship_id uuid NOT NULL,
  reviewed_scores_snapshot uuid NOT NULL,
  kind text NOT NULL DEFAULT 'allocation' CHECK (kind IN ('allocation','appeal')),
  status text NOT NULL CHECK (status IN ('proposed','approved','rejected')),
  total numeric(14,2) NOT NULL CHECK (total >= 0),
  input_hash text NOT NULL,
  rule_version text NOT NULL,
  policy_version text NOT NULL,
  items jsonb NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, scholarship_id) REFERENCES scholarships (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, reviewed_scores_snapshot) REFERENCES scores_snapshots (tenant_id, id) ON DELETE RESTRICT
);
-- One snapshot yields at most one allocation plan: a replayed job cannot create a second one.
CREATE UNIQUE INDEX award_plans_snapshot_uq ON award_plans (tenant_id, reviewed_scores_snapshot) WHERE kind = 'allocation';

CREATE TABLE awards (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  scholarship_id uuid NOT NULL,
  application_id uuid NOT NULL,
  amount numeric(14,2) NOT NULL CHECK (amount > 0),
  status text NOT NULL CHECK (status IN ('proposed','approved','withdrawn')),
  approved_by uuid,
  plan_id uuid NOT NULL,
  reason jsonb NOT NULL,
  approved_version int,
  rule_version text NOT NULL,
  scores_snapshot_id uuid NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, scholarship_id) REFERENCES scholarships (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, application_id) REFERENCES scholarship_applications (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, plan_id) REFERENCES award_plans (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, scores_snapshot_id) REFERENCES scores_snapshots (tenant_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, approved_by) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CHECK (status <> 'approved' OR (approved_by IS NOT NULL AND approved_version IS NOT NULL))
);
CREATE UNIQUE INDEX awards_live_uq ON awards (tenant_id, application_id) WHERE status IN ('proposed','approved');

CREATE TABLE decisions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  resource_type text NOT NULL,
  resource_id uuid NOT NULL,
  decision text NOT NULL CHECK (decision IN ('approve','reject')),
  reason text NOT NULL,
  approved_version int NOT NULL,
  rule_version text NOT NULL,
  signer_id uuid NOT NULL,
  signed_at timestamptz NOT NULL,
  signature bytea NOT NULL,
  signed_payload_hash text NOT NULL,
  signer_key_id text NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, signer_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT
);
CREATE INDEX decisions_res_idx ON decisions (tenant_id, resource_type, resource_id);

CREATE TABLE appeals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  application_id uuid NOT NULL,
  evidence_enc bytea NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','decided')),
  opened_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, application_id),
  FOREIGN KEY (tenant_id, application_id) REFERENCES scholarship_applications (tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  kind text NOT NULL CHECK (kind IN ('eligibility_check','award_plan')),
  state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','running','succeeded','failed')),
  progress int NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  input_ref text NOT NULL,
  params jsonb NOT NULL DEFAULT '{}'::jsonb,
  output_refs jsonb NOT NULL DEFAULT '{}'::jsonb,
  error_code text,
  attempts int NOT NULL DEFAULT 0,
  idempotency_key text NOT NULL,
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE outbox (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  job_id uuid NOT NULL,
  payload jsonb NOT NULL,
  dispatched_at timestamptz,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, job_id) REFERENCES jobs (tenant_id, id) ON DELETE RESTRICT
);
CREATE INDEX outbox_pending_idx ON outbox (created_at) WHERE dispatched_at IS NULL;

CREATE TABLE audit_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  actor uuid,
  version int NOT NULL DEFAULT 1,
  action text NOT NULL,
  resource_type text NOT NULL,
  resource_id uuid,
  before_hash text,
  after_hash text,
  request_id text,
  at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id)
);
CREATE INDEX audit_res_idx ON audit_events (tenant_id, resource_type, resource_id);

-- ---------------------------------------------------------------------------
-- Invariant triggers. Custom SQLSTATEs: CK001 conflict of interest, CK002 budget, CK003 immutable row.
-- ---------------------------------------------------------------------------

-- I1: a conflicted reviewer can never be assigned to or score that applicant.
CREATE OR REPLACE FUNCTION reject_conflicted_reviewer() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ref text;
BEGIN
  SELECT applicant_ref INTO ref FROM scholarship_applications
   WHERE tenant_id = NEW.tenant_id AND id = NEW.application_id;
  IF EXISTS (SELECT 1 FROM conflicts c
              WHERE c.tenant_id = NEW.tenant_id AND c.reviewer_id = NEW.reviewer_id
                AND (c.application_id = NEW.application_id OR (c.applicant_ref IS NOT NULL AND c.applicant_ref = ref))) THEN
    RAISE EXCEPTION 'CONFLICT_OF_INTEREST: reviewer has a declared conflict with this applicant' USING ERRCODE = 'CK001';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER no_conflict BEFORE INSERT OR UPDATE OF reviewer_id, application_id ON reviewer_assignments
  FOR EACH ROW EXECUTE FUNCTION reject_conflicted_reviewer();
CREATE TRIGGER no_conflict BEFORE INSERT OR UPDATE OF reviewer_id, application_id ON reviews
  FOR EACH ROW EXECUTE FUNCTION reject_conflicted_reviewer();

-- I2: approved awards never exceed the scholarship budget (parent row locked FOR UPDATE).
CREATE OR REPLACE FUNCTION enforce_award_budget() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b numeric; s numeric;
BEGIN
  IF NEW.status <> 'approved' THEN RETURN NEW; END IF;
  SELECT budget INTO b FROM scholarships
   WHERE tenant_id = NEW.tenant_id AND id = NEW.scholarship_id FOR UPDATE;
  SELECT COALESCE(SUM(amount), 0) INTO s FROM awards
   WHERE tenant_id = NEW.tenant_id AND scholarship_id = NEW.scholarship_id AND status = 'approved' AND id <> NEW.id;
  IF s + NEW.amount > b THEN
    RAISE EXCEPTION 'BUDGET_EXCEEDED: approved awards would exceed the scholarship budget' USING ERRCODE = 'CK002';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER budget BEFORE INSERT OR UPDATE ON awards FOR EACH ROW EXECUTE FUNCTION enforce_award_budget();

-- I4: immutable rows. Approved awards, decisions, snapshots, audit events, signed reviews.
CREATE OR REPLACE FUNCTION block_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'IMMUTABLE_ROW: % rows cannot be changed or deleted', TG_TABLE_NAME USING ERRCODE = 'CK003';
END $$;
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON scores_snapshots FOR EACH ROW EXECUTE FUNCTION block_mutation();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION block_mutation();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON decisions FOR EACH ROW EXECUTE FUNCTION block_mutation();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON reviews FOR EACH ROW EXECUTE FUNCTION block_mutation();

CREATE OR REPLACE FUNCTION block_approved_award_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'approved' THEN
    RAISE EXCEPTION 'IMMUTABLE_ROW: approved awards cannot be changed or deleted' USING ERRCODE = 'CK003';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER immutable_approved BEFORE UPDATE OR DELETE ON awards
  FOR EACH ROW EXECUTE FUNCTION block_approved_award_mutation();

-- ---------------------------------------------------------------------------
-- Row-level security on every tenant table; updated_at trigger
-- ---------------------------------------------------------------------------
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tenants USING (id = app_tenant()) WITH CHECK (id = app_tenant());

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['users','auth_tokens','scholarships','scholarship_applications','conflicts',
    'reviewer_assignments','reviews','documents','extractions','suggestions','scores_snapshots','award_plans',
    'awards','decisions','appeals','jobs','outbox','audit_events']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant())', t);
    EXECUTE format('CREATE TRIGGER touch BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION touch_updated_at()', t);
  END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- Pre-authentication lookups: the tenant is not known yet, so these few narrow SECURITY DEFINER
-- functions (owned by the owner role) are the only way the app role can read across tenants.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION auth_users_by_email(p_email text)
RETURNS TABLE (id uuid, tenant_id uuid, password_hash text, role text, active boolean, locked_until timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = public AS
$$ SELECT u.id, u.tenant_id, u.password_hash, u.role, u.active, u.locked_until
     FROM users u WHERE lower(u.email) = lower(p_email) $$;

CREATE OR REPLACE FUNCTION auth_note_login(p_user uuid, p_success boolean, p_max int, p_lock_seconds int)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF p_success THEN
    UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = p_user;
  ELSE
    UPDATE users SET failed_logins = failed_logins + 1,
           locked_until = CASE WHEN failed_logins + 1 >= p_max
                               THEN now() + make_interval(secs => p_lock_seconds) ELSE locked_until END
     WHERE id = p_user;
  END IF;
END $$;

CREATE OR REPLACE FUNCTION auth_token_lookup(p_hash text)
RETURNS TABLE (token_id uuid, user_id uuid, tenant_id uuid, role text, active boolean,
               expires_at timestamptz, revoked_at timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = public AS
$$ SELECT t.id, t.user_id, t.tenant_id, u.role, u.active, t.expires_at, t.revoked_at
     FROM auth_tokens t JOIN users u ON u.tenant_id = t.tenant_id AND u.id = t.user_id
    WHERE t.token_hash = p_hash $$;

CREATE OR REPLACE FUNCTION auth_default_tenant() RETURNS uuid
LANGUAGE sql SECURITY DEFINER SET search_path = public AS
$$ SELECT id FROM tenants ORDER BY created_at, id LIMIT 1 $$;

-- Outbox dispatcher access (no tenant context exists for the beat process).
CREATE OR REPLACE FUNCTION outbox_pending(p_limit int)
RETURNS TABLE (id uuid, tenant_id uuid, job_id uuid, payload jsonb)
LANGUAGE sql SECURITY DEFINER SET search_path = public AS
$$ SELECT o.id, o.tenant_id, o.job_id, o.payload FROM outbox o
    WHERE o.dispatched_at IS NULL ORDER BY o.created_at, o.id LIMIT p_limit $$;

CREATE OR REPLACE FUNCTION outbox_mark_dispatched(p_id uuid) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public AS
$$ UPDATE outbox SET dispatched_at = now() WHERE id = p_id AND dispatched_at IS NULL $$;

-- Public award list (I7): the function itself only ever returns allowlisted columns.
CREATE OR REPLACE FUNCTION public_awards(p_scholarship uuid)
RETURNS TABLE (award_ref text, programme text, amount numeric)
LANGUAGE sql SECURITY DEFINER SET search_path = public AS
$$ SELECT 'AWD-' || upper(substr(replace(a.id::text, '-', ''), 1, 10)), s.name, a.amount
     FROM awards a
     JOIN scholarships s ON s.tenant_id = a.tenant_id AND s.id = a.scholarship_id
     JOIN scholarship_applications p ON p.tenant_id = a.tenant_id AND p.id = a.application_id
    WHERE a.scholarship_id = p_scholarship AND a.status = 'approved' AND p.status = 'published'
    ORDER BY 1 $$;

-- ---------------------------------------------------------------------------
-- Privileges: the app role may read/insert/update; it can never DELETE. Immutable tables: no UPDATE grant either.
-- ---------------------------------------------------------------------------
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app;
GRANT SELECT ON tenants TO app;
GRANT SELECT, INSERT, UPDATE ON users, auth_tokens, scholarships, scholarship_applications, conflicts,
  reviewer_assignments, documents, extractions, suggestions, award_plans, awards, appeals, jobs, outbox TO app;
GRANT SELECT, INSERT ON reviews, scores_snapshots, decisions, audit_events TO app;
GRANT EXECUTE ON FUNCTION app_tenant(), touch_updated_at(), reject_conflicted_reviewer(), enforce_award_budget(),
  block_mutation(), block_approved_award_mutation(), auth_users_by_email(text),
  auth_note_login(uuid, boolean, int, int), auth_token_lookup(text), auth_default_tenant(), public_awards(uuid),
  outbox_pending(int), outbox_mark_dispatched(uuid) TO app;
