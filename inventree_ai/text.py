"""Small text helpers with no Django imports (tested with plain pytest)."""

from __future__ import annotations

import re
from typing import Any

_SPACE = re.compile(r'\s+')


def one_line(text: str, limit: int) -> str:
    """Collapse whitespace and cut at a word boundary to fit ``limit``."""
    text = _SPACE.sub(' ', text or '').strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if ' ' in cut[limit // 2 :]:
        cut = cut[: cut.rindex(' ')]
    return cut.rstrip(' ,;:-(')


def join_keywords(keywords: list[str], limit: int) -> str:
    """Join keywords with commas, dropping duplicates and whatever does not fit."""
    kept: list[str] = []
    for keyword in keywords:
        keyword = _SPACE.sub(' ', str(keyword or '')).strip(' ,;').lower()
        if not keyword or keyword in kept:
            continue
        if len(', '.join([*kept, keyword])) > limit:
            break
        kept.append(keyword)
    return ', '.join(kept)


def money(value: Any, currency: str = '') -> str:
    """A price as it is shown: two decimals at least, up to six when it has them.

    A resistor at 0.0042 must not show as 0.00.
    """
    whole, _dot, fraction = f'{float(value):.6f}'.partition('.')
    fraction = fraction.rstrip('0').ljust(2, '0')
    return f'{whole}.{fraction} {currency}'.strip()
