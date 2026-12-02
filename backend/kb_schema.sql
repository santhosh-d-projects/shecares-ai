-- SheCare AI — Knowledge-base vector store (kb_chunks)
-- ============================================================
-- !!! DO NOT APPLY UNTIL STEP 0 CONFIRMS THE EMBEDDING PROVIDER !!!
-- The vector dimension below (1536) is the EXPECTED value for
-- OpenRouter openai/text-embedding-3-small. Step 0 (2026-11-25) is
-- BLOCKED: the OpenRouter key could not be retrieved in this session
-- (Vercel MCP refuses to decrypt sensitive env values; no local copy
-- exists), so the embeddings endpoint could not be tested with a key.
-- The HF fallback (sentence-transformers/all-MiniLM-L6-v2, 384 dims)
-- returned HTTP 401 without a token, so it is NOT confirmed either.
-- If HF (384 dims) is the confirmed provider instead, change the two
-- vector(...) occurrences below to vector(384) AND update
-- backend/kb_embedding.json before applying.
--
-- HOW TO APPLY (verified 2026-11-25): direct psql/psycopg2 connections
-- are BLOCKED in this sandbox (egress proxy breaks Postgres SSL
-- negotiation on both db.<ref>.supabase.co:5432 and the pooler).
-- Apply with the Management API helper instead:
--   python3 ~/workspace/custom-connectors/custom.supabase/bin/mgmt.py \
--       query --ref tdtpiupntjatwvtexqju --sql "$(cat kb_schema.sql)"
-- The helper returns only the LAST statement's result, so verify
-- afterwards with separate queries (pg_indexes, pg_proc, pg_class).
-- VALIDATED 2026-11-25 on renamed probe copies of this exact file:
-- pgvector is 0.8.2, HNSW index IS created (no IVFFlat fallback needed),
-- SECURITY DEFINER function created, RLS on with zero policies, and the
-- RPC returned only the approved row (similarity 1.0) with a draft row
-- present at threshold 0.0. Probe objects were dropped afterwards; the
-- real kb_chunks table was NOT created. pgvector extension is already
-- installed on the project (0.8.2).
-- ============================================================
--
-- Supabase project: shecares-ai (ref tdtpiupntjatwvtexqju, ap-south-1)
-- Source: knowledge-base/shecare_womens_health_knowledge_base_v1.0.md
--         (v1.0, 25 Nov 2026), chunked by backend/kb_chunking.py
--         (manifest: knowledge-base/chunks-v1.0.json).
--
-- Governance (see knowledge-base/GOVERNANCE.md): this is a hackathon
-- prototype, not production. Chunks are marked review_status='approved'
-- for prototype use only; the source doc is an educational starter
-- pending clinician review. Answers must carry the disclaimer
-- "Educational information only, not a diagnosis — pending clinician
-- review."
--
-- SECURITY DESIGN (deliberate, read before changing):
-- 1. The approved-only filter lives IN THE DATABASE (match_kb_chunks
--    filters review_status = 'approved'), not just in app code, so no
--    application bug can leak draft/unreviewed content into answers.
-- 2. RLS is enabled on kb_chunks with NO permissive SELECT policy for
--    anon/authenticated on the table itself. The backend reads ONLY
--    through the match_kb_chunks RPC (SECURITY DEFINER, EXECUTE granted
--    to authenticated). Direct table reads via PostgREST are denied.
-- 3. match_kb_chunks is SECURITY DEFINER by design: it must bypass RLS
--    (there is deliberately no table SELECT policy) while still only
--    ever returning approved educational chunks. It takes only an
--    embedding, a threshold and a count — no user data, no row
--    identifiers beyond chunk_id — so it cannot leak one user's records.
--    EXECUTE is revoked from PUBLIC and granted only to authenticated.
-- 4. Indexing/upserts are done by backend/index_kb.py connecting as
--    postgres (bypasses RLS as table owner), never through PostgREST.

-- pgvector (not installed on this project yet as of 2026-11-25;
-- only pgcrypto was present). Supabase supports pgvector.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS public.kb_chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    chunk_id text UNIQUE NOT NULL,
    chunk_text text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    embedding vector(1536) NOT NULL,  -- dims: see header banner, change if provider differs
    source_version text NOT NULL DEFAULT '1.0',
    review_status text NOT NULL DEFAULT 'approved',
    created_at timestamptz NOT NULL DEFAULT now(),
    -- Keep metadata.review_status and the review_status column in sync;
    -- the RPC filters on the column, the manifest audits the metadata.
    CONSTRAINT kb_chunks_review_status_check
        CHECK (review_status IN ('approved', 'draft', 'clinician_reviewed'))
);

-- Similarity index. HNSW is preferred on pgvector >= 0.7 (Supabase ships
-- 0.8.x); fall back to IVFFlat lists=10 if HNSW is unavailable.
-- Which index was actually created is reported by the NOTICE at apply time
-- and must be recorded in the run report.
DO $$
BEGIN
    BEGIN
        CREATE INDEX IF NOT EXISTS kb_chunks_embedding_hnsw_idx
            ON public.kb_chunks
            USING hnsw (embedding vector_cosine_ops);
        RAISE NOTICE 'kb_chunks index: HNSW (vector_cosine_ops)';
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'HNSW unavailable (%), falling back to IVFFlat', SQLERRM;
        CREATE INDEX IF NOT EXISTS kb_chunks_embedding_ivfflat_idx
            ON public.kb_chunks
            USING ivfflat (embedding vector_cosine_ops) WITH (lists = 10);
        RAISE NOTICE 'kb_chunks index: IVFFlat lists=10 (vector_cosine_ops)';
    END;
END $$;

-- Row-level security: on, with NO SELECT policy for anon/authenticated.
-- Reads go through match_kb_chunks only.
ALTER TABLE public.kb_chunks ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.kb_chunks FROM anon, authenticated;

-- Retrieval RPC: approved chunks only, cosine similarity, threshold + limit.
CREATE OR REPLACE FUNCTION public.match_kb_chunks(
    query_embedding vector(1536),  -- dims: see header banner
    match_threshold float,
    match_count int
)
RETURNS TABLE (
    chunk_id text,
    chunk_text text,
    metadata jsonb,
    similarity float
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT
        kb.chunk_id,
        kb.chunk_text,
        kb.metadata,
        1 - (kb.embedding <=> query_embedding) AS similarity
    FROM public.kb_chunks AS kb
    WHERE kb.review_status = 'approved'  -- DB-enforced: draft content can never leak
      AND 1 - (kb.embedding <=> query_embedding) >= match_threshold
    ORDER BY kb.embedding <=> query_embedding ASC
    LIMIT match_count;
$$;

-- The function is a public API endpoint by default in Postgres; restrict it.
REVOKE ALL ON FUNCTION public.match_kb_chunks(vector(1536), float, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.match_kb_chunks(vector(1536), float, int) TO authenticated;

COMMENT ON TABLE public.kb_chunks IS
    'SheCare RAG chunks (KB v1.0). Prototype only, pending clinician review. Read via match_kb_chunks RPC only; RLS on with no table SELECT policy.';
COMMENT ON FUNCTION public.match_kb_chunks(vector(1536), float, int) IS
    'Returns approved-only KB chunks by cosine similarity. Approved-only filter is enforced here in the DB.';
