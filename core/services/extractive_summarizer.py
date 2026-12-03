"""Fast, deterministic, offline extractive summarizer with page citations and MMR diversity.

Uses chapter/page structure, TF-IDF centroid centrality, Maximal Marginal Relevance (MMR)
deduplication, and the flashcard definition extractor to produce instant cited summaries
without requiring an LLM—and builds a grounded per-chapter brief for optional LLM polish.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from core.services.flashcard_extraction import extract_cards

_SENTENCE_SPLIT = re.compile(r'(?<!\b[A-Za-z]\.)(?<!\b[Dd]r\.)(?<!\b[Ee]g\.)(?<!\b[Ii]e\.)(?<=[.!?])\s+(?=[A-Z0-9"\'(])')
_TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9'-]{2,}")
_CHAPTER_RE = re.compile(
    r'^(?:#{1,3}\s+|(?:chapter|unit|module|section|part|lesson)\s+[0-9ivxlcdm]+[\s:.\-–—]*)',
    re.IGNORECASE,
)
_BOILERPLATE_RE = re.compile(
    r'(?:\.{4,}|copyright\s+©|\bisbn\b|all\s+rights\s+reserved|table\s+of\s+contents|^\s*page\s+\d+\s*$)',
    re.IGNORECASE,
)
_SALIENT_RE = re.compile(
    r'\b(?:defined\s+as|refers?\s+to|consists?\s+of|therefore|consequently|primary|essential|'
    r'fundamental|principle|method|framework|conclusion|significant|demonstrates?|results?\s+in)\b',
    re.IGNORECASE,
)
_STOPWORDS = frozenset({
    'about', 'above', 'after', 'again', 'against', 'all', 'also', 'although', 'among', 'and',
    'any', 'are', 'because', 'been', 'before', 'being', 'between', 'both', 'but', 'can', 'could',
    'did', 'does', 'doing', 'done', 'down', 'during', 'each', 'even', 'few', 'for', 'from',
    'further', 'had', 'has', 'have', 'having', 'her', 'here', 'hers', 'him', 'his', 'how',
    'however', 'into', 'its', 'just', 'like', 'make', 'many', 'may', 'might', 'more', 'most',
    'much', 'must', 'not', 'now', 'off', 'often', 'once', 'one', 'only', 'other', 'our', 'out',
    'over', 'own', 'same', 'she', 'should', 'since', 'some', 'such', 'than', 'that', 'the',
    'their', 'them', 'then', 'there', 'these', 'they', 'this', 'those', 'through', 'thus',
    'under', 'until', 'very', 'was', 'way', 'were', 'what', 'when', 'where', 'which', 'while',
    'who', 'why', 'will', 'with', 'within', 'without', 'would', 'you', 'your',
})

LENGTH_CONFIG = {
    'short': {'per_section': 2, 'max_sections': 6, 'max_terms': 6, 'qa_limit': 5},
    'standard': {'per_section': 3, 'max_sections': 8, 'max_terms': 10, 'qa_limit': 8},
    'deep': {'per_section': 5, 'max_sections': 12, 'max_terms': 15, 'qa_limit': 12},
}

_SUMMARY_CACHE: "OrderedDict[tuple, Any]" = OrderedDict()
_SUMMARY_CACHE_LOCK = threading.Lock()
_MAX_SUMMARY_CACHE = 48


def get_cached_summary(key: tuple) -> Optional[Any]:
    with _SUMMARY_CACHE_LOCK:
        if key in _SUMMARY_CACHE:
            _SUMMARY_CACHE.move_to_end(key)
            return _SUMMARY_CACHE[key]
    return None


def put_cached_summary(key: tuple, value: Any) -> None:
    with _SUMMARY_CACHE_LOCK:
        _SUMMARY_CACHE[key] = value
        _SUMMARY_CACHE.move_to_end(key)
        if len(_SUMMARY_CACHE) > _MAX_SUMMARY_CACHE:
            _SUMMARY_CACHE.popitem(last=False)


@dataclass
class CitedSentence:
    text: str
    page: int
    score: float


@dataclass
class SectionSummary:
    index: int
    title: str
    start_page: int
    end_page: int
    sentences: List[CitedSentence] = field(default_factory=list)
    key_phrases: List[str] = field(default_factory=list)


@dataclass
class ExtractiveSummary:
    title: str
    book_id: Optional[str]
    mode: str
    length: str
    total_pages: int
    pages_covered: Tuple[int, int]
    sections: List[SectionSummary]
    key_terms: List[Dict[str, Any]]
    markdown: str
    grounded_context: str
    elapsed_ms: int
    ocr_pages: int = 0


def _tokenize(text: str) -> List[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text) if t.lower() not in _STOPWORDS]


def _detect_heading(page_text: str) -> Optional[str]:
    for raw_line in page_text.splitlines()[:4]:
        line = raw_line.strip().lstrip('#').strip()
        if not line or len(line) < 4 or len(line) > 80:
            continue
        if _BOILERPLATE_RE.search(line):
            continue
        if _CHAPTER_RE.match(raw_line.strip()):
            return line
        if not line.endswith(('.', '?', '!', ',', ';')) and 2 <= len(line.split()) <= 9:
            alpha = [c for c in line if c.isalpha()]
            if alpha and (line.istitle() or sum(1 for c in alpha if c.isupper()) / len(alpha) > 0.65):
                return line
    return None


def group_pages_into_sections(
    pages: List[Dict[str, Any]],
    *,
    page_start: Optional[int] = None,
    page_end: Optional[int] = None,
    max_sections: int = 8,
) -> List[Dict[str, Any]]:
    """Groups structured page dicts into chapter/topic sections with exact page spans."""
    filtered = [
        p for p in pages
        if p.get('text', '').strip()
        and (page_start is None or int(p.get('page', p.get('page_number', 1))) >= page_start)
        and (page_end is None or int(p.get('page', p.get('page_number', 1))) <= page_end)
    ]
    if not filtered:
        return []

    raw_groups: List[Dict[str, Any]] = []
    for p in filtered:
        p_num = int(p.get('page', p.get('page_number', 1)))
        txt = p.get('text', '').strip()
        heading = _detect_heading(txt)
        if heading and (not raw_groups or len(raw_groups[-1]['pages']) >= 1):
            raw_groups.append({'title': heading, 'pages': [(p_num, txt)]})
        elif not raw_groups:
            raw_groups.append({'title': 'Overview & Opening', 'pages': [(p_num, txt)]})
        else:
            raw_groups[-1]['pages'].append((p_num, txt))

    # If no headings split a long book (only 1-2 giant groups), divide evenly by page span
    if len(raw_groups) <= 2 and len(filtered) >= 6:
        bucket_count = min(max_sections, max(3, math.ceil(len(filtered) / max(2, len(filtered) // max_sections))))
        bucket_size = max(1, math.ceil(len(filtered) / bucket_count))
        raw_groups = []
        for idx in range(0, len(filtered), bucket_size):
            chunk = filtered[idx : idx + bucket_size]
            sp = int(chunk[0].get('page', chunk[0].get('page_number', idx + 1)))
            ep = int(chunk[-1].get('page', chunk[-1].get('page_number', idx + len(chunk))))
            label = f'Section {len(raw_groups) + 1} (pp. {sp}–{ep})' if sp != ep else f'Section {len(raw_groups) + 1} (p. {sp})'
            raw_groups.append({
                'title': label,
                'pages': [(int(c.get('page', c.get('page_number', 1))), c.get('text', '').strip()) for c in chunk],
            })
    elif len(raw_groups) > max_sections:
        # Merge adjacent smaller groups down to max_sections
        step = math.ceil(len(raw_groups) / max_sections)
        merged = []
        for i in range(0, len(raw_groups), step):
            batch = raw_groups[i : i + step]
            combined_pages = [pt for g in batch for pt in g['pages']]
            merged.append({'title': batch[0]['title'], 'pages': combined_pages})
        raw_groups = merged

    return raw_groups


def _extract_sentences_for_group(group_pages: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    out: List[Tuple[int, str]] = []
    for p_num, txt in group_pages:
        flat = re.sub(r'\s+', ' ', txt).strip()
        for sent in _SENTENCE_SPLIT.split(flat):
            s = sent.strip()
            if len(s) < 35 or len(s) > 420:
                continue
            if _BOILERPLATE_RE.search(s):
                continue
            if len(s.split()) < 6:
                continue
            out.append((p_num, s))
    return out


def _cosine(v1: Dict[str, float], v2: Dict[str, float]) -> float:
    if not v1 or not v2:
        return 0.0
    if len(v1) > len(v2):
        v1, v2 = v2, v1
    dot = sum(val * v2.get(tok, 0.0) for tok, val in v1.items())
    if dot <= 0.0:
        return 0.0
    n1 = math.sqrt(sum(val * val for val in v1.values()))
    n2 = math.sqrt(sum(val * val for val in v2.values()))
    return dot / (n1 * n2) if n1 and n2 else 0.0


def _rank_section_sentences(
    sentences: List[Tuple[int, str]],
    idf: Dict[str, float],
    k: int,
) -> Tuple[List[CitedSentence], List[str]]:
    """Ranks sentences by TF-IDF centroid centrality + salience and selects diverse top-k via MMR."""
    if not sentences:
        return [], []

    # Build TF-IDF vectors and section centroid
    vectors: List[Dict[str, float]] = []
    section_tf: Counter[str] = Counter()
    for _, s in sentences:
        toks = _tokenize(s)
        tf = Counter(toks)
        vec = {tok: (1.0 + math.log(cnt)) * idf.get(tok, 1.0) for tok, cnt in tf.items()}
        vectors.append(vec)
        section_tf.update(toks)

    centroid: Dict[str, float] = {
        tok: (1.0 + math.log(cnt)) * idf.get(tok, 1.0)
        for tok, cnt in section_tf.most_common(40)
    }
    key_phrases = [tok for tok, _ in sorted(centroid.items(), key=lambda kv: kv[1], reverse=True)[:5]]

    total = len(sentences)
    base_scores: List[float] = []
    for idx, ((_, s), vec) in enumerate(zip(sentences, vectors, strict=True)):
        sim = _cosine(vec, centroid)
        pos_bonus = 0.14 if idx == 0 else (0.08 if idx == total - 1 else 0.0)
        salience_bonus = 0.10 if _SALIENT_RE.search(s) else 0.0
        base_scores.append(sim + pos_bonus + salience_bonus)

    # MMR selection (lambda = 0.72) to avoid redundant sentences
    selected_indices: List[int] = []
    remaining = set(range(total))
    limit = min(k, total)
    while remaining and len(selected_indices) < limit:
        best_idx = -1
        best_val = -1e9
        for idx in remaining:
            rel = base_scores[idx]
            redundancy = max((_cosine(vectors[idx], vectors[j]) for j in selected_indices), default=0.0)
            mmr = 0.72 * rel - 0.28 * redundancy
            if mmr > best_val:
                best_val = mmr
                best_idx = idx
        if best_idx < 0:
            break
        selected_indices.append(best_idx)
        remaining.remove(best_idx)

    # Restore reading order
    selected_indices.sort()
    chosen = [
        CitedSentence(text=sentences[i][1], page=sentences[i][0], score=round(base_scores[i], 3))
        for i in selected_indices
    ]
    return chosen, key_phrases


def format_citation(page: int, book_id: Optional[str]) -> str:
    if book_id:
        return f"[[p. {page}]](/read/{book_id}?page={page})"
    return f"`[p. {page}]`"


def _render_extractive_markdown(
    title: str,
    book_id: Optional[str],
    mode: str,
    sections: List[SectionSummary],
    key_terms: List[Dict[str, Any]],
    qa_limit: int,
) -> str:
    lines: List[str] = [f"## Quick Summary: {title}", ""]

    if mode == 'concepts':
        lines.append("### Key Concepts & Definitions")
        if key_terms:
            for item in key_terms:
                cite = format_citation(item['page'], book_id)
                lines.append(f"- **{item['term']}** — {item['definition']} {cite}")
        else:
            lines.append("- No explicit glossary definitions detected; key topic highlights follow.")
        lines.append("")
        lines.append("### Core Ideas by Section")
        for sec in sections:
            span = f"p. {sec.start_page}" if sec.start_page == sec.end_page else f"pp. {sec.start_page}–{sec.end_page}"
            lines.append(f"#### {sec.index}. {sec.title} ({span})")
            for s in sec.sentences[:2]:
                lines.append(f"- {s.text} {format_citation(s.page, book_id)}")
            lines.append("")
        return "\n".join(lines).strip()

    if mode == 'qa':
        lines.append("### Active Recall Q&A Prep")
        q_num = 1
        for item in key_terms[:qa_limit]:
            cite = format_citation(item['page'], book_id)
            lines.append(f"**Q{q_num}: What is *{item['term']}*?**")
            lines.append(f"**Answer:** {item['definition']} {cite}")
            lines.append("")
            q_num += 1
        for sec in sections:
            if q_num > qa_limit:
                break
            if not sec.sentences:
                continue
            top = max(sec.sentences, key=lambda x: x.score)
            cite = format_citation(top.page, book_id)
            lines.append(f"**Q{q_num}: What is a key takeaway from *{sec.title}*?**")
            lines.append(f"**Answer:** {top.text} {cite}")
            lines.append("")
            q_num += 1
        return "\n".join(lines).strip()

    if mode == 'brief':
        lines.append("### Executive Highlights")
        top_all = sorted(
            [s for sec in sections for s in sec.sentences],
            key=lambda x: x.score,
            reverse=True,
        )[: max(4, min(8, len(sections) + 2))]
        top_all.sort(key=lambda x: x.page)
        for s in top_all:
            lines.append(f"- {s.text} {format_citation(s.page, book_id)}")
        if key_terms:
            lines.append("")
            lines.append("### Essential Terms")
            for item in key_terms[:5]:
                lines.append(f"- **{item['term']}**: {item['definition']} {format_citation(item['page'], book_id)}")
        return "\n".join(lines).strip()

    # Default: detailed chapter-by-chapter study guide
    for sec in sections:
        span = f"p. {sec.start_page}" if sec.start_page == sec.end_page else f"pp. {sec.start_page}–{sec.end_page}"
        lines.append(f"### {sec.index}. {sec.title} ({span})")
        for s in sec.sentences:
            lines.append(f"- {s.text} {format_citation(s.page, book_id)}")
        lines.append("")

    if key_terms:
        lines.append("### Key Terms & Definitions")
        for item in key_terms:
            lines.append(f"- **{item['term']}** — {item['definition']} {format_citation(item['page'], book_id)}")

    return "\n".join(lines).strip()


def _build_grounded_context(sections: List[SectionSummary], key_terms: List[Dict[str, Any]], max_chars: int = 7500) -> str:
    """Builds a compact, citation-tagged brief across EVERY section for grounded LLM synthesis."""
    parts: List[str] = []
    used = 0
    for sec in sections:
        header = f"=== SECTION {sec.index}: {sec.title} (pp. {sec.start_page}-{sec.end_page}) ==="
        body_lines = [f"[p. {s.page}] {s.text}" for s in sec.sentences]
        block = header + "\n" + "\n".join(body_lines)
        if used + len(block) > max_chars and parts:
            break
        parts.append(block)
        used += len(block) + 2
    if key_terms and used < max_chars - 300:
        term_lines = [f"- {t['term']} [p. {t['page']}]: {t['definition']}" for t in key_terms[:10]]
        parts.append("=== KEY TERMS ===\n" + "\n".join(term_lines))
    return "\n\n".join(parts)


def build_extractive_summary(
    pages: List[Dict[str, Any]],
    *,
    title: str,
    book_id: Optional[str] = None,
    mode: str = 'detailed',
    length: str = 'standard',
    page_start: Optional[int] = None,
    page_end: Optional[int] = None,
) -> ExtractiveSummary:
    """Computes a fast, deterministic, page-cited summary directly from structured document pages."""
    t0 = time.perf_counter()
    cfg = LENGTH_CONFIG.get(length, LENGTH_CONFIG['standard'])
    groups = group_pages_into_sections(
        pages,
        page_start=page_start,
        page_end=page_end,
        max_sections=cfg['max_sections'],
    )

    ocr_pages = sum(1 for p in pages if p.get('source') == 'ocr')
    total_pages = len(pages)
    if not groups:
        elapsed = int((time.perf_counter() - t0) * 1000)
        return ExtractiveSummary(
            title=title,
            book_id=book_id,
            mode=mode,
            length=length,
            total_pages=total_pages,
            pages_covered=(0, 0),
            sections=[],
            key_terms=[],
            markdown='',
            grounded_context='',
            elapsed_ms=elapsed,
            ocr_pages=ocr_pages,
        )

    # Extract sentences per group and compute global IDF
    group_sentences = [_extract_sentences_for_group(g['pages']) for g in groups]
    doc_freq: Counter[str] = Counter()
    total_sents = 0
    for sents in group_sentences:
        for _, s in sents:
            total_sents += 1
            for tok in set(_tokenize(s)):
                doc_freq[tok] += 1

    idf = {tok: math.log((total_sents + 1.0) / (df + 1.0)) + 1.0 for tok, df in doc_freq.items()}

    sections: List[SectionSummary] = []
    for idx, (grp, sents) in enumerate(zip(groups, group_sentences, strict=True), start=1):
        ranked, phrases = _rank_section_sentences(sents, idf, cfg['per_section'])
        if not ranked and grp['pages']:
            # Fallback for very short OCR notes / bullet slides without standard punctuation
            first_p, first_txt = grp['pages'][0]
            snippet = re.sub(r'\s+', ' ', first_txt).strip()[:320]
            if snippet:
                ranked = [CitedSentence(text=snippet, page=first_p, score=1.0)]
        sp = grp['pages'][0][0]
        ep = grp['pages'][-1][0]
        sections.append(SectionSummary(
            index=idx,
            title=grp['title'],
            start_page=sp,
            end_page=ep,
            sentences=ranked,
            key_phrases=phrases,
        ))

    # Extract deterministic key terms & definitions using the flashcard extractor
    scoped_pages = [
        p for p in pages
        if (page_start is None or int(p.get('page', p.get('page_number', 1))) >= page_start)
        and (page_end is None or int(p.get('page', p.get('page_number', 1))) <= page_end)
    ]
    raw_cards = extract_cards(scoped_pages, cfg['max_terms'], threading.Event())
    key_terms = [
        {
            'term': re.sub(r'^(?:Define:\s*|What\s+(?:is|are)\s+)', '', c.get('q', ''), flags=re.IGNORECASE).rstrip('?').strip(),
            'definition': c.get('a', '').strip(),
            'page': int((c.get('source') or {}).get('number', 1)),
        }
        for c in raw_cards
        if c.get('q') and c.get('a')
    ]

    markdown = _render_extractive_markdown(title, book_id, mode, sections, key_terms, cfg['qa_limit'])
    grounded_context = _build_grounded_context(sections, key_terms)
    all_sp = min(s.start_page for s in sections)
    all_ep = max(s.end_page for s in sections)
    elapsed = int((time.perf_counter() - t0) * 1000)

    return ExtractiveSummary(
        title=title,
        book_id=book_id,
        mode=mode,
        length=length,
        total_pages=total_pages,
        pages_covered=(all_sp, all_ep),
        sections=sections,
        key_terms=key_terms,
        markdown=markdown,
        grounded_context=grounded_context,
        elapsed_ms=elapsed,
        ocr_pages=ocr_pages,
    )
