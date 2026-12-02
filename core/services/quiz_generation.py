"""Deterministic offline Practice Quiz generation from extracted document facts."""

from __future__ import annotations

import hashlib
import re
from collections import Counter, deque
from threading import Event
from typing import Any

from core.services.flashcard_extraction import extract_facts
from core.services.quiz_distractors import (
    acronym_of,
    contains_term,
    content_tokens,
    format_definition_choice,
    is_noisy_text,
    is_non_concept_term,
    is_self_contained,
    normalize_term,
    select_definition_distractors,
    select_term_distractors,
)

MIN_QUIZ_QUESTIONS = 1
MAX_QUIZ_QUESTIONS = 30
DEFAULT_QUIZ_QUESTIONS = 10

_INT_RE = re.compile(r"^\d+$")
_CATEGORY_CLAUSE_RE = re.compile(
    r"^(?:an?|the)\s+([A-Za-z][A-Za-z\s-]{2,32}?)\s+(?:that|which)\s+(.+)$",
    re.IGNORECASE,
)
_HEAD_NOUN_RE = re.compile(
    r"^(?:an?|the)\s+(?:[a-z-]+\s+){0,2}([a-z]{3,20})\b",
    re.IGNORECASE,
)
_CLEAR_FACT_VERBS = {
    "authenticates", "authenticate", "authorizes", "authorize",
    "calculates", "calculate", "carries", "computes", "compute",
    "controls", "control", "converts", "convert", "decrypts", "decrypt",
    "detects", "detect", "determines", "determine", "encrypts", "encrypt",
    "generates", "generate", "identifies", "identify", "manages", "manage",
    "measures", "measure", "organizes", "organize", "prevents", "prevent",
    "processes", "process", "produces", "produce", "protects", "protect",
    "regulates", "regulate", "removes", "remove", "separates", "separate",
    "stores", "store", "transfers", "transfer", "transmits", "transmit",
    "transports", "transport", "validates", "validate", "verifies", "verify",
}
_GENERIC_CATEGORIES = {
    "thing", "way", "part", "type", "kind", "form", "one", "set", "group",
    "amount", "number", "value", "time", "state", "case", "result", "use",
}


def validate_quiz_count(value: Any) -> int:
    """Strictly validate quiz question count as a whole number in 1..30."""
    err_msg = f"Number of questions must be a whole number from {MIN_QUIZ_QUESTIONS} to {MAX_QUIZ_QUESTIONS}."
    if isinstance(value, (bool, float)) or value is None:
        raise ValueError(err_msg)
    if isinstance(value, int):
        count = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped or not _INT_RE.fullmatch(stripped):
            raise ValueError(err_msg)
        count = int(stripped)
    else:
        raise ValueError(err_msg)
    if not MIN_QUIZ_QUESTIONS <= count <= MAX_QUIZ_QUESTIONS:
        raise ValueError(err_msg)
    return count


def _infer_category(fact: dict[str, Any]) -> str:
    if fact["kind"] == "definition":
        match = _CATEGORY_CLAUSE_RE.match(fact["definition"])
        if match:
            cat = " ".join(match.group(1).split()).lower()
            if cat not in _GENERIC_CATEGORIES and len(cat.split()) <= 3:
                return cat
        head_match = _HEAD_NOUN_RE.match(fact["definition"])
        if head_match:
            head = head_match.group(1).lower()
            if head not in _GENERIC_CATEGORIES and content_tokens(head):
                return head
    return ""


def _build_concept_pool(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filter raw facts into clean, deduplicated, quiz-ready concepts."""
    by_concept: dict[str, dict[str, Any]] = {}
    alias_to_primary: dict[str, str] = {}

    for order, fact in enumerate(facts):
        display_term = (fact.get("canonical_term") or fact["term"]).strip()
        if not display_term or len(display_term) > 65 or is_non_concept_term(display_term):
            continue
        if is_noisy_text(fact["excerpt"]):
            continue

        kind = fact["kind"]
        if kind == "definition":
            body = fact["definition"].strip()
            if not 12 <= len(body) <= 220 or not is_self_contained(body):
                continue
        else:
            if fact.get("verb", "") not in _CLEAR_FACT_VERBS:
                continue
            body = fact["relation"].strip()
            if not 16 <= len(body) <= 200 or not is_self_contained(body):
                continue

        aliases = tuple(fact.get("aliases") or ())
        if contains_term(body, display_term) or any(contains_term(body, a) for a in aliases):
            continue

        norm_term = normalize_term(display_term)
        if not norm_term:
            continue

        alias_keys = {norm_term}
        for alias in aliases:
            ak = normalize_term(alias)
            if ak:
                alias_keys.add(ak)
        acr = acronym_of(display_term)
        if acr:
            alias_keys.add(acr.casefold())

        primary_key = next((alias_to_primary[k] for k in alias_keys if k in alias_to_primary), norm_term)
        quality = (
            (10 if kind == "definition" else 4)
            + (3 if fact.get("is_glossary") else 0)
            + (2 if fact.get("section_heading") else 0)
            + (0 if fact["source"].get("ocr") else 2)
        )

        entry = {
            "order": order,
            "primary_key": primary_key,
            "norm_term": norm_term,
            "display_term": display_term,
            "aliases": aliases,
            "alias_keys": alias_keys,
            "kind": kind,
            "verb": fact.get("verb", ""),
            "body": body,
            "body_tokens": content_tokens(body),
            "category": _infer_category(fact),
            "section_index": fact["section_index"],
            "section_heading": (fact.get("section_heading") or "").strip(),
            "is_glossary": bool(fact.get("is_glossary")),
            "source": fact["source"],
            "quality": quality,
        }

        existing = by_concept.get(primary_key)
        if existing is None:
            by_concept[primary_key] = entry
        else:
            merged_keys = existing["alias_keys"] | alias_keys
            merged_aliases = tuple(dict.fromkeys(existing["aliases"] + aliases))
            if entry["quality"] > existing["quality"]:
                entry["alias_keys"] = merged_keys
                entry["aliases"] = merged_aliases
                by_concept[primary_key] = entry
            else:
                existing["alias_keys"] = merged_keys
                existing["aliases"] = merged_aliases

        for key in by_concept[primary_key]["alias_keys"]:
            alias_to_primary[key] = primary_key

    return list(by_concept.values())


def _build_question_prompt(target: dict[str, Any]) -> str:
    body = target["body"].strip().rstrip(".!? ")
    if target["kind"] == "definition":
        cat_match = _CATEGORY_CLAUSE_RE.match(body)
        if cat_match:
            return f"Which {' '.join(cat_match.group(1).split())} {cat_match.group(2).strip()}?"
        if re.match(r"^(?:the|an?)\s+", body, re.IGNORECASE):
            return f"Which term is defined as {body}?"
        return f"Which term refers to {body}?"
    return f"Which {target['category'] or 'term'} {body}?"


def _deterministic_choices(prompt: str, correct_label: str, distractor_labels: list[str]) -> tuple[list[dict[str, str]], str]:
    items = [(correct_label, True), *((lbl, False) for lbl in distractor_labels)]
    items.sort(key=lambda item: hashlib.sha256(f"{prompt}|{item[0]}".encode("utf-8")).hexdigest())
    choices: list[dict[str, str]] = []
    correct_choice_id = ""
    for idx, (label, is_correct) in enumerate(items, start=1):
        cid = f"c{idx}"
        choices.append({"id": cid, "label": label})
        if is_correct:
            correct_choice_id = cid
    return choices, correct_choice_id


def build_quiz_questions(
    sections: list[dict[str, Any]],
    requested_count: int,
    cancelled: Event,
) -> list[dict[str, Any]]:
    """Build up to requested_count source-backed 3-choice questions spread across sections."""
    target_count = validate_quiz_count(requested_count)
    if cancelled.is_set() or not sections:
        return []

    facts = extract_facts(sections, cancelled)
    if cancelled.is_set() or not facts:
        return []

    pool = _build_concept_pool(facts)
    if len(pool) < 3:
        return []

    section_buckets: dict[int, list[dict[str, Any]]] = {}
    for concept in pool:
        section_buckets.setdefault(concept["section_index"], []).append(concept)

    ordered_sections: list[tuple[int, deque[dict[str, Any]]]] = [
        (sec_idx, deque(sorted(section_buckets[sec_idx], key=lambda item: (-item["quality"], item["order"]))))
        for sec_idx in sorted(section_buckets)
    ]

    if len(ordered_sections) > target_count and target_count > 1:
        spread = [round(slot * (len(ordered_sections) - 1) / (target_count - 1)) for slot in range(target_count)]
        chosen_indices = set(spread)
        ordered_sections = [ordered_sections[i] for i in spread] + [
            bucket for i, bucket in enumerate(ordered_sections) if i not in chosen_indices
        ]

    selected: list[tuple[int, int, dict[str, Any]]] = []
    used_concepts: set[str] = set()
    distractor_usage: Counter[str] = Counter()
    active = deque(ordered_sections)
    total_sections = len(sections)

    while active and len(selected) < target_count and not cancelled.is_set():
        sec_idx, bucket = active.popleft()
        built_for_section = False
        while bucket:
            concept = bucket.popleft()
            if concept["primary_key"] in used_concepts or not concept["alias_keys"].isdisjoint(used_concepts):
                continue

            distractors = select_term_distractors(concept, pool, distractor_usage, total_sections)
            if len(distractors) == 2:
                prompt = _build_question_prompt(concept)
                if any(contains_term(prompt, d["display_term"]) for d in distractors):
                    continue
                choices, correct_id = _deterministic_choices(
                    prompt, concept["display_term"], [d["display_term"] for d in distractors]
                )
            else:
                distractors = select_definition_distractors(concept, pool, distractor_usage, total_sections)
                if len(distractors) != 2:
                    continue
                prompt = f"Which statement best defines {concept['display_term']}?"
                choices, correct_id = _deterministic_choices(
                    prompt,
                    format_definition_choice(concept["body"]),
                    [format_definition_choice(d["body"]) for d in distractors],
                )

            used_concepts.add(concept["primary_key"])
            used_concepts.update(concept["alias_keys"])
            for d in distractors:
                distractor_usage[d["primary_key"]] += 1

            selected.append((
                sec_idx,
                concept["order"],
                {"prompt": prompt, "choices": choices, "correct_choice_id": correct_id, "source": concept["source"]},
            ))
            built_for_section = True
            break

        if bucket and built_for_section:
            active.append((sec_idx, bucket))

    if cancelled.is_set():
        return []

    selected.sort(key=lambda item: (item[0], item[1]))
    return [
        {
            "id": f"q{idx}",
            "prompt": item["prompt"],
            "choices": item["choices"],
            "correct_choice_id": item["correct_choice_id"],
            "source": item["source"],
        }
        for idx, (_, _, item) in enumerate(selected, start=1)
    ]
