"""Output models: one Pydantic class per model task.

These classes are the single source of truth for what the model may answer.
The Anthropic backend turns them into the JSON schema it sends, the mock
backend validates its answers against them, and features read the validated
objects. Length limits are written in the field descriptions and enforced in
feature code, because structured output does not support ``maxLength``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Confidence = Literal['low', 'medium', 'high']


class Out(BaseModel):
    """Base class of every output model. Unknown fields are an error."""

    model_config = ConfigDict(extra='forbid')


class PartCopy(Out):
    """Catalogue text for one part (feature 1)."""

    description: str = Field(
        description=(
            'One line that says what the part is, for a catalogue listing. Plain '
            'text, at most 250 characters, no line breaks, no trailing full stop.'
        )
    )
    keywords: list[str] = Field(
        description=(
            'Five to ten short lower-case search terms a person might type to find '
            'this part. No duplicates and no words that only repeat the part name.'
        )
    )
    reasoning: str = Field(
        description='One or two sentences on which facts the suggestion is based on.'
    )
    confidence: Confidence = Field(
        description=(
            "'high' when the facts clearly identify the part, 'medium' when some "
            "detail was inferred, 'low' when the facts say little."
        )
    )
