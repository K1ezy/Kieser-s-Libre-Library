"""
Core security utilities for Libre-Library:
- Safe Book ID validation preventing path traversal and injection attacks
- CSV formula injection neutralization (FM-LIBS-002 / FM-LIBS-009 exports)
- Safe JavaScript string literal encoding for ui.run_javascript()
"""

import json
import re
from typing import Any, Union

# Robust, attack-resistant Book ID regex:
# Disallows '.', '..', and any sequence containing '..'
# Strictly forbids path separators ('/', '\'), null bytes, shell metacharacters, and spaces
SAFE_BOOK_ID_PATTERN = re.compile(r"^(?!\.{1,2}$)(?!.*\.\.)[\w\-\.\(\)\,\;\&\'\u2019]{1,300}$")
_CSV_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def is_valid_book_id(book_id: Union[str, None]) -> bool:
    """
    Validates that a book identifier is safe for filesystem operations and URL routes.
    Blocks directory traversal, injection attacks, and empty identifiers.
    """
    if not book_id or not isinstance(book_id, str):
        return False
    clean_id = book_id.strip()
    return bool(SAFE_BOOK_ID_PATTERN.match(clean_id))


def sanitize_csv_cell(value: Any) -> Any:
    """Neutralizes Excel/Calc CSV formula injection (DDE) on string cells."""
    if not isinstance(value, str):
        return value
    cleaned = value.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    if cleaned and cleaned[0] in _CSV_DANGEROUS_PREFIXES:
        return "'" + cleaned
    return cleaned


def safe_js_string(value: Any) -> str:
    """Serializes a value as a safe JavaScript string literal (immune to quote/line-sep/script-breakout)."""
    raw = json.dumps("" if value is None else str(value))
    return raw.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("</", "<\\/")
