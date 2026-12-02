# SheCare Knowledge Base — Governance Note

Source: `shecare_womens_health_knowledge_base_v1.0.md` (v1.0, prepared
25 November 2026, Parts A–J, 26 numbered sections). This is the versioned
import source for the SheCare AI RAG store (`kb_chunks`, `source_version='1.0'`).

## Status: hackathon prototype, NOT production

The source document's own clinical governance notice states:

> This is an educational knowledge-base starter, not a clinical protocol or
> a substitute for review by a qualified gynaecologist/endocrinologist.
> Before production use, have the content reviewed and approved by
> qualified clinicians familiar with Indian practice. Keep source/version
> metadata and schedule periodic review. Do not use this content to
> diagnose an individual.

That notice is preserved verbatim in the imported chunks (chunk
`kb-v1.0-governance-01`) and must be preserved in any re-export.

## Decision (2026-11-25, prototype use)

- Imported chunks are marked `review_status="approved"` **for prototype use
  only**. "Approved" here means "approved for the hackathon prototype
  retrieval path", not "clinically approved for production".
- Before any production use, the content must be reviewed and approved by
  qualified clinicians familiar with Indian practice, per the source notice.
- Re-review at least annually, and sooner when a guideline changes
  (Monash/WHO/RCOG/ACOG/NICE sources listed in Part I of the source doc).
  Superseded medical guidance must be removed from active retrieval.

## Answer rules the retrieval layer must enforce

- Every medical answer must carry a short disclaimer: **"Educational
  information only, not a diagnosis — pending clinician review."**
- The retrieval layer MUST exclude any chunk with `review_status !=
  'approved'`. This is enforced **in the database function**
  (`match_kb_chunks` filters `review_status = 'approved'`), not just in
  application code, so no application bug can leak draft/unreviewed content.
- No answer may present a screening score, ML probability, symptom list,
  ultrasound description, or chatbot statement as a confirmed diagnosis.
- If retrieval finds no sufficiently relevant approved passage, the bot must
  say the knowledge base does not contain enough verified information and
  recommend a qualified clinician. It must not invent a medical fact or dosage.
- Urgent symptoms (Part F / section 25 of the source) take priority over
  ordinary response generation; emergency guidance must operate
  independently of retrieval success.
- Do not recommend starting, stopping, or changing prescription medicines,
  hormones, supplements, or fertility treatment.

## Chunk metadata (rule 14 of the source document)

Every chunk carries: `topic`, `condition`, `audience`, `life_stage`,
`source_title`, `source_url`, `source_date`, `last_reviewed`
(`2026-11-25`), `evidence_type`, `review_status`, `jurisdiction`,
`chunk_id` (format `kb-v1.0-<slug>-NN`, unique). The audit manifest is
`chunks-v1.0.json` in this directory. Where a section has no single Part I
source, `source_title` is "SheCare Women's Health Knowledge Base v1.0" and
`source_url` is empty, meaning KB-original educational summary (see the
governance notice above).
