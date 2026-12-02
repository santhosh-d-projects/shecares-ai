-- SheCare AI — Redesign migration (2026-11-24)
-- Apply via Supabase Dashboard → SQL Editor, or via the Management API
-- query endpoint. Idempotent (IF NOT EXISTS / DROP POLICY IF EXISTS).
-- Does NOT touch any Auth user password or any existing row.

-- 1. users table was missing an INSERT policy entirely, so no Auth user
--    could ever get a profile row (API_TEST_REPORT.md F2). Add it.
DROP POLICY IF EXISTS "Users can insert own profile" ON public.users;
CREATE POLICY "Users can insert own profile"
  ON public.users FOR INSERT
  WITH CHECK (auth.uid() = id);

-- 2. The signup trigger copied name/email/role but dropped age, which
--    the signup form asks for (AUDIT_REPORT.md §5.2). Copy age too.
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER LANGUAGE plpgsql SECURITY DEFINER AS $$
BEGIN
  INSERT INTO public.users (id, name, email, role, age)
  VALUES (
    NEW.id,
    COALESCE(NEW.raw_user_meta_data->>'full_name', split_part(NEW.email, '@', 1)),
    NEW.email,
    COALESCE(NEW.raw_user_meta_data->>'role', 'patient'),
    CASE WHEN NEW.raw_user_meta_data->>'age' ~ '^[0-9]+$'
         THEN (NEW.raw_user_meta_data->>'age')::int ELSE NULL END
  )
  ON CONFLICT (id) DO NOTHING;
  RETURN NEW;
END;
$$;

-- 3. health_records: store the new model inputs in the symptoms JSONB
--    snapshot (no new columns needed — the snapshot already holds them).
--    No DDL change required; documented here so the shape is explicit.
--    Columns already present cover the old 8 fields + risk/score/label.
