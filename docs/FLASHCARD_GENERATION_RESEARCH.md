# Libre-Library Flashcard Generation Research

## Recommendation

Use **section-aware extractive flashcards** for deck generation. Generate term–definition cards from explicit definitions and single-blank cards from self-contained sentences. Keep the exact answer and its source location. This removes TARS inference from deck generation and lets later sections contribute even when they sit outside today's prompt window. Students can still use the separate TARS chat to ask for explanations across passages. Deck latency and study quality still need to be measured on Libre-Library materials.

## Why the current deck misses material

The planner reads from the start of the file, stops gathering PDF text after reaching the character budget or scanning 100 pages, and trims the result to 12,000 characters. Individual prompts can use a smaller slice. Both generation passes for larger decks draw from that same excerpt, and the top-up uses a suffix of it. The product caps each deck at 30 cards. [Planner extraction and generation](../core/services/planner_service.py).

In one local extraction-only smoke check with a synthetic 121-page digital PDF, the current extractor took about 30 ms and omitted the final-page marker. The existing structured extractor with OCR disabled took about 35 ms and returned all 121 pages, including that marker. This measures extraction on one synthetic document. End-to-end generation time, real textbook performance, and OCR performance remain unmeasured. [Structured extractor](../core/utils/text_extractor.py).

## Approaches

| Approach | Fit for Libre-Library |
| --- | --- |
| Explicit definition patterns | Start with glossary entries and strong cues such as “defined as” or “refers to.” Use `What is [term]?` with the source definition. This favors clear terminology cards. Implicit definitions and term–definition pairs spanning sentences are harder to capture. [Spala et al., DeftEval](https://aclanthology.org/2020.semeval-1.41.pdf). |
| Extractive cloze | Choose an informative sentence that can stand alone. Blank one meaningful word or phrase and keep that exact span as the answer. Score sentence usefulness and gap answerability separately. Textbook research demonstrates this pipeline on two chapters, and gap-selection research shows that choosing the blank requires more than identifying an important sentence. [Agarwal and Mannem](https://aclanthology.org/W11-1407.pdf), [Becker, Basu, and Vanderwende](https://aclanthology.org/N12-1092.pdf). |
| Keyphrase ranking | Start with section heading matches, definition cues, and within-section term frequency. If this misses terminology, compare YAKE, which uses local features in one document, or TextRank, which uses graph-based ranking. Use rank to find candidate answers in context. [YAKE project](https://github.com/INESCTEC/yake), [Mihalcea and Tarau, TextRank](https://aclanthology.org/W04-3252.pdf). |
| Conventional NLP | If simple rules split sentences poorly or select incomplete phrases, compare spaCy's rule-based sentence segmenter and a trained parser for noun phrases and dependencies. Bundle a compatible pipeline locally if the parser improves results on the library's materials. [spaCy linguistic features](https://spacy.io/usage/linguistic-features), [spaCy pipelines](https://spacy.io/usage/spacy-101). |

## Proposed Libre-Library workflow

1. Reuse structured extraction for pages, slides, and sections. For PDFs with reliable bookmarks, group pages using the outline. For EPUBs, use navigation headings in spine order. Where headings or bookmarks are unavailable, select across ordered page or slide ranges. Reuse the existing bounded OCR path for scanned pages and report any sections with insufficient readable text. [Structured extractor](../core/utils/text_extractor.py), [PyMuPDF outline API](https://pymupdf.readthedocs.io/en/latest/document.html#Document.get_toc), [EPUB 3.3 reading order](https://www.w3.org/TR/epub-33/#sec-spine-elem).
2. Rank each section's candidates locally. Prefer explicit definitions and standalone sentences with specific context. Skip fragments, repeated headers, garbled OCR, prompts that reveal the answer, and gaps whose surrounding text supports multiple plausible answers. Deduplicate repeated concepts. Keep the existing question and answer fields and attach the page, slide, or EPUB section and source passage. [Planner deck storage](../core/database/repositories/planner_repository.py), [Agarwal and Mannem, error analysis](https://aclanthology.org/W11-1407.pdf#page=7).
3. Give eligible sections one turn before adding more cards to any section. When there are more eligible sections than card slots, distribute the slots across the document. If too few good cards survive, return a smaller deck and show which sections it covers. A 30-card deck can cover at most 30 distinct sections with one card per section. Chapter-specific decks would give students a way to study additional concepts from long books.

Compare the new and current paths at the same card budget using a short slide deck, a long digital textbook, an EPUB, and a scanned PDF. Record elapsed time, readable sections and sections represented in the deck, card count, and source accuracy. Have a reviewer also check whether each card tests a useful concept and can be answered from its prompt. Text extraction measures what the generator can read. Card review measures what students can study.
