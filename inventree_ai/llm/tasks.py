"""Model tasks: the frozen system prompt, output schema and effort of each.

A system prompt here never contains anything that changes between calls (no
dates, names or ids), so the prefix stays byte-identical and prompt caching can
reuse it. Everything that varies goes in the user message.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from . import schemas
from .guard import UNTRUSTED_RULE

Effort = Literal['low', 'medium', 'high']


@dataclass(frozen=True)
class Task:
    """One kind of question the plugin asks the model."""

    key: str
    schema: type[BaseModel]
    system: str
    effort: Effort
    # Room for the model's reasoning plus the answer.
    max_tokens: int = 4096


def _system(*paragraphs: str) -> str:
    return '\n\n'.join([*paragraphs, UNTRUSTED_RULE])


PART_COPY = Task(
    key='part_copy',
    schema=schemas.PartCopy,
    effort='low',
    system=_system(
        'You write catalogue text for parts in InvenTree, an inventory management '
        'system used by engineers, buyers and warehouse staff. You are given the '
        'facts stored for one part and you suggest a better description and '
        'search keywords for it.',
        'Rules:\n'
        '- Use only the facts given. Never invent a value, rating, package, '
        'tolerance, manufacturer or standard that is not in the facts.\n'
        '- The description is one line of plain text, at most 250 characters. '
        'Start with what the part is, then its most useful attributes in the '
        'order a buyer would compare them. Keep units exactly as given.\n'
        '- Keywords are lower-case search terms: synonyms, the part family, the '
        'package, typical use. Do not repeat words that are already in the part '
        'name.\n'
        '- Write in the language named in the request.\n'
        '- If the facts are too thin to improve on the current text, keep the '
        "current description, say so in the reasoning and set confidence to 'low'.",
    ),
)

TASKS: dict[str, Task] = {task.key: task for task in (PART_COPY,)}


def get_task(key: str) -> Task:
    """Look a task up by key. Raises ``KeyError`` for an unknown key."""
    return TASKS[key]
