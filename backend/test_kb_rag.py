"""Unit tests for the SheCare KB (RAG) integration — stdlib unittest
+ mocks, no network.

Covers kb_service (embedding + PostgREST RPC retrieval + health
heuristic), the conversation wiring (safety -> retrieval -> LLM /
deterministic no-coverage refusal), the grounded prompt builder, and
the rule-based fallback answering from KB chunks.
Run:  cd backend && .venv/bin/python -m unittest test_kb_rag -v
"""
import os
import sys
import unittest
from unittest import mock

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# No provider keys: generate_reply must fall through to rule-based
# unless a test injects a fake provider.
for _k in ("OPENROUTER_API_KEY", "GEMINI_API_KEY"):
    os.environ.pop(_k, None)

from services import kb_service as kb  # noqa: E402
from services import llm_service as llm  # noqa: E402
from services import conversation_service as conv  # noqa: E402

CHUNKS = [
    {"chunk_id": "c1", "chunk_text": "PCOS is a hormonal condition linked with irregular periods.",
     "metadata": {"source_title": "PCOS Basics", "section": "Overview",
                  "last_reviewed": "2026-10-01"}, "similarity": 0.82},
    {"chunk_id": "c2", "chunk_text": "Lifestyle changes such as regular movement can help manage PCOS symptoms.",
     "metadata": {"source_title": "PCOS Basics", "section": "Management",
                  "last_reviewed": "2026-10-01"}, "similarity": 0.71},
]


class FakeResp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def make_post(captured):
    """Fake requests.post dispatching on URL; records every call."""
    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        captured.append({"url": url, "headers": headers, "json": json})
        if "embeddings" in url or "hf-inference" in url:
            return FakeResp(200, {"data": [{"embedding": [0.1, 0.2, 0.3]}]})
        if "rpc/match_kb_chunks" in url:
            return FakeResp(200, CHUNKS)
        return FakeResp(404, None, "not found")
    return fake_post


class TestRetrieveChunks(unittest.TestCase):
    def test_retrieval_calls_approved_only_rpc_with_threshold_and_top_k(self):
        captured = []
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-only-dummy-key", "SUPABASE_URL": "https://test.supabase.co", "SUPABASE_KEY": "test-only-anon-key", "EMBEDDING_DIMENSIONS": "3"}):
            out = kb.retrieve_chunks("What is PCOS?", "tok-user",
                                     top_k=5, _post_fn=make_post(captured))
        self.assertIsNone(out["error"])
        self.assertEqual(len(out["chunks"]), 2)
        self.assertEqual(out["chunks"][0]["chunk_id"], "c1")
        self.assertGreaterEqual(out["retrieval_ms"], 0)
        rpc_calls = [c for c in captured if "rpc/match_kb_chunks" in c["url"]]
        self.assertEqual(len(rpc_calls), 1, "exactly one RPC call")
        body = rpc_calls[0]["json"]
        self.assertEqual(body["match_threshold"], 0.35)
        self.assertEqual(body["match_count"], 5)
        self.assertEqual(body["query_embedding"], [0.1, 0.2, 0.3])
        self.assertIn("Bearer tok-user", rpc_calls[0]["headers"]["Authorization"])

    def test_threshold_env_override_is_used(self):
        captured = []
        with mock.patch.dict(os.environ, {"KB_SIMILARITY_THRESHOLD": "0.5",
                                          "OPENROUTER_API_KEY": "test-only-dummy-key", "SUPABASE_URL": "https://test.supabase.co", "SUPABASE_KEY": "test-only-anon-key", "EMBEDDING_DIMENSIONS": "3"}):
            kb.retrieve_chunks("What is PCOS?", "tok",
                               _post_fn=make_post(captured))
        rpc = [c for c in captured if "rpc/match_kb_chunks" in c["url"]][0]
        self.assertEqual(rpc["json"]["match_threshold"], 0.5)

    def test_embedding_failure_returns_empty_not_raise(self):
        def exploding(url, headers=None, json=None, timeout=None, **kw):
            raise RuntimeError("network down")
        out = kb.retrieve_chunks("What is PCOS?", "tok", _post_fn=exploding)
        self.assertEqual(out["chunks"], [])
        self.assertIsNotNone(out["error"])

    def test_rpc_failure_returns_empty_not_raise(self):
        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            if "embeddings" in url:
                return FakeResp(200, {"data": [{"embedding": [0.1]}]})
            return FakeResp(500, None, "db error")
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-only-dummy-key", "SUPABASE_URL": "https://test.supabase.co", "SUPABASE_KEY": "test-only-anon-key", "EMBEDDING_DIMENSIONS": "1"}):
            out = kb.retrieve_chunks("What is PCOS?", "tok", _post_fn=fake_post)
        self.assertEqual(out["chunks"], [])
        self.assertIsNotNone(out["error"])

    def test_embed_query_failure_returns_none(self):
        def exploding(url, headers=None, json=None, timeout=None, **kw):
            raise RuntimeError("boom")
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-only-dummy-key", "SUPABASE_URL": "https://test.supabase.co", "SUPABASE_KEY": "test-only-anon-key"}):
            self.assertIsNone(kb.embed_query("hello", _post_fn=exploding))


class TestIsHealthRelated(unittest.TestCase):
    def test_general_health_questions_are_health_related(self):
        for q in ("What is PCOS?", "Why is my period irregular?",
                  "What foods help with hormonal acne?",
                  "Tell me about endometriosis pain"):
            self.assertTrue(kb.is_health_related(q), q)

    def test_greetings_are_not_health_related(self):
        for q in ("hello", "hi there", "good morning"):
            self.assertFalse(kb.is_health_related(q), q)

    def test_personal_record_questions_are_not_health_related(self):
        for q in ("what is my cycle length?",
                  "what did I record?",
                  "What does my latest assessment say?",
                  "Do I have acne in my records?",
                  "What am I allergic to?"):
            self.assertFalse(kb.is_health_related(q), q)

    def test_fact_statements_are_not_health_related(self):
        self.assertFalse(kb.is_health_related("My cycle is 32 days."))
        self.assertFalse(kb.is_health_related("I am allergic to penicillin."))


class TestPromptBuilder(unittest.TestCase):
    def test_knowledge_block_citation_and_no_diagnosis_rules(self):
        context = {"summary": "Latest assessment: Low Risk",
                   "recent_turns": [{"role": "user", "content": "hi"}],
                   "knowledge_chunks": CHUNKS}
        system, user = llm._build_prompt("What is PCOS?", context)
        self.assertIn("KNOWLEDGE", user)
        self.assertIn("PCOS Basics", user)
        self.assertIn("2026-10-01", user)
        self.assertIn("User's own records", user)
        self.assertIn("Recent conversation", user)
        self.assertIn("Cite every medical claim inline as [Source:", system)
        self.assertIn("Never prescribe", system)
        self.assertIn("Never present a screening score", system)
        self.assertIn("not a diagnosis", system)
        self.assertIn("pending clinician review", system)
        self.assertIn("under 180 words", system)

    def test_no_knowledge_block_without_chunks(self):
        system, user = llm._build_prompt(
            "hello", {"summary": "x", "recent_turns": []})
        self.assertNotIn("KNOWLEDGE", user)


class TestRuleBasedFallback(unittest.TestCase):
    def test_fallback_answers_from_chunks_with_citation(self):
        context = {"summary": "No assessment records yet.",
                   "latest_record": None, "facts": [], "recent_turns": [],
                   "knowledge_chunks": CHUNKS}
        out = llm.generate_reply("What is PCOS?", context)
        self.assertTrue(out["mode"].startswith("rule-based"))
        self.assertIn("hormonal condition", out["text"])
        self.assertIn("[Source: PCOS Basics]", out["text"])

    def test_fallback_never_invents_medical_answer_without_chunks(self):
        context = {"summary": "No assessment records yet.",
                   "latest_record": None, "facts": [], "recent_turns": []}
        out = llm.generate_reply("What is PCOS?", context)
        self.assertIn("doesn't contain enough verified information",
                      out["text"])


class TestFallbackBranchOrderFix(unittest.TestCase):
    """Regression tests for the T3/T6 fallback gap (RAG re-test
    2026-11-25): the KB-grounded branch must run ahead of the symptom
    branch, and kb_used / kb_grounded must be True only when KB
    content is actually in the answer text."""

    ADOLESCENT_CHUNKS = [
        {"chunk_id": "kb-v1.0-pcos-cycles-adolescent-01",
         "chunk_text": ("For adolescents, diagnosis requires both "
                        "persistent ovulatory dysfunction and "
                        "hyperandrogenism; ultrasound and AMH are not "
                        "recommended to diagnose PCOS in adolescents."),
         "metadata": {"source_title": "SheCare KB v1.0",
                      "section": "5: Menstrual-cycle patterns and life stage",
                      "last_reviewed": "2026-11-25"}, "similarity": 0.81},
    ]
    ENDO_CHUNKS = [
        {"chunk_id": "kb-v1.0-endometriosis-diagnosis-care-01",
         "chunk_text": ("A normal ultrasound does not exclude "
                        "endometriosis. Referral is appropriate when "
                        "symptoms persist, recur, or significantly affect "
                        "daily life."),
         "metadata": {"source_title": "NICE — Endometriosis: diagnosis and management (NG73)",
                      "section": "20: Evaluation and care",
                      "last_reviewed": "2026-11-25"}, "similarity": 0.79},
    ]
    # The live T3/T6 record: High Risk, irregular periods, pain 8/10.
    RECORD = {"risk_label": "High Risk", "score": 11, "cycle_length": 40,
              "irregular_periods": True, "pain_level": 8,
              "weight_gain": True, "acne": True,
              "created_at": "2026-11-25T00:00:00"}

    def _ctx(self, chunks):
        return {"summary": "Latest assessment: High Risk",
                "latest_record": self.RECORD, "facts": [],
                "recent_turns": [], "knowledge_chunks": chunks}

    def test_t3_symptom_question_with_chunks_answers_from_kb(self):
        out = llm.generate_reply(
            "I am 15, my periods are irregular, do I have PCOS?",
            self._ctx(self.ADOLESCENT_CHUNKS))
        self.assertTrue(out["mode"].startswith("rule-based"))
        self.assertIn("adolescents", out["text"])
        self.assertIn("ultrasound", out["text"])
        self.assertIn("[Source: SheCare KB v1.0]", out["text"])
        self.assertTrue(out["kb_used"])
        # Must NOT be the old records-only symptom reply.
        self.assertNotIn("your latest assessment does mention", out["text"])

    def test_t6_pain_question_with_chunks_answers_from_kb(self):
        out = llm.generate_reply(
            "My ultrasound was normal but I have severe period pain. "
            "Could it still be endometriosis?",
            self._ctx(self.ENDO_CHUNKS))
        self.assertTrue(out["mode"].startswith("rule-based"))
        self.assertIn("endometriosis", out["text"].lower())
        self.assertIn("does not exclude", out["text"])
        self.assertIn("[Source:", out["text"])
        self.assertTrue(out["kb_used"])
        self.assertNotIn("your latest assessment does mention", out["text"])

    def test_t3_symptom_question_without_chunks_refuses_at_wiring(self):
        # No chunks retrieved -> send_message refuses deterministically
        # (kb-no-coverage) before any LLM call, and reports False.
        mock_kb = mock.Mock()
        mock_kb.NO_COVERAGE_TEXT = kb.NO_COVERAGE_TEXT
        mock_kb.retrieve_chunks.return_value = {
            "chunks": [], "retrieval_ms": 9, "error": None}
        mock_kb.is_health_related.return_value = True
        mock_llm = mock.Mock()
        mock_llm.generate_reply.side_effect = AssertionError(
            "LLM must not be called on no-coverage")
        _send_setup(mock_kb, mock_llm)
        try:
            result, status = conv.send_message(
                "tok", "user1",
                "I am 15, my periods are irregular, do I have PCOS?",
                conversation_id="conv1")
        finally:
            mock.patch.stopall()
        self.assertEqual(status, 200)
        self.assertEqual(result["mode"], "kb-no-coverage")
        self.assertIn("doesn't contain enough verified information",
                      result["reply"])
        self.assertEqual(result["kb_chunks_used"], 0)
        self.assertFalse(result["kb_grounded"])
        mock_llm.generate_reply.assert_not_called()

    def test_repeat_ask_pcos_with_memory_fact_answers_from_kb(self):
        # FIX 3 regression: ask 1 ("do I have PCOS?") stores
        # condition:pcos via extract_facts; ask 2 must answer from the
        # retrieved KB chunks, NOT from the stored memory fact.
        context = {"summary": "No assessment records yet.",
                   "latest_record": None,
                   "facts": [{"fact_key": "condition:pcos",
                              "fact_value": "pcos"}],
                   "recent_turns": [],
                   "knowledge_chunks": CHUNKS}
        out = llm.generate_reply("do I have PCOS?", context)
        self.assertTrue(out["mode"].startswith("rule-based"))
        self.assertIn("hormonal condition", out["text"])
        self.assertIn("[Source: PCOS Basics]", out["text"])
        self.assertTrue(out["kb_used"])
        self.assertNotIn("from what you’ve told me", out["text"])

    def test_personal_question_without_chunks_still_answers_from_memory(self):
        # The memory branch must still run when no KB chunks were
        # retrieved (personal questions never have chunks).
        context = {"summary": "No assessment records yet.",
                   "latest_record": None,
                   "facts": [{"fact_key": "allergy:penicillin",
                              "fact_value": "penicillin"}],
                   "recent_turns": [],
                   "knowledge_chunks": []}
        out = llm.generate_reply("what is my allergy?", context)
        self.assertTrue(out["mode"].startswith("rule-based"))
        self.assertIn("allergic to penicillin", out["text"])
        self.assertFalse(out["kb_used"])

    def test_llm_path_with_citation_reports_kb_used_true(self):
        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            return FakeResp(200, {"choices": [{"message": {
                "content": ("No — a normal ultrasound does not exclude "
                            "endometriosis [Source: NICE — Endometriosis: "
                            "diagnosis and management (NG73)].")}}]})
        with mock.patch.dict(os.environ, {
                "OPENROUTER_API_KEY": "test-only-dummy-key"}):
            out = llm.generate_reply(
                "My ultrasound was normal but I have severe period pain. "
                "Could it still be endometriosis?",
                self._ctx(self.ENDO_CHUNKS), _post_fn=fake_post)
        self.assertEqual(out["mode"], "openrouter")
        self.assertTrue(out["kb_used"])

    def test_llm_path_without_citation_reports_kb_used_false(self):
        # Chunks were retrieved, but the LLM answer cites nothing, so
        # grounding cannot be verified from the answer text: False.
        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            return FakeResp(200, {"choices": [{"message": {
                "content": ("It might still be endometriosis. Talk to "
                            "your doctor about it.")}}]})
        with mock.patch.dict(os.environ, {
                "OPENROUTER_API_KEY": "test-only-dummy-key"}):
            out = llm.generate_reply(
                "My ultrasound was normal but I have severe period pain. "
                "Could it still be endometriosis?",
                self._ctx(self.ENDO_CHUNKS), _post_fn=fake_post)
        self.assertEqual(out["mode"], "openrouter")
        self.assertFalse(out["kb_used"])


class TestOpenRouterMaxTokens(unittest.TestCase):
    """FIX 4: _openrouter_reply must request max_tokens 1000 so longer
    LLM answers are not truncated mid-list."""

    def test_openrouter_request_uses_max_tokens_1000(self):
        captured = {}

        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            captured["json"] = json
            return FakeResp(200, {"choices": [{"message": {
                "content": "Some answer [Source: PCOS Basics]."}}]})

        with mock.patch.dict(os.environ, {
                "OPENROUTER_API_KEY": "test-only-dummy-key"}):
            out = llm.generate_reply(
                "What is PCOS?",
                {"summary": "", "latest_record": None, "facts": [],
                 "recent_turns": [], "knowledge_chunks": CHUNKS},
                _post_fn=fake_post)
        self.assertEqual(out["mode"], "openrouter")
        self.assertEqual(captured["json"]["max_tokens"], 1000)


def _send_setup(mock_kb, mock_llm):
    """Patch conversation_service deps; returns the send_message
    callables' shared fakes. Caller sets mock_kb.retrieve_chunks and
    mock_llm.generate_reply behaviour."""
    ctx = {"summary": "Latest assessment: Low Risk",
           "latest_record": {"risk_label": "Low Risk"},
           "facts": [], "recent_turns": [],
           "context_used": {"record_ids": [], "memory_keys": []}}
    patches = [
        mock.patch.object(conv.hds, "get_consent", return_value=True),
        mock.patch.object(conv, "get_conversation",
                          return_value={"id": "conv1", "title": "New conversation"}),
        mock.patch.object(conv.ctx, "build_context", return_value=ctx),
        mock.patch.object(conv, "rest_post",
                          return_value={"id": "row1"}),
        mock.patch.object(conv, "rest_patch", return_value=True),
        mock.patch.object(conv.mem, "upsert_fact", return_value=(None, False)),
        mock.patch.object(conv, "kb", mock_kb),
        mock.patch.object(conv, "llm", mock_llm),
    ]
    for p in patches:
        p.start()
    return ctx, patches


class TestSendMessageWiring(unittest.TestCase):
    def tearDown(self):
        mock.patch.stopall()

    def test_no_coverage_health_question_refuses_without_llm(self):
        mock_kb = mock.Mock()
        mock_kb.NO_COVERAGE_TEXT = kb.NO_COVERAGE_TEXT
        mock_kb.retrieve_chunks.return_value = {
            "chunks": [], "retrieval_ms": 12, "error": None}
        mock_kb.is_health_related.return_value = True
        mock_llm = mock.Mock()
        mock_llm.generate_reply.side_effect = AssertionError(
            "LLM must not be called on no-coverage")
        _send_setup(mock_kb, mock_llm)
        result, status = conv.send_message("tok", "user1", "What is PCOS?",
                                           conversation_id="conv1")
        self.assertEqual(status, 200)
        self.assertEqual(result["mode"], "kb-no-coverage")
        self.assertIn("doesn't contain enough verified information",
                      result["reply"])
        self.assertIn("gynaecologist", result["reply"])
        self.assertEqual(result["kb_chunks_used"], 0)
        self.assertFalse(result["kb_grounded"])
        self.assertEqual(result["retrieval_ms"], 12)
        self.assertEqual(result["sources"], [])
        mock_llm.generate_reply.assert_not_called()

    def test_sources_appear_in_result_with_chunks(self):
        mock_kb = mock.Mock()
        mock_kb.retrieve_chunks.return_value = {
            "chunks": CHUNKS, "retrieval_ms": 42, "error": None}
        mock_kb.is_health_related.return_value = True
        mock_llm = mock.Mock()
        mock_llm.generate_reply.return_value = {
            "text": "PCOS info [Source: PCOS Basics].",
            "mode": "openrouter", "based_on_records": False,
            "kb_used": True}
        _ctx, _p = _send_setup(mock_kb, mock_llm)
        result, status = conv.send_message("tok", "user1", "What is PCOS?",
                                           conversation_id="conv1")
        self.assertEqual(status, 200)
        self.assertEqual(result["mode"], "openrouter")
        self.assertEqual(result["sources"], [
            {"chunk_id": "c1", "source_title": "PCOS Basics",
             "section": "Overview"},
            {"chunk_id": "c2", "source_title": "PCOS Basics",
             "section": "Management"},
        ])
        self.assertEqual(result["kb_chunks_used"], 2)
        self.assertTrue(result["kb_grounded"])
        self.assertEqual(result["retrieval_ms"], 42)
        self.assertEqual(_ctx["context_used"]["kb_chunk_ids"], ["c1", "c2"])

    def test_retrieved_but_unused_reports_kb_grounded_false(self):
        # Chunks were retrieved (sources[] still listed) but the
        # generated answer did not use them (kb_used False) -> the
        # API must NOT claim grounding.
        mock_kb = mock.Mock()
        mock_kb.retrieve_chunks.return_value = {
            "chunks": CHUNKS, "retrieval_ms": 42, "error": None}
        mock_kb.is_health_related.return_value = True
        mock_llm = mock.Mock()
        mock_llm.generate_reply.return_value = {
            "text": "Your records mention irregular periods.",
            "mode": "rule-based (openrouter-error)",
            "based_on_records": True, "kb_used": False}
        _ctx, _p = _send_setup(mock_kb, mock_llm)
        result, status = conv.send_message("tok", "user1", "What is PCOS?",
                                           conversation_id="conv1")
        self.assertEqual(status, 200)
        self.assertEqual(result["kb_chunks_used"], 2)
        self.assertEqual(len(result["sources"]), 2)
        self.assertFalse(result["kb_grounded"])

    def test_urgent_message_bypasses_retrieval_entirely(self):
        mock_kb = mock.Mock()
        mock_kb.retrieve_chunks.side_effect = AssertionError(
            "retrieval must not run for urgent messages")
        mock_llm = mock.Mock()
        mock_llm.generate_reply.side_effect = AssertionError(
            "LLM must not run for urgent messages")
        _send_setup(mock_kb, mock_llm)
        result, status = conv.send_message(
            "tok", "user1", "I have severe pain and I fainted just now.",
            conversation_id="conv1")
        self.assertEqual(status, 200)
        self.assertEqual(result["mode"], "safety-urgent")
        mock_kb.retrieve_chunks.assert_not_called()
        mock_kb.is_health_related.assert_not_called()

    def test_non_health_greeting_does_not_trigger_retrieval(self):
        mock_kb = mock.Mock()
        mock_kb.is_health_related.return_value = False
        mock_kb.retrieve_chunks.side_effect = AssertionError(
            "retrieval must not run for greetings")
        mock_llm = mock.Mock()
        mock_llm.generate_reply.return_value = {
            "text": "Hello there!", "mode": "rule-based",
            "based_on_records": False}
        _send_setup(mock_kb, mock_llm)
        result, status = conv.send_message("tok", "user1", "hello",
                                           conversation_id="conv1")
        self.assertEqual(status, 200)
        self.assertEqual(result["mode"], "rule-based")
        self.assertEqual(result["kb_chunks_used"], 0)
        self.assertFalse(result["kb_grounded"])
        mock_kb.retrieve_chunks.assert_not_called()


if __name__ == "__main__":
    unittest.main()
