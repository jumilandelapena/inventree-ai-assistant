"""What the advice features share (features 12 to 16).

Their numbers are worked out in Python before the model is asked. The model
gets the findings and writes one note for each, plus a summary. Before any of
its words are shown they are checked: a sentence that states a number which is
not in the facts is thrown away, and the plain statement of the numbers stands
on its own.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from ..forecast import HIGH, LEVELS
from ..llm import numbers

# How many findings are shown and sent to the model.
MAX_LISTED = 40
MAX_NOTE = 240
MAX_SUMMARY = 400


def tally(levels: Iterable[str]) -> dict[str, int]:
    """How many findings there are at each level."""
    counts = dict.fromkeys(LEVELS, 0)
    for level in levels:
        counts[level] += 1
    return counts


def totals(found: Sequence[Any], listed: Sequence[Any], **more: Any) -> dict[str, Any]:
    """The counts the model may quote: what was found and what it is shown."""
    return {
        'found': len(found),
        'listed': len(listed),
        **tally(item.level for item in listed),
        **more,
    }


def urgent(found: Sequence[Any]) -> int:
    """How many findings are at the highest level."""
    return sum(1 for item in found if item.level == HIGH)


def _one_line(text: Any, limit: int) -> str:
    return ' '.join(str(text or '').split())[:limit]


def explain(
    ctx: Any, task: str, facts: dict[str, Any], *, summary_limit: int = MAX_SUMMARY
) -> tuple[str, dict[str, str], int]:
    """Ask the model for the words: (summary, note by finding key, sentences dropped).

    With no findings there is nothing to explain and no call is made.
    """
    findings = {str(item['key']): item for item in facts.get('findings') or []}
    if not findings:
        return '', {}, 0
    answer = ctx.ask(task, facts).data
    shared = [facts.get('settings') or {}, facts.get('today') or '']
    notes: dict[str, str] = {}
    dropped = 0
    for entry in answer.notes:
        fact = findings.get(entry.key)
        text = _one_line(entry.note, MAX_NOTE)
        if fact is None or not text or entry.key in notes:
            continue
        if numbers.backed(text, fact, shared):
            notes[entry.key] = text
        else:
            dropped += 1
    summary = _one_line(answer.summary, summary_limit)
    if summary and not numbers.backed(summary, facts):
        summary = ''
        dropped += 1
    return summary, notes, dropped


def finding(
    *,
    key: str,
    level: str,
    title: str,
    reason: str,
    note: str = '',
    link: tuple[str, int] | None = None,
    figures: Sequence[tuple[str, str]] = (),
    tag: str = '',
    items: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """One finding as the user interface shows it."""
    return {
        'key': key,
        'level': level,
        'title': title,
        'link': {'model': link[0], 'pk': link[1]} if link else None,
        # The numbers, stated by the software.
        'reason': reason,
        # What they mean, in the model's words. Empty when it was dropped.
        'note': note,
        'figures': [[label, value] for label, value in figures if value != ''],
        'tag': tag,
        'items': list(items),
    }


def result(
    *,
    headline: str,
    summary: str,
    findings: Sequence[dict[str, Any]],
    found: int,
    checked: int,
    basis: Sequence[str] = (),
    left_out: Sequence[str] = (),
    dropped: int = 0,
    **more: Any,
) -> dict[str, Any]:
    """The result of an advice feature."""
    return {
        'headline': headline,
        'summary': summary,
        'findings': list(findings),
        'found': found,
        'listed': len(findings),
        'checked': checked,
        # How the numbers were worked out, for the person who wants to check.
        'basis': list(basis),
        # What this person may not view and was therefore not counted.
        'left_out': list(left_out),
        # Sentences of the model that were thrown away by the number check.
        'dropped': dropped,
        **more,
    }
