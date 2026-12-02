"""SheCare AI — Personalized AI Health Companion services.

Server-side only. The service-role key is never used here: every
PostgREST call carries the *user's own* Bearer token, so Supabase RLS
(auth.uid() = user_id) enforces per-user isolation at the database
layer as well as in the service code.
"""
