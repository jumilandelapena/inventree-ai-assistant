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


class DatasheetValue(Out):
    """One parameter value read from a data sheet."""

    template_id: int = Field(description='The id of the template, copied from the templates list.')
    value: str = Field(
        description=(
            'The value, written the way the examples for this template are '
            'written. No explanation, only the value.'
        )
    )
    page: int = Field(
        description='The number of the PDF page that states the value. The first page is 1.'
    )
    quote: str = Field(
        description=(
            'The words on that page that state the value, copied exactly, at most twenty words.'
        )
    )


class DatasheetValues(Out):
    """Parameter values read from a PDF data sheet (feature 7)."""

    about_part: Literal['yes', 'unsure', 'no'] = Field(
        description=(
            "'yes' when the document describes this part or its series. 'no' when "
            "it clearly describes another kind of part. 'unsure' when it cannot be "
            'told, for example a scan that is hard to read.'
        )
    )
    document_title: str = Field(
        description='The title of the document as printed, or a few words on what it is.'
    )
    parameters: list[DatasheetValue] = Field(
        description=(
            'One entry per template whose value the document states. Empty when '
            "about_part is 'no' or nothing was found."
        )
    )
    reasoning: str = Field(description='One or two sentences on what was found and what was not.')
    confidence: Confidence = Field(
        description=(
            "'high' when the values come from a clear specification table, 'medium' "
            "when some were read from running text or a drawing, 'low' when the "
            'document is hard to read or little was found.'
        )
    )


class LabelReading(Out):
    """What a photo of a part or of its label shows (feature 8)."""

    readable: bool = Field(
        description='False when the photo shows no part or label that can be made out.'
    )
    shows: str = Field(
        description='What the photo shows, in a few words, such as "a reel label for resistors".'
    )
    part_numbers: list[str] = Field(
        description=(
            'Every part number printed on the label (manufacturer part number, '
            'order code, internal number), copied exactly. No lot numbers, date '
            'codes or quantities. Empty when there is none.'
        )
    )
    manufacturer: str = Field(description='The manufacturer or brand printed, or empty.')
    name: str = Field(description='A short catalogue name for this part, at most 100 characters.')
    description: str = Field(
        description=(
            'One line that says what the part is and its main values, at most 250 '
            'characters. Only what the photo shows.'
        )
    )
    keywords: list[str] = Field(description='Three to eight lower-case search terms.')
    search_text: str = Field(
        description=(
            'The kind of part and its main values, as a person would type them into '
            'a search box, such as "100nF capacitor 0603". No lot numbers, dates or '
            'quantities. Empty when the photo is not readable.'
        )
    )
    quantity: str = Field(description='The quantity printed on the label, or empty.')
    notes: str = Field(
        description='Anything else worth knowing, such as a lot number, or what could not be read.'
    )
    confidence: Confidence = Field(
        description=(
            "'high' when the text is sharp and complete, 'medium' when parts of it "
            "were hard to read, 'low' when most of it is a guess."
        )
    )


class ColumnMapping(Out):
    """One column of a spreadsheet and the field it holds."""

    column: str = Field(description='The column title, copied exactly from the header line.')
    field: str = Field(description='The name of the field, copied from the fields list.')
    lookup: str = Field(
        description=(
            'Only for a field that points to a record and lists lookup_fields: the '
            'one that says how the values in this column identify the record, such '
            'as "IPN" or "name". Empty for every other field.'
        )
    )


class BomMapping(Out):
    """Which columns of a parts list hold which BOM fields (feature 9)."""

    header_row: int = Field(
        description=(
            'The index of the line that holds the column titles. The first line of the file is 0.'
        )
    )
    columns: list[ColumnMapping] = Field(
        description=(
            'One entry per column that holds a field. A field is used at most once. '
            'Leave out columns that match no field.'
        )
    )
    reasoning: str = Field(
        description='One or two sentences on how the columns were told apart, naming unused ones.'
    )
    confidence: Confidence = Field(
        description=(
            "'high' when the titles are clear, 'medium' when a column was "
            "recognised from its values, 'low' when the file is hard to read."
        )
    )


SpecOp = Literal[
    'is',
    'is_not',
    'contains',
    'starts_with',
    'under',
    'gt',
    'gte',
    'lt',
    'lte',
    'before',
    'after',
    'in_last_days',
    'in_next_days',
    'is_empty',
    'is_not_empty',
]
SpecEntity = Literal['part', 'stock', 'purchase_order', 'sales_order', 'build_order', '']


class SpecCondition(Out):
    """One condition of a question: a field, a comparison and a value."""

    field: str = Field(description='The key of a field of the chosen kind of record.')
    op: SpecOp = Field(description='A comparison that the kind of this field allows.')
    value: str = Field(
        description=(
            'The value to compare with, as text: a number such as "100", "yes" or '
            '"no", a date as YYYY-MM-DD, a number of days, one of the listed '
            'choices, or the text to look for. Empty for is_empty and is_not_empty.'
        )
    )


class SpecSort(Out):
    """One field to order the lines by."""

    field: str = Field(description='The key of a field of the chosen kind of record.')
    direction: Literal['asc', 'desc'] = Field(
        description="'asc' for lowest or A first, 'desc' for highest or Z first."
    )


class QuestionSpec(Out):
    """A question about the inventory as a list form (feature 10)."""

    answerable: bool = Field(
        description=(
            'False when the question cannot be answered with the kinds of record '
            'and fields given, or asks about a kind of record this person may not '
            'see. Then leave entity empty and say in the interpretation what can '
            'be asked instead.'
        )
    )
    entity: SpecEntity = Field(description='The kind of record the question is about.')
    conditions: list[SpecCondition] = Field(
        description='Every condition the question states. All of them must hold.'
    )
    sort: list[SpecSort] = Field(
        description='How to order the lines, most important first. Empty for the usual order.'
    )
    limit: int = Field(
        description=(
            'How many lines to show. Use the number the person names ("top 5"), otherwise 50.'
        )
    )
    columns: list[str] = Field(
        description='Field keys to show as columns, at most six. Empty for the usual columns.'
    )
    interpretation: str = Field(
        description='One sentence, to the person, on how the question was understood.'
    )
    reasoning: str = Field(
        description='One or two sentences on the choices made: the kind of record, the fields.'
    )
    confidence: Confidence = Field(
        description=(
            "'high' when the question maps cleanly onto the fields, 'medium' when a "
            "word had to be interpreted, 'low' when the form is a guess."
        )
    )


class ReportSpec(Out):
    """A question about the inventory as a report form: one number per group (feature 11)."""

    answerable: bool = Field(
        description=(
            'False when the question cannot be answered with the kinds of record '
            'and fields given, or asks about a kind of record this person may not '
            'see. Then leave entity empty and say in the interpretation what can '
            'be asked instead.'
        )
    )
    entity: SpecEntity = Field(description='The kind of record the report counts.')
    conditions: list[SpecCondition] = Field(
        description='Conditions a record must meet to be counted. All of them must hold.'
    )
    group_by: str = Field(
        description=(
            'The key of a field marked "can group" to split the number by. Empty '
            'for one number over all records.'
        )
    )
    bucket: Literal['', 'day', 'week', 'month', 'quarter', 'year'] = Field(
        description='Only when group_by is a date: the size of the time steps. Otherwise empty.'
    )
    measure: Literal['count', 'sum', 'avg', 'min', 'max'] = Field(
        description="'count' counts records. The others work on measure_field."
    )
    measure_field: str = Field(
        description='The key of a field marked "can add up". Empty when measure is count.'
    )
    chart: Literal['bar', 'line', 'share', 'table'] = Field(
        description=(
            "'line' for a number over time, 'share' for the parts of a whole with few "
            "groups, 'bar' to compare groups, 'table' when a chart adds nothing."
        )
    )
    order: Literal['value_desc', 'value_asc', 'label_asc'] = Field(
        description='How to order the groups: largest first, smallest first, or by name.'
    )
    limit: int = Field(description='How many groups to show at most. Usually 20.')
    title: str = Field(description='A short title for the report, at most 80 characters.')
    interpretation: str = Field(
        description='One sentence, to the person, on how the question was understood.'
    )
    reasoning: str = Field(
        description='One or two sentences on the choices made: what is counted and by what.'
    )
    confidence: Confidence = Field(
        description=(
            "'high' when the question maps cleanly onto the fields, 'medium' when a "
            "word had to be interpreted, 'low' when the form is a guess."
        )
    )


class AdviceNote(Out):
    """What one finding means, or what to do about it."""

    key: str = Field(description='The key of the finding, copied exactly from the findings list.')
    note: str = Field(
        description=(
            'One sentence, at most 240 characters: what this finding means for the '
            'person, or what to do about it. Do not repeat the statement that comes '
            'with the finding. Any number in it must be a number of that finding, '
            'written as it is given.'
        )
    )


class AdviceNotes(Out):
    """The findings of an advice feature put into words (features 12 to 15)."""

    summary: str = Field(
        description=(
            'Two or three sentences for someone who reads nothing else: the overall '
            'picture and what to deal with first. At most 400 characters. Every '
            'number in it must be in the facts, written as it is given.'
        )
    )
    notes: list[AdviceNote] = Field(
        description='One entry per finding, in the order of the findings list.'
    )


class LocationPick(Out):
    """The stock location that fits a part best (feature 16)."""

    location_id: int = Field(
        description=(
            'The id of the best location, copied from the candidates list. Use 0 '
            'when no candidate is clearly better than the others.'
        )
    )
    reasoning: str = Field(
        description='One or two sentences on why this place fits, naming the facts used.'
    )
    confidence: Confidence = Field(
        description=(
            "'high' when one place clearly fits, 'medium' when two are close, "
            "'low' when the facts say little."
        )
    )
