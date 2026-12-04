-- Phase 3: uploaded documents, advisory extractions, AI usage counter and result cache.
-- Parsed text is stored AES-GCM encrypted (text_enc); nothing here ever stores raw document text in the clear.

ALTER TABLE documents
  ADD COLUMN doc_type text NOT NULL DEFAULT 'transcript',
  ADD COLUMN uploaded_by uuid,
  ADD COLUMN text_enc bytea,
  ADD COLUMN parse_error text,
  ADD COLUMN injection_flags jsonb NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE documents ADD CONSTRAINT documents_status_chk
  CHECK (status IN ('uploaded','parsed','rejected','extracted','manual_route'));
ALTER TABLE documents ADD CONSTRAINT documents_type_chk
  CHECK (doc_type IN ('transcript','income_certificate','recommendation_letter','national_id'));
ALTER TABLE documents ADD CONSTRAINT documents_mime_chk
  CHECK (mime IN ('application/pdf','image/png','image/jpeg'));
CREATE UNIQUE INDEX documents_app_sha_idx ON documents (tenant_id, application_id, sha256);

ALTER TABLE extractions
  ADD COLUMN provider text,
  ADD COLUMN prompt_version text,
  ADD COLUMN route_reason text,
  ADD COLUMN injection_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN confirmed_by uuid,
  ADD COLUMN confirmed_at timestamptz;
ALTER TABLE extractions ADD CONSTRAINT extractions_status_chk
  CHECK (status IN ('suggested','manual_route','confirmed'));
CREATE UNIQUE INDEX extractions_doc_idx ON extractions (tenant_id, document_id);

-- Suggestions are advisory (I8): one row per application, replaced only by the suggester.
ALTER TABLE suggestions ADD CONSTRAINT suggestions_status_chk CHECK (status IN ('suggested','manual_route'));
CREATE UNIQUE INDEX suggestions_app_idx ON suggestions (tenant_id, application_id);

CREATE TABLE ai_usage (
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  day date NOT NULL,
  requests int NOT NULL DEFAULT 0,
  PRIMARY KEY (tenant_id, day)
);

CREATE TABLE ai_cache (
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
  cache_key text NOT NULL,
  result jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, cache_key)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['ai_usage','ai_cache']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant())', t);
  END LOOP;
END $$;

GRANT SELECT, INSERT, UPDATE ON ai_usage, ai_cache TO app;

-- New job kinds (the CHECK on jobs.kind is the unnamed inline one, so it is named jobs_kind_check by Postgres).
ALTER TABLE jobs DROP CONSTRAINT jobs_kind_check;
ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check
  CHECK (kind IN ('eligibility_check','award_plan','document_parse','document_extract','suggest'));
