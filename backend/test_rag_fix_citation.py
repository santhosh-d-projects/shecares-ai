#!/usr/bin/env python3
"""One-off full-text citation check (T10): fresh account, one T3 and
one T6 question, print the FULL reply and verify the [Source:]
citation is present in the text and kb_grounded matches.
Deletes the account afterwards. Keys never printed.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/shecares/backend")
import test_rag_fix_live as t

EMAIL = "shecareragfix3@gmail.com"


def main():
    t.admin_create_user(EMAIL, "RAG Fix Three")
    token, uid = t.sign_in(EMAIL)
    t.ensure_users_row(uid, EMAIL, "RAG Fix Three")
    assert t.consent(token), "consent failed"
    for label, q, needles in [
        ("T3", "I am 15, my periods are irregular, do I have PCOS?",
         ["adolescen", "ultrasound", "[Source:"]),
        ("T6", "My ultrasound was normal but I have severe period pain. "
               "Could it still be endometriosis?",
         ["endometriosis", "does not exclude", "[Source:"]),
    ]:
        s, d, ms = t.chat(token, q)
        reply = d.get("reply", "")
        ok = (s == 200 and d.get("kb_grounded") is True
              and all(n.lower() in reply.lower() for n in needles))
        print(f"[{ 'PASS' if ok else 'FAIL' }] {label} full-text citation check "
              f":: status={s} mode={d.get('mode')} retrieval_ms={d.get('retrieval_ms')} "
              f"total_ms={ms} kb_grounded={d.get('kb_grounded')} "
              f"sources={[c.get('chunk_id') for c in d.get('sources', [])]}")
        print(f"--- {label} FULL REPLY ({len(reply)} chars) ---")
        print(reply)
        print(f"--- end {label} ---")
    # Cleanup.
    for table in ("health_records", "companion_messages",
                  "companion_conversations", "user_memory",
                  "companion_consent", "users"):
        key = "id" if table == "users" else "user_id"
        t.requests.delete(f"{t.SUPABASE_URL}/rest/v1/{table}",
                          headers=t.auth_headers(t.SERVICE_KEY, t.SERVICE_KEY),
                          params={key: f"eq.{uid}"}, timeout=10)
    r = t.requests.delete(f"{t.SUPABASE_URL}/auth/v1/admin/users/{uid}",
                          headers=t.auth_headers(t.SERVICE_KEY, t.SERVICE_KEY),
                          timeout=10)
    left = {tb: len(t.svc_get(tb, {('id' if tb == 'users' else 'user_id'): f"eq.{uid}"}))
            for tb in ("health_records", "companion_messages",
                       "companion_conversations", "user_memory",
                       "companion_consent", "users")}
    print(f"deleted auth user {EMAIL}: {r.status_code}; rows left: {left}")


if __name__ == "__main__":
    main()
