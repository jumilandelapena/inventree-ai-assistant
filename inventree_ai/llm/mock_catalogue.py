"""Mock answers for the catalogue tasks (features 2 to 6).

Same idea as :mod:`inventree_ai.llm.mock`: simple, deterministic rules that
read the very facts the real model would get, and answer in the same shape.
The rules know a few part families from the InvenTree demo data (resistors,
capacitors, screws). They are good enough to show every screen working and to
test the whole path. They are not a substitute for the model.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .. import embeddings
from .mock import _PACKAGE, MOCK_NOTE, _words

_SEPARATORS = re.compile(r'[_\s,;()]+')
_NOT_ALNUM = re.compile(r'[^a-z0-9%.]+')

_RESISTANCE = re.compile(r'^(\d+)([rkm])(\d*)$', re.IGNORECASE)
_CAPACITANCE = re.compile(r'^(\d+(?:\.\d+)?)([pnum])f$', re.IGNORECASE)
_INDUCTANCE = re.compile(r'^(\d+(?:\.\d+)?)([num])h$', re.IGNORECASE)
_PERCENT = re.compile(r'^(\d+(?:\.\d+)?)%$')
_VOLTAGE = re.compile(r'^(\d+(?:\.\d+)?)v$', re.IGNORECASE)
_POWER = re.compile(r'^(\d+/\d+|\d+(?:\.\d+)?)w$', re.IGNORECASE)
_METRIC = re.compile(r'^m(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)$', re.IGNORECASE)
_PITCH = re.compile(r'(\d+(?:\.\d+)?)\s*mm\s+pitch', re.IGNORECASE)

_COLOURS = ('black', 'white', 'red', 'green', 'blue', 'yellow', 'orange', 'pink', 'purple', 'grey')
_MATERIALS = (
    'stainless steel', 'steel', 'alloy', 'brass', 'nylon', 'plastic', 'aluminium',
    'aluminum', 'copper', 'silicon', 'wood', 'rubber',
)  # fmt: skip

# Attributes whose difference rules a replacement out, or makes it a new design.
_CORE = frozenset({
    'resistance', 'capacitance', 'inductance', 'thread', 'length', 'width', 'height',
    'positions', 'rows', 'pitch', 'wire gauge', 'voltage',
})  # fmt: skip
_FORM = frozenset({'package', 'footprint', 'material'})

_FIT_ORDER = {'drop-in': 0, 'close': 1, 'partial': 2, 'none': 3}
_OHM_PREFIX = {'r': '', 'k': 'k', 'm': 'M'}

# A number, an optional SI prefix and an optional unit: "100 kohm", "1/10W", "5".
_QUANTITY = re.compile(r'^(\d+/\d+|\d+(?:\.\d+)?)\s*([pnuµmkKMG]?)\s*([a-zA-ZΩ%]*)$')
_SI_PREFIX = {
    '': 1.0, 'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'µ': 1e-6, 'm': 1e-3,
    'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9,
}  # fmt: skip
_OHM_UNITS = frozenset({'ohm', 'ohms', 'r', 'ω'})


def _text(part: dict[str, Any]) -> str:
    """Name, description and keywords of a part, in either facts layout."""
    return ' '.join(
        str(part.get(key) or '')
        for key in ('name', 'description', 'current_description', 'keywords', 'current_keywords')
    )


def _parameters(part: dict[str, Any]) -> dict[str, str]:
    """Parameters as ``{lower-case name: value}``, in either facts layout."""
    raw = part.get('parameters') or {}
    if isinstance(raw, dict):
        pairs = [(name, value) for name, value in raw.items()]
    else:
        pairs = [(p.get('name'), p.get('value')) for p in raw]
    return {str(name or '').lower(): str(value) for name, value in pairs if str(value or '')}


def _quantity(value: str) -> tuple[float, str] | None:
    """A value such as "100 kohm" or "1/10 W" as a plain number and its unit."""
    match = _QUANTITY.match(value.strip())
    if not match:
        return None
    number, prefix, unit = match.groups()
    top, _slash, bottom = number.partition('/')
    if bottom and not float(bottom):
        return None
    amount = float(top) / float(bottom) if bottom else float(top)
    unit = unit.lower()
    return amount * _SI_PREFIX[prefix], '' if unit in _OHM_UNITS else unit


def _same(left: str, right: str) -> bool:
    """True when two values say the same thing: "100kohm" and "100 k", "0.1 W" and "1/10W"."""
    one, two = _quantity(left), _quantity(right)
    if one and two:
        # A side that leaves the unit out does not contradict the other.
        units_agree = one[1] == two[1] or not one[1] or not two[1]
        return units_agree and math.isclose(one[0], two[0], rel_tol=1e-9)
    return _NOT_ALNUM.sub('', left.lower()) == _NOT_ALNUM.sub('', right.lower())


def _quote(items: list[str]) -> str:
    return ', '.join(items)


# --- Feature 2: category ---------------------------------------------------


def category_pick(facts: dict[str, Any]) -> dict[str, Any]:
    """Pick the category whose name, keywords and usual parameters fit the part."""
    part = facts.get('part') or {}
    words = {embeddings.singular(word) for word in _words(_text(part).replace('_', ' '))}
    parameters = set(_parameters(part))
    scored: list[tuple[int, str, int, list[str]]] = []
    for candidate in facts.get('candidates') or []:
        path = str(candidate.get('path') or '')
        segments = [segment.strip() for segment in path.split('/') if segment.strip()]
        score = 0
        why: list[str] = []
        for depth, segment in enumerate(reversed(segments)):
            segment_words = {embeddings.singular(word) for word in _words(segment)}
            if segment_words and segment_words <= words:
                score += 4 if depth == 0 else 1
                if depth == 0:
                    why.append(f'the part text mentions "{segment.lower()}"')
        keyword_hits = {
            embeddings.singular(word) for word in _words(str(candidate.get('keywords') or ''))
        } & words
        score += len(keyword_hits)
        usual = sorted(
            name
            for name in (candidate.get('usual_parameters') or [])
            if str(name).lower() in parameters
        )
        score += len(usual)
        if usual:
            why.append(f'it has parameters usual for this category ({_quote(usual)})')
        scored.append((score, path, int(candidate.get('id') or 0), why))

    scored.sort(key=lambda item: (-item[0], item[1]))
    if not scored or scored[0][0] == 0:
        return {
            'category_id': 0,
            'reasoning': (
                'No category shares a word or a usual parameter with this part. ' + MOCK_NOTE
            ),
            'confidence': 'low',
        }
    best, path, category_id, why = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0
    if best >= 4 and best >= 2 * second:
        confidence = 'high'
    elif best > second:
        confidence = 'medium'
    else:
        confidence = 'low'
    reason = ' and '.join(why) if why else 'its keywords overlap with the part'
    return {
        'category_id': category_id,
        'reasoning': f'"{path}" fits best: {reason}. {MOCK_NOTE}',
        'confidence': confidence,
    }


# --- Feature 3: parameters ---------------------------------------------------


def _number_or_unit(number: str, unit: str, template: dict[str, Any]) -> str:
    """A plain number when the template already has a unit, else number and unit."""
    return number if template.get('units') else f'{number}{unit}'


def _read_value(
    label: str, template: dict[str, Any], tokens: list[str], text: str
) -> tuple[str, str]:
    """The value of one template, and the piece of text it was read from."""
    lower = text.lower()
    for token in tokens:
        if label == 'package' and _PACKAGE.match(token):
            return token.upper(), token
        if label == 'resistance' and (match := _RESISTANCE.match(token)):
            if 'resistor' not in lower and not lower.startswith('r '):
                continue
            whole, mark, rest = match.group(1), match.group(2).lower(), match.group(3)
            number = f'{whole}.{rest}' if rest else whole
            return f'{number}{_OHM_PREFIX[mark]}ohm', token
        if label == 'capacitance' and (match := _CAPACITANCE.match(token)):
            return f'{match.group(1)}{match.group(2).lower()}F', token
        if label == 'inductance' and (match := _INDUCTANCE.match(token)):
            return f'{match.group(1)}{match.group(2).lower()}H', token
        if label == 'tolerance' and (match := _PERCENT.match(token)):
            return _number_or_unit(match.group(1), '%', template), token
        if label == 'voltage' and (match := _VOLTAGE.match(token)):
            return _number_or_unit(match.group(1), 'V', template), token
        if label == 'power' and (match := _POWER.match(token)):
            return _number_or_unit(match.group(1), 'W', template), token
        if label in ('thread', 'length') and (match := _METRIC.match(token)):
            return match.group(1 if label == 'thread' else 2), token
    if label == 'pitch' and (match := _PITCH.search(text)):
        return match.group(1), match.group(0)
    if label in ('color', 'colour'):
        names = [str(choice) for choice in template.get('choices') or []] or list(_COLOURS)
        found = next((name for name in names if name.lower() in _words(lower)), '')
        return found, found.lower()
    if label == 'material':
        found = next((name for name in _MATERIALS if name in lower), '')
        return found.title(), found
    return '', ''


def _allowed(value: str, template: dict[str, Any]) -> str:
    """The value as the template wants it, or '' when it is not allowed."""
    choices = [str(choice) for choice in template.get('choices') or []]
    if not choices:
        return value
    return next((choice for choice in choices if choice.lower() == value.lower()), '')


def parameter_values(facts: dict[str, Any]) -> dict[str, Any]:
    """Read parameter values out of the part's name and description."""
    part = facts.get('part') or {}
    text = _text(part).replace('_', ' ')
    tokens = [token for token in _SEPARATORS.split(text) if token]
    found: list[dict[str, Any]] = []
    read = 0
    for template in facts.get('templates') or []:
        label = str(template.get('name') or '').lower()
        value, source = _read_value(label, template, tokens, text)
        value = _allowed(value, template)
        evidence = f'From "{source}" in the part name or description.'
        current = str(template.get('current_value') or '')
        if value:
            read += 1
        elif not current and (
            default := _allowed(str(template.get('category_default') or ''), template)
        ):
            value = default
            evidence = 'Default value of the category.'
        if value and value != current:
            found.append(
                {
                    'template_id': int(template.get('id') or 0),
                    'value': value,
                    'evidence': evidence,
                }
            )
    if found:
        reasoning = f'Found {len(found)} value(s), {read} of them in the name or description.'
    else:
        reasoning = 'The name and description hold no value for the open parameters.'
    return {
        'parameters': found,
        'reasoning': f'{reasoning} {MOCK_NOTE}',
        'confidence': 'high' if read >= 2 else 'medium' if read == 1 else 'low',
    }


# --- Features 4 and 5: duplicates and alternatives ----------------------------


def _name_tokens(name: str) -> tuple[set[str], set[str]]:
    """The tokens of a name that carry a value (have a digit), and the rest."""
    tokens = {token for token in re.split(r'[^a-z0-9%.]+', name.lower()) if token}
    values = {token for token in tokens if any(char.isdigit() for char in token)}
    return values, tokens - values


def _words_agree(left: set[str], right: set[str]) -> bool:
    """True when every word on the shorter side starts, or is, a word on the other."""
    small, large = (left, right) if len(left) <= len(right) else (right, left)
    return all(any(big.startswith(word) or word.startswith(big) for big in large) for word in small)


def _compare(part: dict[str, Any], other: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    """Parameter names that match, that differ, and that only the part states."""
    mine, theirs = _parameters(part), _parameters(other)
    same = sorted(name for name in mine if name in theirs and _same(mine[name], theirs[name]))
    differ = sorted(name for name in mine if name in theirs and name not in same)
    missing = sorted(name for name in mine if name not in theirs)
    return same, differ, missing


def _difference_text(part: dict[str, Any], other: dict[str, Any], names: list[str]) -> str:
    mine, theirs = _parameters(part), _parameters(other)
    return _quote([f'{name} ({mine[name]} vs {theirs[name]})' for name in names])


def duplicate_check(facts: dict[str, Any]) -> dict[str, Any]:
    """Call a candidate a duplicate when its name and parameters say the same thing."""
    part = facts.get('part') or {}
    name = str(part.get('name') or '')
    values, words = _name_tokens(name)
    matches: list[dict[str, Any]] = []
    for candidate in facts.get('candidates') or []:
        other_name = str(candidate.get('name') or '')
        other_values, other_words = _name_tokens(other_name)
        same, differ, _missing = _compare(part, candidate)
        same_name = _same(name, other_name) or (
            len(values) >= 2 and values == other_values and _words_agree(words, other_words)
        )
        same_ipn = bool(part.get('ipn')) and part.get('ipn') == candidate.get('ipn')
        if (same_name or same_ipn) and not differ:
            verdict = 'duplicate'
            reason = 'The names say the same thing once spacing and case are ignored'
            if same:
                reason += f', and the shared parameters match ({_quote(same)})'
        elif part.get('category') and part.get('category') == candidate.get('category'):
            verdict = 'variant'
            if differ:
                changed_text = _difference_text(part, candidate, differ)
                reason = f'Same category, but it differs in {changed_text}'
            else:
                changed = sorted((values ^ other_values) | (words ^ other_words))
                reason = f'Same category, but the names differ ({_quote(changed) or "wording"})'
        else:
            verdict = 'different'
            reason = 'Another kind of part: the category is not the same'
        matches.append(
            {
                'part_id': int(candidate.get('id') or 0),
                'verdict': verdict,
                'reasoning': f'{reason}.',
            }
        )
    count = sum(1 for match in matches if match['verdict'] == 'duplicate')
    if count:
        summary = f'{count} of {len(matches)} similar part(s) look like the same item.'
    else:
        summary = f'None of the {len(matches)} similar part(s) is the same item.'
    return {'matches': matches, 'summary': f'{summary} {MOCK_NOTE}'}


def _fit(same: list[str], differ: list[str], missing: list[str], similarity: float) -> str:
    if not same and not differ and not missing:
        # Nothing to compare: fall back to how alike the texts are.
        return 'close' if similarity >= 0.8 else 'partial' if similarity >= 0.5 else 'none'
    if any(name in _CORE for name in differ):
        return 'none'
    if any(name in _FORM for name in differ):
        return 'partial'
    if not differ and not missing:
        return 'drop-in'
    return 'close' if len(differ) + len(missing) == 1 else 'partial'


def alternatives(facts: dict[str, Any]) -> dict[str, Any]:
    """Rank candidates by how many of the part's parameters they match."""
    part = facts.get('part') or {}
    ranked: list[tuple[int, float, float, int, dict[str, Any]]] = []
    for candidate in facts.get('candidates') or []:
        same, differ, missing = _compare(part, candidate)
        similarity = float(candidate.get('similarity') or 0)
        fit = _fit(same, differ, missing, similarity)
        notes: list[str] = []
        if part.get('category') != candidate.get('category'):
            fit = 'none'
            notes.append('Another category')
        if same:
            notes.append(f'Matches on {_quote(same)}')
        if differ:
            notes.append(f'Differs in {_difference_text(part, candidate, differ)}')
        if missing:
            notes.append(f'Not stated: {_quote(missing)}')
        if not notes:
            notes.append('No parameters to compare, judged by name and description only')
        part_id = int(candidate.get('id') or 0)
        entry = {'part_id': part_id, 'fit': fit, 'reasoning': '. '.join(notes) + '.'}
        in_stock = float(candidate.get('in_stock') or 0)
        ranked.append((_FIT_ORDER[fit], -min(in_stock, 1.0), -similarity, part_id, entry))
    ranked.sort(key=lambda item: item[:4])
    entries = [item[4] for item in ranked]
    counts = {fit: sum(1 for entry in entries if entry['fit'] == fit) for fit in _FIT_ORDER}
    summary = (
        f'{counts["drop-in"]} drop-in and {counts["close"]} close alternative(s) '
        f'among {len(entries)} candidate(s).'
    )
    return {'alternatives': entries, 'summary': f'{summary} {MOCK_NOTE}'}


# --- Feature 6: search -------------------------------------------------------


def _candidate_terms(candidate: dict[str, Any]) -> set[str]:
    parameters = ' '.join(f'{name} {value}' for name, value in _parameters(candidate).items())
    return embeddings.term_set(
        ' '.join([_text(candidate), str(candidate.get('category') or ''), parameters])
    )


def search_ranking(facts: dict[str, Any]) -> dict[str, Any]:
    """Keep the candidates that hold more than half of the search words."""
    wanted = embeddings.keywords(str(facts.get('query') or ''))
    ranked: list[tuple[float, float, int, dict[str, Any]]] = []
    for candidate in facts.get('candidates') or []:
        terms = _candidate_terms(candidate)
        hits = [word for word in wanted if word in terms]
        if len(hits) * 2 <= len(wanted):
            continue
        reason = f'Matches: {_quote(hits)}'
        absent = [word for word in wanted if word not in hits]
        if absent:
            reason += f'. Not found: {_quote(absent)}'
        part_id = int(candidate.get('id') or 0)
        entry = {'part_id': part_id, 'reason': f'{reason}.'}
        score = float(candidate.get('score') or 0)
        ranked.append((-len(hits) / len(wanted), -score, part_id, entry))
    ranked.sort(key=lambda item: item[:3])
    looking_for = _quote(wanted) if wanted else 'nothing specific'
    return {
        'interpretation': f'Parts that mention: {looking_for}. {MOCK_NOTE}',
        'results': [item[3] for item in ranked[:10]],
    }
