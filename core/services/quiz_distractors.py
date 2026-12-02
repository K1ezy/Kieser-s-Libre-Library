"""Concept normalization, noise/conflict filtering, and distractor selection for Practice Quizzes."""

from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Any

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'/-]*")
_CODE_FRAGMENT_RE = re.compile(
    r"(?:\b(?:def|class|import|from|return|printf|console|SELECT|INSERT|UPDATE|DELETE)\b|"
    r"[{}]|=>|==|!=|<=|>=|;\s*$|https?://|www\.|\(\s*\)|\[\s*\])"
)
_UNRESOLVED_REF_RE = re.compile(
    r"^(?:it|this|these|they|that|those|such|above|below|here|there|he|she|we|you|"
    r"the\s+following|as\s+shown|see\s+(?:figure|fig\.?|table|section|chapter))\b",
    re.IGNORECASE,
)
_NON_CONCEPT_TERM_RE = re.compile(
    r"^(?:(?:figure|fig\.?|table|chapter|ch\.?|section|sec\.?|listing|lines?|steps?|part|appendix|"
    r"slide|page|module|lesson|unit|box|chart|diagram|graph|exercise|problem|question|answer|item|"
    r"example|note|tip|warning)\b|"
    r"(?:to|without|with|easy|hard|simple|quick|one|two|three|first|second|third|next|last|"
    r"finally|more|less|other|another|how|why|when|where)\s+)",
    re.IGNORECASE,
)
_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "of", "in", "on", "at", "to", "for",
    "from", "by", "with", "as", "is", "are", "was", "were", "be", "been", "being",
    "that", "which", "who", "whom", "whose", "this", "these", "those", "it", "its",
    "into", "over", "under", "between", "through", "during", "before", "after",
    "about", "against", "within", "without", "per", "each", "every", "any", "all",
    "can", "may", "will", "would", "should", "could", "must", "used", "using",
    "defined", "refers", "refer", "means", "mean", "called", "known",
}


def normalize_term(text: str) -> str:
    cleaned = re.sub(r"^(?:the|an?)\s+", "", text.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"[^\w\s-]", "", cleaned).casefold()
    cleaned = " ".join(cleaned.split())
    if cleaned.endswith("ies") and len(cleaned) > 4:
        return cleaned[:-3] + "y"
    if cleaned.endswith("s") and not cleaned.endswith("ss") and len(cleaned) > 3:
        return cleaned[:-1]
    return cleaned


def content_tokens(text: str) -> set[str]:
    tokens = set()
    for word in _WORD_RE.findall(text.casefold()):
        if len(word) <= 2 or word in _STOPWORDS:
            continue
        if word.endswith("s") and not word.endswith("ss") and len(word) > 4:
            word = word[:-1]
        tokens.add(word)
    return tokens


def acronym_of(phrase: str) -> str:
    words = [w for w in _WORD_RE.findall(phrase) if w.casefold() not in {"of", "the", "and", "for", "in", "to"}]
    if len(words) < 2:
        return ""
    return "".join(w[0].upper() for w in words)


def is_non_concept_term(term: str) -> bool:
    return bool(_NON_CONCEPT_TERM_RE.match(term))


def is_noisy_text(text: str) -> bool:
    if not text or "\ufffd" in text or _CODE_FRAGMENT_RE.search(text):
        return True
    visible = [ch for ch in text if not ch.isspace()]
    if not visible:
        return True
    alnum = sum(ch.isalnum() for ch in visible)
    if alnum / len(visible) < 0.72:
        return True
    words = _WORD_RE.findall(text)
    if len(words) < 3:
        return True
    single_letter = sum(1 for w in words if len(w) == 1 and w.lower() not in ("a", "i"))
    return (single_letter / len(words)) > 0.25


def is_self_contained(text: str) -> bool:
    return not _UNRESOLVED_REF_RE.match(text.strip())


def contains_term(haystack: str, needle: str) -> bool:
    needle = needle.strip()
    if len(needle) < 2:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack, re.IGNORECASE))


def format_definition_choice(text: str) -> str:
    cleaned = " ".join(text.split()).strip().rstrip(".!? ")
    if not cleaned:
        return ""
    return cleaned[0].upper() + cleaned[1:] + "."


def terms_conflict(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Return True if two concepts are aliases, acronyms, near-duplicates, or overlapping."""
    if not a["alias_keys"].isdisjoint(b["alias_keys"]):
        return True
    norm_a, norm_b = a["norm_term"], b["norm_term"]
    if norm_a == norm_b:
        return True

    raw_a, raw_b = a["display_term"].strip(), b["display_term"].strip()
    if (raw_a.isupper() and len(raw_a) >= 2 and raw_a == acronym_of(raw_b)) or (
        raw_b.isupper() and len(raw_b) >= 2 and raw_b == acronym_of(raw_a)
    ):
        return True

    if len(norm_a) >= 4 and len(norm_b) >= 4:
        if contains_term(norm_a, norm_b) or contains_term(norm_b, norm_a):
            return True

    if SequenceMatcher(None, norm_a, norm_b).ratio() >= 0.78:
        return True

    toks_a, toks_b = content_tokens(raw_a), content_tokens(raw_b)
    if toks_a and toks_b and (len(toks_a & toks_b) / len(toks_a | toks_b)) >= 0.5:
        return True
    return False


def meanings_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Return True if two concepts share too much definition/relation meaning or cross-reference."""
    body_a, body_b = a["body"], b["body"]
    if contains_term(body_a, b["display_term"]) or contains_term(body_b, a["display_term"]):
        return True
    if any(contains_term(body_a, alias) for alias in b["aliases"]):
        return True
    if any(contains_term(body_b, alias) for alias in a["aliases"]):
        return True

    toks_a, toks_b = a["body_tokens"], b["body_tokens"]
    if a["category"] and a["category"] == b["category"]:
        cat_toks = content_tokens(a["category"])
        toks_a = toks_a - cat_toks
        toks_b = toks_b - cat_toks
    if not toks_a or not toks_b:
        return True
    overlap = len(toks_a & toks_b)
    union = len(toks_a | toks_b)
    if union and (overlap / union) >= 0.45:
        return True
    if min(len(toks_a), len(toks_b)) >= 2 and (overlap / min(len(toks_a), len(toks_b))) >= 0.65:
        return True
    return False


def lengths_compatible(labels: list[str], *, is_definition: bool = False) -> bool:
    lengths = [len(lbl) for lbl in labels]
    min_len = max(1, min(lengths))
    max_len = max(lengths)
    if is_definition:
        return (max_len / min_len) <= 2.2
    word_counts = [len(_WORD_RE.findall(lbl)) for lbl in labels]
    if max(word_counts) - min(word_counts) > 4:
        return False
    return not (max_len > 25 and (max_len / min_len) > 3.5)


def distractor_affinity(target: dict[str, Any], candidate: dict[str, Any], usage: Counter[str]) -> tuple[int, int, int]:
    """Score how comparable a distractor candidate is to the target (higher is better)."""
    score = 0
    if target["section_heading"] and target["section_heading"].casefold() == candidate["section_heading"].casefold():
        score += 6
    if target["section_index"] == candidate["section_index"]:
        score += 5
    elif abs(target["section_index"] - candidate["section_index"]) <= 2:
        score += 2
    if target["category"] and target["category"] == candidate["category"]:
        score += 5
    if target["kind"] == candidate["kind"]:
        score += 2
    if target["verb"] and target["verb"] == candidate["verb"]:
        score += 4
    if target["is_glossary"] and candidate["is_glossary"]:
        score += 2
    return (score, -usage[candidate["primary_key"]], -abs(len(target["display_term"]) - len(candidate["display_term"])))


def select_term_distractors(
    target: dict[str, Any],
    pool: list[dict[str, Any]],
    usage: Counter[str],
    total_sections: int,
) -> list[dict[str, Any]]:
    """Select two plausible, unambiguous term distractors from the same lesson."""
    candidates: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    for item in pool:
        if item["primary_key"] == target["primary_key"]:
            continue
        if terms_conflict(target, item) or meanings_overlap(target, item):
            continue
        affinity = distractor_affinity(target, item, usage)
        if total_sections > 3 and affinity[0] < 2:
            continue
        candidates.append((affinity, item))

    candidates.sort(key=lambda pair: (-pair[0][0], -pair[0][1], -pair[0][2], pair[1]["order"]))

    chosen: list[dict[str, Any]] = []
    for _, item in candidates:
        if any(terms_conflict(item, prev) or meanings_overlap(item, prev) for prev in chosen):
            continue
        trial_labels = [target["display_term"], *[c["display_term"] for c in chosen], item["display_term"]]
        if not lengths_compatible(trial_labels, is_definition=False):
            continue
        chosen.append(item)
        if len(chosen) == 2:
            return chosen
    return []


def select_definition_distractors(
    target: dict[str, Any],
    pool: list[dict[str, Any]],
    usage: Counter[str],
    total_sections: int,
) -> list[dict[str, Any]]:
    """Fallback: select two concise, non-overlapping definition choices for a term-to-definition item."""
    if target["kind"] != "definition":
        return []
    target_label = format_definition_choice(target["body"])
    if not 15 <= len(target_label) <= 150:
        return []

    candidates: list[tuple[tuple[int, int, int], dict[str, Any], str]] = []
    for item in pool:
        if item["primary_key"] == target["primary_key"] or item["kind"] != "definition":
            continue
        if terms_conflict(target, item) or meanings_overlap(target, item):
            continue
        item_label = format_definition_choice(item["body"])
        if not 15 <= len(item_label) <= 150 or contains_term(item_label, target["display_term"]):
            continue
        affinity = distractor_affinity(target, item, usage)
        if total_sections > 3 and affinity[0] < 2:
            continue
        candidates.append((affinity, item, item_label))

    candidates.sort(key=lambda trio: (-trio[0][0], -trio[0][1], -trio[0][2], trio[1]["order"]))

    chosen: list[tuple[dict[str, Any], str]] = []
    for _, item, label in candidates:
        if any(terms_conflict(item, prev[0]) or meanings_overlap(item, prev[0]) for prev in chosen):
            continue
        trial_labels = [target_label, *[prev[1] for prev in chosen], label]
        if not lengths_compatible(trial_labels, is_definition=True):
            continue
        chosen.append((item, label))
        if len(chosen) == 2:
            return [c[0] for c in chosen]
    return []
