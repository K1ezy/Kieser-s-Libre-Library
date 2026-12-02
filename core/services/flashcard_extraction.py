"""Select study cards from readable document sections."""

import re
from collections import deque
from threading import Event


_SENTENCE_BREAK = re.compile(r'(?<!\b[A-Za-z]\.)(?<!\b[Dd]r\.)(?<=[.!?])\s+(?=[A-Z0-9])')
_WORD = re.compile(r"[^\W\d_][\w'/-]*", re.UNICODE)
_DEFINITION = re.compile(
    r'^(.{2,75}?)(?:\s+(?:is defined as|are defined as|refers to|refer to|means|'
    r'(?:is|are)(?=\s+(?:an?|the)\s))\s+|\s*[:–—]\s+)(.+)$',
    re.IGNORECASE,
)
_FACT = re.compile(
    r'^(.{2,75}?)\s+(absorbs?|allows?|carries|causes?|combines?|contains?|'
    r'controls?|converts?|detects?|divides?|enables?|generates?|increases?|'
    r'measures?|moves?|prevents?|produces?|protects?|provides?|reduces?|regulates?|'
    r'removes?|requires?|sends?|separates?|stores?|transfers?|transmits?|'
    r'transports?|uses?)\s+\S',
    re.IGNORECASE,
)
_BAD_START = {
    'a', 'allows', 'an', 'and', 'as', 'at', 'by', 'def', 'each', 'ensures', 'every',
    'example', 'exercise', 'exercises', 'for', 'he', 'helps', 'her', 'here', 'his',
    'how', 'i', 'if', 'in', 'introduction', 'it', 'its', 'my', 'note', 'our',
    'provides', 'reduces', 'she', 'so', 'summary', 'that', 'their', 'there', 'these',
    'they', 'this', 'those', 'through', 'tip', 'uses', 'warning', 'we', 'what', 'when',
    'which', 'while', 'with', 'you', 'your',
}
_NON_TERM = {
    'also', 'are', 'can', 'could', 'had', 'has', 'have', 'is', 'may', 'might', 'must',
    'shall', 'should', 'this', 'these', 'was', 'were', 'will', 'would',
}
_BAD_END = {'a', 'an', 'the', 'for', 'in', 'of', 'to', 'with'}
_TERM = re.compile(r'[\w\s()/&-]+')
_GLOSSARY_HEADING = re.compile(
    r'\b(?:glossary|key\s+terms|vocabulary|terminology|definitions)\b',
    re.IGNORECASE,
)
_PAREN_ALIAS = re.compile(r'^(.+?)\s*\(([^()]{2,50})\)\s*$')
_INLINE_ALIAS = re.compile(
    r'\b(?:also\s+known\s+as|also\s+called|known\s+as|abbreviated(?:\s+as)?|aka|a\.k\.a\.)\s+([A-Za-z][\w\s/-]{1,40}?)(?=[,.;:)]|\s+(?:is|are|refers|means)\b|$)',
    re.IGNORECASE,
)


def _extract_aliases(term: str, sentence: str) -> tuple[str, tuple[str, ...]]:
    """Split parenthetical or inline aliases from a term while keeping the display term."""
    aliases: list[str] = []
    base = term.strip()
    paren = _PAREN_ALIAS.match(base)
    if paren:
        left, right = paren.group(1).strip(), paren.group(2).strip()
        if left and right and len(_WORD.findall(right)) <= 6:
            aliases.append(right)
            base = left
    for match in _INLINE_ALIAS.finditer(sentence):
        candidate = match.group(1).strip(' "\'.,;:')
        if candidate and candidate.casefold() != base.casefold():
            aliases.append(candidate)
    return base, tuple(dict.fromkeys(aliases))


def _looks_like_heading(line: str) -> bool:
    """Detect short standalone section headings to provide context for quiz grouping."""
    if not line or len(line) > 72:
        return False
    if line.startswith('#'):
        return True
    if line.endswith(('.', '?', '!', ':', ';', ',')) or '. ' in line or '; ' in line:
        return False
    words = _WORD.findall(line)
    if not 1 <= len(words) <= 10:
        return False
    if _DEFINITION.fullmatch(line) or _FACT.match(line):
        return False
    return True


def _section_facts(text: str):
    """Yield structured study facts with section context before mode-specific rendering."""
    heading = ''
    is_glossary = False
    for raw_line in text.splitlines():
        line = ' '.join(raw_line.split()).strip(' •▪◦●*')
        if not line or line.startswith('['):
            continue
        if line.startswith('#'):
            heading = line.lstrip('# ').strip()
            is_glossary = bool(_GLOSSARY_HEADING.search(heading))
            continue
        if _looks_like_heading(line):
            heading = line
            if _GLOSSARY_HEADING.search(heading):
                is_glossary = True
            continue
        for sentence in _SENTENCE_BREAK.split(line):
            if not 24 <= len(sentence) <= 320 or sentence.endswith('?') or '\ufffd' in sentence:
                continue
            definition = _DEFINITION.fullmatch(sentence)
            fact = definition or _FACT.match(sentence)
            if not fact:
                continue
            subject = fact[1].strip('*_ ')
            term = re.sub(r'^(?:the|an?)\s+', '', subject, flags=re.IGNORECASE)
            words = _WORD.findall(term.casefold())
            if (
                not 1 <= len(words) <= (8 if definition else 6)
                or not term[0].isalpha()
                or words[0] in _BAD_START
                or words[-1] in _BAD_END
                or not _NON_TERM.isdisjoint(words)
                or len(set(words)) != len(words)
                or term.casefold() == 'best practice'
                or not _TERM.fullmatch(term)
            ):
                continue
            canonical_term, aliases = _extract_aliases(term, sentence)
            if definition:
                answer = definition[2].strip()
                if len(_WORD.findall(answer)) >= 3 and ':' not in answer:
                    yield {
                        'kind': 'definition',
                        'score': 2,
                        'term': term,
                        'canonical_term': canonical_term,
                        'aliases': aliases,
                        'subject': subject,
                        'definition': answer,
                        'relation': '',
                        'verb': '',
                        'question': f'Define {term}.',
                        'answer': answer,
                        'excerpt': sentence,
                        'section_heading': heading,
                        'is_glossary': is_glossary,
                    }
            else:
                remainder = sentence[fact.end(1):]
                verb = fact.group(2).strip().lower()
                if len(_WORD.findall(remainder)) >= 5 and not re.search(
                    rf'(?<!\w){re.escape(term)}(?!\w)', remainder, re.IGNORECASE
                ):
                    yield {
                        'kind': 'fact',
                        'score': 1,
                        'term': term,
                        'canonical_term': canonical_term,
                        'aliases': aliases,
                        'subject': subject,
                        'definition': '',
                        'relation': remainder.strip(),
                        'verb': verb,
                        'question': f'____{remainder}',
                        'answer': subject,
                        'excerpt': sentence,
                        'section_heading': heading,
                        'is_glossary': is_glossary,
                    }


def _candidates(text: str):
    for fact in _section_facts(text):
        yield fact['score'], fact['term'], fact['question'], fact['answer'], fact['excerpt']


def extract_facts(sections: list[dict], cancelled: Event) -> list[dict]:
    """Extract all source-backed facts across every readable section without card limits."""
    facts: list[dict] = []
    for index, section in enumerate(sections):
        if cancelled.is_set():
            return []
        source_base = {
            'kind': section['type'],
            'number': section['page_number'],
            'ocr': section['source'] == 'ocr',
        }
        for fact in _section_facts(section['text']):
            fact['section_index'] = index
            fact['source'] = {**source_base, 'excerpt': fact['excerpt']}
            facts.append(fact)
    return facts


def extract_cards(sections: list[dict], quantity: int, cancelled: Event) -> list[dict]:
    """Prefer definitions and distribute cards across the available source units."""
    pools = []
    for index, section in enumerate(sections):
        if cancelled.is_set():
            return []
        candidates = {}
        for score, term, question, answer, excerpt in _candidates(section['text']):
            key = term.casefold()
            existing = candidates.get(key)
            if existing is None or score > existing[0]:
                candidates[key] = (score, question, answer, excerpt)
        if candidates:
            ranked = sorted(candidates.items(), key=lambda item: -item[1][0])
            pools.append((index, deque(ranked)))

    if len(pools) > quantity and quantity > 1:
        # Include both ends of the document when fewer cards than source units fit.
        spread = [round(slot * (len(pools) - 1) / (quantity - 1)) for slot in range(quantity)]
        chosen = set(spread)
        pools = [pools[i] for i in spread] + [pool for i, pool in enumerate(pools) if i not in chosen]

    selected = []
    seen = set()
    active = deque(pools)
    while active and len(selected) < quantity and not cancelled.is_set():
        index, candidates = active.popleft()
        while candidates:
            key, (_, question, answer, excerpt) = candidates.popleft()
            if key in seen:
                continue
            seen.add(key)
            section = sections[index]
            selected.append((index, {
                'q': question,
                'a': answer,
                'source': {
                    'kind': section['type'],
                    'number': section['page_number'],
                    'excerpt': excerpt,
                    'ocr': section['source'] == 'ocr',
                },
            }))
            break
        if candidates:
            active.append((index, candidates))

    return [card for _, card in sorted(selected, key=lambda item: item[0])]
