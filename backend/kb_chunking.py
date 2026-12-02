"""Shared chunking for the SheCare Women's Health Knowledge Base v1.0.

Single source of truth for how the KB markdown becomes retrieval chunks.
Imported by ``index_kb.py`` (do not duplicate this logic) and by the
manifest generator. Run directly to regenerate the audit manifest:

    python3 kb_chunking.py [--md PATH] [--out PATH]

Chunking rules (from KB Part H and the task spec):
- One or more chunks per numbered section (## N. Title), a few paragraphs
  each, grouped by section/subsection.
- Never split a paragraph block; a warning stays with the medical
  statement it qualifies (myth/fact pairs and bullet lists are single
  blocks in the source and are never broken apart).
- Every chunk carries the full rule-14 metadata (see SECTION_META).
- chunk_id format: kb-v1.0-<slug>-NN, unique per chunk.

Only stdlib is used.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SOURCE_VERSION = "1.0"
LAST_REVIEWED = "2026-11-25"
REVIEW_STATUS = "approved"  # Prototype use only; see knowledge-base/GOVERNANCE.md
KB_TITLE = "SheCare Women's Health Knowledge Base v1.0"

# Part I sources.
MONASH_LANDING = "https://www.monash.edu/medicine/mchri/pcos/guideline"
GUIDELINE_2023 = "https://pmc.ncbi.nlm.nih.gov/articles/10505534/"
WHO_PCOS = "https://www.who.int/news-room/fact-sheets/detail/polycystic-ovary-syndrome"
RCOG_PCOS = ("https://www.rcog.org.uk/guidance/browse-all-guidance/other-guidelines-and-reports/"
             "international-evidence-based-guideline-on-polycystic-ovary-syndrome")
ACOG_PCOS = "https://www.acog.org/womens-health/faqs/polycystic-ovary-syndrome-pcos"
NICE_NG73 = "https://www.nice.org.uk/guidance/ng73/chapter/recommendations"
ACOG_ENDO_2026 = ("https://www.acog.org/clinical/clinical-guidance/clinical-practice-guideline/"
                  "articles/2026/03/diagnosis-of-endometriosis")

GUIDELINE_2023_TITLE = "2023 International Evidence-based Guideline for PCOS"

# Per-section metadata. `doc` is the Part H document name for the section.
# source_date is only filled where the KB itself states a date; "" means
# "not stated in KB v1.0" (never invent a publication date).
SECTION_META = {
    0: dict(slug="retrieval-answer-rules", doc="chatbot_personalization_and_disclaimers",
            topic="Retrieval and answer rules", condition="general women's health",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="implementation guidance", jurisdiction="International"),
    1: dict(slug="pcos-terminology", doc="pcos_overview",
            topic="PCOS and PCOD terminology (including PMOS alias)", condition="PCOS",
            audience="general", life_stage="all",
            source_title="Monash University — International PCOS Guideline (2026 PMOS naming update)",
            source_url=MONASH_LANDING, source_date="2026",
            evidence_type="international guideline", jurisdiction="International"),
    2: dict(slug="pcos-mechanisms", doc="pcos_overview",
            topic="What happens in PCOS", condition="PCOS",
            audience="general", life_stage="all",
            source_title=GUIDELINE_2023_TITLE, source_url=GUIDELINE_2023, source_date="2023",
            evidence_type="international guideline", jurisdiction="International"),
    3: dict(slug="pcos-symptoms", doc="pcos_symptoms",
            topic="PCOS symptoms and features", condition="PCOS",
            audience="general", life_stage="all",
            source_title="WHO — Polycystic ovary syndrome (fact sheet)",
            source_url=WHO_PCOS, source_date="",
            evidence_type="public-health fact sheet", jurisdiction="International"),
    4: dict(slug="pcos-diagnosis-adults", doc="pcos_diagnosis_adults",
            topic="How PCOS is assessed and diagnosed in adults", condition="PCOS",
            audience="adults", life_stage="adult",
            source_title=GUIDELINE_2023_TITLE, source_url=GUIDELINE_2023, source_date="2023",
            evidence_type="international guideline", jurisdiction="International"),
    5: dict(slug="pcos-cycles-adolescent", doc="pcos_adolescent_assessment",
            topic="Menstrual-cycle patterns, life stage and adolescent assessment",
            condition="PCOS", audience="adolescents and adults",
            life_stage="adolescent; adult",
            source_title=GUIDELINE_2023_TITLE, source_url=GUIDELINE_2023, source_date="2023",
            evidence_type="international guideline", jurisdiction="International"),
    6: dict(slug="pcos-tests", doc="pcos_tests_and_results",
            topic="Tests a clinician may consider for PCOS", condition="PCOS",
            audience="general", life_stage="all",
            source_title=GUIDELINE_2023_TITLE, source_url=GUIDELINE_2023, source_date="2023",
            evidence_type="international guideline", jurisdiction="International"),
    7: dict(slug="pcos-insulin-metabolic", doc="pcos_insulin_metabolic_health",
            topic="PCOS and insulin resistance / metabolic health", condition="PCOS",
            audience="general", life_stage="all",
            source_title=GUIDELINE_2023_TITLE, source_url=GUIDELINE_2023, source_date="2023",
            evidence_type="international guideline", jurisdiction="International"),
    8: dict(slug="pcos-management", doc="pcos_treatment_options_education",
            topic="PCOS management: general principles", condition="PCOS",
            audience="general", life_stage="all",
            source_title=GUIDELINE_2023_TITLE, source_url=GUIDELINE_2023, source_date="2023",
            evidence_type="international guideline", jurisdiction="International"),
    9: dict(slug="pcos-nutrition", doc="pcos_nutrition",
            topic="Nutrition and eating patterns in PCOS", condition="PCOS",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="India"),
    10: dict(slug="pcos-physical-activity", doc="pcos_physical_activity",
            topic="Physical activity in PCOS", condition="PCOS",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    11: dict(slug="pcos-sleep-mental-health", doc="pcos_sleep_mental_health",
            topic="Sleep and wellbeing in PCOS", condition="PCOS",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    12: dict(slug="pcos-fertility-pregnancy", doc="pcos_fertility_pregnancy",
            topic="PCOS, fertility and pregnancy", condition="PCOS",
            audience="people considering pregnancy", life_stage="reproductive-age",
            source_title=GUIDELINE_2023_TITLE, source_url=GUIDELINE_2023, source_date="2023",
            evidence_type="international guideline", jurisdiction="International"),
    13: dict(slug="pcos-myths-faq", doc="pcos_myths_faq",
            topic="PCOS myths and misconceptions", condition="PCOS",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    14: dict(slug="menstrual-cycle-basics", doc="menstrual_cycle_basics",
            topic="Understanding the menstrual cycle", condition="menstrual health",
            audience="general", life_stage="reproductive-age",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    15: dict(slug="period-pain", doc="period_pain",
            topic="Period pain", condition="menstrual health",
            audience="general", life_stage="reproductive-age",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    16: dict(slug="heavy-bleeding", doc="heavy_bleeding",
            topic="Heavy menstrual bleeding", condition="menstrual health",
            audience="general", life_stage="reproductive-age",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    17: dict(slug="missed-periods", doc="irregular_periods",
            topic="Missed or absent periods", condition="menstrual health",
            audience="general", life_stage="reproductive-age",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    18: dict(slug="endometriosis-overview", doc="endometriosis_overview",
            topic="What is endometriosis?", condition="endometriosis",
            audience="general", life_stage="reproductive-age",
            source_title="NICE — Endometriosis: diagnosis and management (NG73)",
            source_url=NICE_NG73, source_date="",
            evidence_type="clinical guideline", jurisdiction="UK"),
    19: dict(slug="endometriosis-symptoms", doc="endometriosis_symptoms",
            topic="Endometriosis symptoms", condition="endometriosis",
            audience="general", life_stage="reproductive-age",
            source_title="ACOG — Diagnosis of Endometriosis, Clinical Practice Guideline 11",
            source_url=ACOG_ENDO_2026, source_date="2026-03",
            evidence_type="clinical guideline", jurisdiction="US"),
    20: dict(slug="endometriosis-diagnosis-care", doc="endometriosis_diagnosis_and_care",
            topic="Endometriosis evaluation and care", condition="endometriosis",
            audience="general", life_stage="reproductive-age",
            source_title="NICE — Endometriosis: diagnosis and management (NG73)",
            source_url=NICE_NG73, source_date="",
            evidence_type="clinical guideline", jurisdiction="UK"),
    21: dict(slug="differential-conditions", doc="differential_conditions",
            topic="Conditions that can overlap with PCOS symptoms",
            condition="PCOS and related conditions",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    22: dict(slug="pcos-vs-endometriosis", doc="pcos_vs_endometriosis",
            topic="PCOS versus endometriosis", condition="PCOS and endometriosis",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    23: dict(slug="medicines-safety", doc="medicines_and_supplements_safety",
            topic="Medication conversations (educational only)", condition="PCOS",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    24: dict(slug="supplements-safety", doc="medicines_and_supplements_safety",
            topic="Supplements (educational only)", condition="PCOS",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    25: dict(slug="urgent-symptoms-escalation", doc="urgent_symptoms_and_escalation",
            topic="Emergency warning signs and escalation", condition="general women's health",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="educational summary", jurisdiction="International"),
    26: dict(slug="personalization-disclaimers", doc="chatbot_personalization_and_disclaimers",
            topic="How to combine the knowledge base with a user's records",
            condition="general women's health",
            audience="general", life_stage="all",
            source_title=KB_TITLE, source_url="", source_date="",
            evidence_type="implementation guidance", jurisdiction="International"),
}

GOVERNANCE_META = dict(
    slug="governance", doc="chatbot_personalization_and_disclaimers",
    topic="Clinical governance notice", condition="general women's health",
    audience="general", life_stage="all",
    source_title=KB_TITLE, source_url="", source_date="",
    evidence_type="governance notice", jurisdiction="International")

MAX_CHARS = 1400  # soft target per chunk; a single block is never split
HEADING_RE = re.compile(r"^## (\d+)\. (.+?)\s*$", re.MULTILINE)


def _split_list_block(block: str) -> list[str]:
    """Split an oversized list block into per-item units.

    Each numbered rule (``1. ...``) or bullet (``- ...``) is self-contained,
    so splitting *between* items never separates a warning from the
    statement it qualifies. Only used for blocks over MAX_CHARS.
    """
    lines = block.split("\n")
    items: list[str] = []
    current: list[str] = []
    for line in lines:
        if re.match(r"^(\d+\. |- )", line) and current:
            items.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        items.append("\n".join(current).strip())
    return [i for i in items if i] if len(items) > 1 else [block]


def _split_blocks(body: str) -> list[str]:
    """Split a section body into paragraph blocks (blank-line separated).

    A block is the atomic unit: myth/fact pairs, bullet lists and warnings
    stay together because the source keeps them in one block. The single
    exception is an oversized list block (e.g. the 15 retrieval rules),
    which is split between self-contained list items only.
    """
    blocks = [b.strip() for b in re.split(r"\n\s*\n", body.strip())]
    out: list[str] = []
    for block in blocks:
        if not block:
            continue
        if len(block) > MAX_CHARS:
            out.extend(_split_list_block(block))
        else:
            out.append(block)
    return out


def _group_blocks(blocks: list[str]) -> list[str]:
    """Group blocks into chunks of at most MAX_CHARS without splitting a block."""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for block in blocks:
        join_len = len(block) + (2 if current else 0)
        if current and current_len + join_len > MAX_CHARS:
            chunks.append("\n\n".join(current))
            current, current_len = [block], len(block)
        else:
            current.append(block)
            current_len += join_len
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _parse_sections(md_text: str):
    """Yield (number, title, body) for each ## N. Title section, plus the
    document header (everything before section 0) as number -1.

    Parts H-J (content structure, sources, acceptance tests) are appendices,
    not retrievable medical content, so parsing stops at '# PART H'. Part I
    sources are already captured in SECTION_META.
    """
    part_h = re.search(r"^# PART H\b", md_text, re.MULTILINE)
    if part_h:
        md_text = md_text[: part_h.start()]
    matches = list(HEADING_RE.finditer(md_text))
    header = md_text[: matches[0].start()].strip() if matches else md_text.strip()
    if header:
        yield -1, "Document header and clinical governance notice", header
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(md_text)
        yield int(m.group(1)), m.group(2).strip(), md_text[start:end].strip()


def build_chunks(md_path: str | Path) -> list[dict]:
    """Parse the versioned KB markdown into chunks with rule-14 metadata."""
    md_text = Path(md_path).read_text(encoding="utf-8")
    chunks: list[dict] = []
    counters: dict[str, int] = {}
    for number, title, body in _parse_sections(md_text):
        if number == -1:
            meta = GOVERNANCE_META
            section_label = "Header"
        else:
            if number not in SECTION_META:
                raise ValueError(f"No metadata mapping for section {number}: {title!r}")
            meta = SECTION_META[number]
            section_label = f"Section {number}: {title}"
        slug = meta["slug"]
        for text in _group_blocks(_split_blocks(body)):
            counters[slug] = counters.get(slug, 0) + 1
            chunk_id = f"kb-v1.0-{slug}-{counters[slug]:02d}"
            chunk_text = f"[SheCare KB v1.0 | {section_label}]\n\n{text}"
            metadata = {
                "topic": meta["topic"],
                "condition": meta["condition"],
                "audience": meta["audience"],
                "life_stage": meta["life_stage"],
                "source_title": meta["source_title"],
                "source_url": meta["source_url"],
                "source_date": meta["source_date"],
                "last_reviewed": LAST_REVIEWED,
                "evidence_type": meta["evidence_type"],
                "review_status": REVIEW_STATUS,
                "jurisdiction": meta["jurisdiction"],
                "chunk_id": chunk_id,
            }
            chunks.append({
                "chunk_id": chunk_id,
                "section": section_label,
                "section_number": number,
                "doc": meta["doc"],
                "topic": meta["topic"],
                "chunk_text": chunk_text,
                "metadata": metadata,
            })
    ids = [c["chunk_id"] for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate chunk_id generated")
    return chunks


def write_manifest(chunks: list[dict], out_path: str | Path) -> None:
    manifest = {
        "source_version": SOURCE_VERSION,
        "source_file": "shecare_womens_health_knowledge_base_v1.0.md",
        "last_reviewed": LAST_REVIEWED,
        "chunk_count": len(chunks),
        "chunks": [
            {
                "chunk_id": c["chunk_id"],
                "section": c["section"],
                "doc": c["doc"],
                "topic": c["topic"],
                "chars": len(c["chunk_text"]),
                "metadata": c["metadata"],
            }
            for c in chunks
        ],
    }
    Path(out_path).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")


def main(argv: list[str]) -> int:
    md_path = Path(argv[1]) if len(argv) > 1 else Path(
        __file__).resolve().parent.parent / "knowledge-base" / \
        "shecare_womens_health_knowledge_base_v1.0.md"
    out_path = Path(argv[2]) if len(argv) > 2 else Path(
        __file__).resolve().parent.parent / "knowledge-base" / "chunks-v1.0.json"
    chunks = build_chunks(md_path)
    write_manifest(chunks, out_path)
    print(f"chunks: {len(chunks)}")
    print(f"manifest: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
