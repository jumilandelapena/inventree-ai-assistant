"""A sentence from the model may only state numbers that are in the facts.

The advice features work their numbers out in Python and hand them to the
model to explain. A model can still slip in a figure of its own: a percentage
it worked out, a rounded total, a number it made up. This module finds such
figures, so that the sentence can be thrown away and the plain statement of
the numbers shown instead.

The check is strict on purpose. "About 3 weeks" fails when the facts say 21
days. Words are not checked ("twice", "a third"), only digits.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# A number that stands on its own: 12, 3.5, 1,250. Digits inside a name or a
# code (R_10K_0805, BO0024, 10K) are not numbers the sentence states.
_NUMBER = re.compile(r'(?<![A-Za-z_\d.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![A-Za-z_\d])')


def numbers_in(text: str) -> list[tuple[float, int, str]]:
    """Every number written in a text: its value, its decimals, and as written."""
    found = []
    for match in _NUMBER.finditer(text or ''):
        whole, fraction = match.group(1), match.group(2) or ''
        value = float(whole.replace(',', '') + fraction)
        found.append((value, max(len(fraction) - 1, 0), match.group(0)))
    return found


def known_numbers(facts: Any) -> set[float]:
    """Every number the facts hold, also those inside their texts (names, dates)."""
    known: set[float] = set()

    def walk(value: Any) -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, (int, float)):
            known.add(abs(float(value)))
        elif isinstance(value, str):
            known.update(number for number, _decimals, _text in numbers_in(value))
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, Iterable):
            for item in value:
                walk(item)

    walk(facts)
    return known


def unbacked(text: str, known: set[float]) -> list[str]:
    """The numbers in a text that the facts do not hold, as they were written.

    A number counts as backed when a fact rounds to it at the precision the
    text uses: 3.33 in the facts backs "3.3" in the text, but not "3.4".
    """
    missing = []
    for value, decimals, written in numbers_in(text):
        slack = 0.5 * 10**-decimals + 1e-9
        if not any(abs(fact - value) <= slack for fact in known):
            missing.append(written)
    return missing


def backed(text: str, *facts: Any) -> bool:
    """True when every number in the text is found in one of the facts."""
    return not unbacked(text, known_numbers(list(facts)))
