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


class CategoryPick(Out):
    """The category that fits a part best (feature 2)."""

    category_id: int = Field(
        description=(
            'The id of the best category, copied from the candidates list. Use 0 '
            'when no candidate fits the part.'
        )
    )
    reasoning: str = Field(
        description='One or two sentences on why this category fits, naming the facts used.'
    )
    confidence: Confidence = Field(
        description=(
            "'high' when one category clearly fits, 'medium' when two are close, "
            "'low' when the facts say little."
        )
    )


class ParameterValue(Out):
    """One parameter value read from the facts of a part."""

    template_id: int = Field(description='The id of the template, copied from the templates list.')
    value: str = Field(
        description=(
            'The value, written the way the examples for this template are '
            'written. No explanation, only the value.'
        )
    )
    evidence: str = Field(
        description='Where the value comes from, in a few words, quoting the fact.'
    )


class ParameterValues(Out):
    """Values for parameters a part does not have yet (feature 3)."""

    parameters: list[ParameterValue] = Field(
        description='One entry per template that has clear evidence. Empty when there is none.'
    )
    reasoning: str = Field(description='One or two sentences on what was found and what was not.')
    confidence: Confidence = Field(
        description=(
            "'high' when every value is stated in the facts, 'medium' when some "
            "were derived, 'low' when little was found."
        )
    )


class DuplicateMatch(Out):
    """The verdict on one candidate."""

    part_id: int = Field(description='The id of the candidate, copied from the candidates list.')
    verdict: Literal['duplicate', 'variant', 'different'] = Field(
        description=(
            "'duplicate': the same physical item entered twice. 'variant': the same "
            "family, but a different value, size, material or package. 'different': "
            'not the same kind of item.'
        )
    )
    reasoning: str = Field(description='One sentence naming what matches and what differs.')


class DuplicateCheck(Out):
    """Which similar parts are the same item entered twice (feature 4)."""

    matches: list[DuplicateMatch] = Field(description='One entry for every candidate.')
    summary: str = Field(description='One sentence that sums up the result for the user.')


class Alternative(Out):
    """How well one candidate could replace the part."""

    part_id: int = Field(description='The id of the candidate, copied from the candidates list.')
    fit: Literal['drop-in', 'close', 'partial', 'none'] = Field(
        description=(
            "'drop-in': every stated attribute that matters matches. 'close': one "
            "attribute differs in a way that is often acceptable. 'partial': "
            "usable only after an engineering check. 'none': not a replacement."
        )
    )
    reasoning: str = Field(
        description='One sentence naming the attributes that match and those that differ.'
    )


class AlternativeList(Out):
    """Parts that could replace a part (feature 5)."""

    alternatives: list[Alternative] = Field(
        description='One entry for every candidate, best replacement first.'
    )
    summary: str = Field(description='One sentence that sums up the result for the user.')


class SearchHit(Out):
    """One part that answers a search."""

    part_id: int = Field(description='The id of the candidate, copied from the candidates list.')
    reason: str = Field(description='A few words on why this part matches the search.')


class SearchRanking(Out):
    """The parts that answer a search in plain words (feature 6)."""

    interpretation: str = Field(
        description='One short sentence saying what the search was understood to ask for.'
    )
    results: list[SearchHit] = Field(
        description=(
            'The candidates that really match, best first, at most ten. Leave out '
            'candidates that do not match. Empty when none does.'
        )
    )
