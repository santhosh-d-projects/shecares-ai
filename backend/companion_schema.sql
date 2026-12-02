-- ═══════════════════════════════════════════════════════════════
-- SheCare AI — Personalized AI Health Companion schema
-- Run in: Supabase Dashboard → SQL Editor → Run
--   (or via Management API: mgmt.py query --ref tdtpiupntjatwvtexqju
--    --sql "$(cat companion_schema.sql)")
-- Safe to re-run: all objects use IF NOT EXISTS / DROP POLICY IF EXISTS.
-- Requires the base schema (supabase_schema.sql) — companion tables
-- reference public.users(id) and auth.users via RLS auth.uid().
-- ═══════════════════════════════════════════════════════════════

-- ─────────────────────────────────────────────
-- 1. COMPANION_CONVERSATIONS — one chat thread per user
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.companion_conversations (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
  title       TEXT NOT NULL DEFAULT 'New conversation',
  created_at  TIMESTAMPTZ DEFAULT NOW(),
  updated_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_companion_conversations_user_id
  ON public.companion_conversations(user_id);
CREATE INDEX IF NOT EXISTS idx_companion_conversations_updated_at
  ON public.companion_conversations(updated_at DESC);

-- ─────────────────────────────────────────────
-- 2. COMPANION_MESSAGES — user/assistant turns in a conversation
--    context_used records which personal records informed the reply
--    (record ids / memory keys only — never another user's data).
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.companion_messages (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id UUID NOT NULL REFERENCES public.companion_conversations(id)
                      ON DELETE CASCADE,
  user_id         UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
  role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
  content         TEXT NOT NULL,
  context_used    JSONB DEFAULT '{}'::jsonb,
  created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_companion_messages_conversation_id
  ON public.companion_messages(conversation_id);
CREATE INDEX IF NOT EXISTS idx_companion_messages_user_id
  ON public.companion_messages(user_id);
CREATE INDEX IF NOT EXISTS idx_companion_messages_created_at
  ON public.companion_messages(created_at ASC);

-- ─────────────────────────────────────────────
-- 3. USER_MEMORY — long-term facts the companion remembers
--    (e.g. allergies, cycle notes, preferences, corrected symptoms).
--    One row per (user_id, fact_key): a correction UPDATES the fact
--    instead of storing a duplicate/contradiction.
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.user_memory (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
  fact_key    TEXT NOT NULL,
  fact_value  TEXT NOT NULL,
  source      TEXT NOT NULL DEFAULT 'chat'
              CHECK (source IN ('chat', 'assessment', 'profile', 'user')),
  confidence  NUMERIC(3,2) DEFAULT 0.80 CHECK (confidence >= 0 AND confidence <= 1),
  created_at  TIMESTAMPTZ DEFAULT NOW(),
  updated_at  TIMESTAMPTZ DEFAULT NOW(),
  CONSTRAINT user_memory_user_fact_unique UNIQUE (user_id, fact_key)
);

CREATE INDEX IF NOT EXISTS idx_user_memory_user_id
  ON public.user_memory(user_id);
CREATE INDEX IF NOT EXISTS idx_user_memory_fact_key
  ON public.user_memory(fact_key);

-- ─────────────────────────────────────────────
-- 4. COMPANION_CONSENT — per-user opt-in to use health records
--    Chat returns 403 until a row exists with consented = true.
--    Stored as its own table (not a column on users) so consent can be
--    granted/revoked/audited without touching the profile.
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.companion_consent (
  user_id     UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
  consented   BOOLEAN NOT NULL DEFAULT FALSE,
  updated_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────
-- 5. updated_at maintenance (reuse base-schema helper if present)
-- ─────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.update_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at = NOW(); RETURN NEW; END;
$$;

DROP TRIGGER IF EXISTS set_companion_conversations_updated_at
  ON public.companion_conversations;
CREATE TRIGGER set_companion_conversations_updated_at
  BEFORE UPDATE ON public.companion_conversations
  FOR EACH ROW EXECUTE FUNCTION public.update_updated_at();

DROP TRIGGER IF EXISTS set_user_memory_updated_at ON public.user_memory;
CREATE TRIGGER set_user_memory_updated_at
  BEFORE UPDATE ON public.user_memory
  FOR EACH ROW EXECUTE FUNCTION public.update_updated_at();

DROP TRIGGER IF EXISTS set_companion_consent_updated_at ON public.companion_consent;
CREATE TRIGGER set_companion_consent_updated_at
  BEFORE UPDATE ON public.companion_consent
  FOR EACH ROW EXECUTE FUNCTION public.update_updated_at();

-- ═══════════════════════════════════════════════════════════════
-- ROW LEVEL SECURITY — a user can only read/write their own rows.
-- The backend also enforces this with the service/anon key + the
-- verified token user id; RLS is the second layer for direct
-- (Supabase-JS) access.
-- ═══════════════════════════════════════════════════════════════
ALTER TABLE public.companion_conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.companion_messages      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_memory             ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.companion_consent       ENABLE ROW LEVEL SECURITY;

-- ── COMPANION_CONVERSATIONS ──
DROP POLICY IF EXISTS "Users see only their own companion conversations"
  ON public.companion_conversations;
CREATE POLICY "Users see only their own companion conversations"
  ON public.companion_conversations FOR SELECT
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users create only their own companion conversations"
  ON public.companion_conversations;
CREATE POLICY "Users create only their own companion conversations"
  ON public.companion_conversations FOR INSERT
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users update only their own companion conversations"
  ON public.companion_conversations;
CREATE POLICY "Users update only their own companion conversations"
  ON public.companion_conversations FOR UPDATE
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users delete only their own companion conversations"
  ON public.companion_conversations;
CREATE POLICY "Users delete only their own companion conversations"
  ON public.companion_conversations FOR DELETE
  USING (auth.uid() = user_id);

-- ── COMPANION_MESSAGES ──
DROP POLICY IF EXISTS "Users see only their own companion messages"
  ON public.companion_messages;
CREATE POLICY "Users see only their own companion messages"
  ON public.companion_messages FOR SELECT
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users create only their own companion messages"
  ON public.companion_messages;
CREATE POLICY "Users create only their own companion messages"
  ON public.companion_messages FOR INSERT
  WITH CHECK (auth.uid() = user_id);

-- ── USER_MEMORY ──
DROP POLICY IF EXISTS "Users see only their own memory facts"
  ON public.user_memory;
CREATE POLICY "Users see only their own memory facts"
  ON public.user_memory FOR SELECT
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users create only their own memory facts"
  ON public.user_memory;
CREATE POLICY "Users create only their own memory facts"
  ON public.user_memory FOR INSERT
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users update only their own memory facts"
  ON public.user_memory;
CREATE POLICY "Users update only their own memory facts"
  ON public.user_memory FOR UPDATE
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users delete only their own memory facts"
  ON public.user_memory;
CREATE POLICY "Users delete only their own memory facts"
  ON public.user_memory FOR DELETE
  USING (auth.uid() = user_id);

-- ── COMPANION_CONSENT ──
DROP POLICY IF EXISTS "Users see only their own companion consent"
  ON public.companion_consent;
CREATE POLICY "Users see only their own companion consent"
  ON public.companion_consent FOR SELECT
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users set only their own companion consent"
  ON public.companion_consent;
CREATE POLICY "Users set only their own companion consent"
  ON public.companion_consent FOR INSERT
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users update only their own companion consent"
  ON public.companion_consent;
CREATE POLICY "Users update only their own companion consent"
  ON public.companion_consent FOR UPDATE
  USING (auth.uid() = user_id);
