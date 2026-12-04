"""A small local text index, in pure Python.

The Claude API has no embeddings endpoint, and the plugin must work with no
network at all. So "find similar parts" starts with a classic technique: each
text becomes a sparse vector of hashed terms (words, joined value-and-unit
pairs, a few synonyms and character trigrams), terms are weighted by how rare
they are across the inventory, and two texts are compared by cosine
similarity.

This matches on shared terms, not on meaning. It is the cheap first step that
picks a short list of candidates. The model then judges that short list, which
is where the understanding comes from.

Nothing here imports Django, so it is tested with plain pytest.
"""

from __future__ import annotations

import math
import re
import zlib
from collections.abc import Iterable

# Bump when tokenising changes, so stored vectors are rebuilt.
VERSION = 1

# Number of hash buckets. Vectors are sparse, so a large space costs nothing
# and keeps two different terms from landing in the same bucket.
BUCKETS = 1 << 18

Vector = dict[int, float]

_SPLIT = re.compile(r'[^a-z0-9.%/+-]+')
_EDGE = '.-/+'
_VALUE_UNIT = re.compile(r'^(\d+(?:\.\d+)?)([a-z%]{1,5})$')
_NUMBER = re.compile(r'^\d+(?:\.\d+)?$')
_ALPHA = re.compile(r'^[a-z]+$')

UNITS = frozenset({
    'v', 'mv', 'kv', 'a', 'ma', 'ua', 'w', 'mw', 'kw', 'f', 'pf', 'nf', 'uf', 'mf',
    'h', 'nh', 'uh', 'mh', 'ohm', 'ohms', 'kohm', 'mohm', 'r', 'k', 'hz', 'khz',
    'mhz', 'ghz', 'mm', 'cm', 'm', 'in', 'g', 'kg', 'ml', 'l', 'awg', 'pin', 'pins',
    'way', 'pos', '%',
})  # fmt: skip

# Common short forms, mapped to the word a catalogue would use.
SYNONYMS = {
    'res': 'resistor',
    'cap': 'capacitor',
    'caps': 'capacitor',
    'ind': 'inductor',
    'choke': 'inductor',
    'conn': 'connector',
    'hdr': 'header',
    'ldo': 'regulator',
    'vreg': 'regulator',
    'mcu': 'microcontroller',
    'uc': 'microcontroller',
    'opamp': 'amplifier',
    'mosfet': 'transistor',
    'fet': 'transistor',
    'bjt': 'transistor',
    'xtal': 'crystal',
    'smt': 'smd',
    'tht': 'through-hole',
    'bolt': 'screw',
    'pcba': 'assembly',
    'psu': 'supply',
}

_STOP = frozenset({
    'a', 'an', 'and', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with', 'x', 'by', 'at',
})  # fmt: skip

# Weights of the different kinds of term.
_W_WORD = 1.0
_W_JOINED = 1.0
_W_PIECE = 0.5
_W_SYNONYM = 0.8
_W_TRIGRAM = 0.2


def singular(word: str) -> str:
    """A crude singular form: "resistors" -> "resistor", "assemblies" -> "assembly"."""
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 3 and word.endswith('s') and not word.endswith(('ss', 'us', 'is')):
        return word[:-1]
    return word


def _raw_tokens(text: str) -> list[str]:
    cleaned = str(text or '').lower().replace('_', ' ')
    return [token.strip(_EDGE) for token in _SPLIT.split(cleaned) if token.strip(_EDGE)]


def terms(text: str) -> list[tuple[str, float]]:
    """The weighted search terms of a text.

    ``"5 V regulator in SOT-23"`` gives, among others: ``5v`` (the number
    joined to its unit), ``regulator``, ``sot-23``, ``sot23`` and ``sot``.
    """
    found: list[tuple[str, float]] = []
    raw = _raw_tokens(text)
    for position, token in enumerate(raw):
        if token in _STOP:
            continue
        word = singular(token) if _ALPHA.match(token) else token
        found.append((word, _W_WORD))

        # "sot-23" also counts as "sot23", "sot" and "23".
        if any(mark in token for mark in '-/+'):
            pieces = [piece for piece in re.split(r'[-/+]', token) if piece]
            found.append((''.join(pieces), _W_JOINED))
            found.extend(
                (singular(piece) if _ALPHA.match(piece) else piece, _W_PIECE)
                for piece in pieces
                if piece not in _STOP
            )

        # "100nf" also counts as "100" and "nf"; "5" then "v" also counts as "5v".
        match = _VALUE_UNIT.match(token)
        if match and match.group(2) in UNITS:
            found.append((match.group(1), _W_PIECE))
        elif _NUMBER.match(token) and position + 1 < len(raw) and raw[position + 1] in UNITS:
            found.append((token + raw[position + 1], _W_JOINED))

        if word in SYNONYMS:
            found.append((SYNONYMS[word], _W_SYNONYM))

        # Trigrams let "resistor" find "resistance" and survive small typos.
        if _ALPHA.match(word) and len(word) >= 5:
            padded = f'^{word}$'
            found.extend((f'#{padded[i : i + 3]}', _W_TRIGRAM) for i in range(len(padded) - 2))
    return found


def keywords(text: str) -> list[str]:
    """The plain search words of a text, in order and without repeats.

    ``"5 V regulators in SOT-23"`` gives ``['5v', 'regulator', 'sot-23']``.
    """
    raw = _raw_tokens(text)
    found: list[str] = []
    skip = False
    for position, token in enumerate(raw):
        if skip:
            skip = False
            continue
        if token in _STOP:
            continue
        if _NUMBER.match(token) and position + 1 < len(raw) and raw[position + 1] in UNITS:
            word = token + raw[position + 1]
            skip = True
        else:
            word = singular(token) if _ALPHA.match(token) else token
            word = SYNONYMS.get(word, word)
        if word not in found:
            found.append(word)
    return found


def term_set(text: str) -> set[str]:
    """Every term of a text (without the trigrams), for exact word matching."""
    return {term for term, _weight in terms(text) if not term.startswith('#')}


def bucket(term: str) -> int:
    """The hash bucket of a term. Stable across processes and machines."""
    return zlib.crc32(term.encode('utf-8')) % BUCKETS


def embed(fields: Iterable[tuple[str, float]]) -> Vector:
    """Turn weighted pieces of text into one sparse vector.

    ``fields`` is a list of ``(text, weight)``: a part's name counts for more
    than its notes. A repeated term adds less each time (logarithmic), so one
    long field cannot drown out the rest.
    """
    counts: dict[int, float] = {}
    for text, field_weight in fields:
        for term, term_weight in terms(text):
            index = bucket(term)
            counts[index] = counts.get(index, 0.0) + field_weight * term_weight
    return {index: round(1.0 + math.log(1.0 + count), 4) for index, count in counts.items()}


def embed_text(text: str) -> Vector:
    """A vector for one plain text, such as a search query."""
    return embed([(text, 1.0)])


def pack(vector: Vector) -> list[list[float]]:
    """A vector as JSON-ready pairs, sorted so the same vector always looks the same."""
    return [[index, weight] for index, weight in sorted(vector.items())]


def unpack(pairs: Iterable[Iterable[float]]) -> Vector:
    """The reverse of :func:`pack`."""
    return {int(index): float(weight) for index, weight in pairs}


class Index:
    """Vectors of many records, searchable by cosine similarity.

    Terms that appear in almost every record (such as "smd") count for little;
    rare terms (such as a part number) count for a lot. This is the usual
    inverse document frequency weighting, worked out from the records given.
    """

    def __init__(self, vectors: dict[int, Vector]) -> None:
        self.vectors = vectors
        frequency: dict[int, int] = {}
        for vector in vectors.values():
            for index in vector:
                frequency[index] = frequency.get(index, 0) + 1
        total = len(vectors)
        self._idf = {
            index: 1.0 + math.log((1.0 + total) / (1.0 + count))
            for index, count in frequency.items()
        }
        # A term no record has is as rare as a term can be.
        self._idf_unseen = 1.0 + math.log(1.0 + total)
        self._norms = {key: self._norm(vector) for key, vector in vectors.items()}

    def __len__(self) -> int:
        return len(self.vectors)

    def _weight(self, index: int) -> float:
        return self._idf.get(index, self._idf_unseen)

    def _norm(self, vector: Vector) -> float:
        return math.sqrt(sum((value * self._weight(index)) ** 2 for index, value in vector.items()))

    def score(self, query: Vector, key: int) -> float:
        """Cosine similarity (0 to 1) between a query vector and one record."""
        vector = self.vectors.get(key)
        if not vector or not query:
            return 0.0
        small, large = (query, vector) if len(query) <= len(vector) else (vector, query)
        dot = sum(
            value * large[index] * self._weight(index) ** 2
            for index, value in small.items()
            if index in large
        )
        if dot <= 0.0:
            return 0.0
        norm = self._norm(query) * self._norms[key]
        return min(1.0, dot / norm) if norm else 0.0

    def search(
        self,
        query: Vector,
        limit: int = 10,
        *,
        exclude: Iterable[int] = (),
        minimum: float = 0.0,
        only: Iterable[int] | None = None,
    ) -> list[tuple[int, float]]:
        """The records most similar to ``query``, best first.

        Ties are broken by key, so the same question always gives the same
        order.
        """
        skip = set(exclude)
        keys = self.vectors.keys() if only is None else [key for key in only if key in self.vectors]
        scored = []
        for key in keys:
            if key in skip:
                continue
            value = self.score(query, key)
            if value > minimum:
                scored.append((key, round(value, 4)))
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored[:limit]

    def similar(
        self,
        key: int,
        limit: int = 10,
        *,
        minimum: float = 0.0,
        only: Iterable[int] | None = None,
    ) -> list[tuple[int, float]]:
        """The records most similar to one of the indexed records."""
        vector = self.vectors.get(key)
        if not vector:
            return []
        return self.search(vector, limit, exclude=[key], minimum=minimum, only=only)

    def coverage(self, query: Vector, key: int) -> float:
        """Share of the query's weight that the record contains (0 to 1).

        Cosine similarity punishes a long record for everything it says beyond
        the query. For a short search phrase the better question is "how much
        of what was asked for is in here?".
        """
        vector = self.vectors.get(key)
        if not vector or not query:
            return 0.0
        total = sum(value * self._weight(index) for index, value in query.items())
        hit = sum(value * self._weight(index) for index, value in query.items() if index in vector)
        return round(hit / total, 4) if total else 0.0

    def lookup(
        self,
        query: Vector,
        limit: int = 10,
        *,
        minimum: float = 0.0,
        only: Iterable[int] | None = None,
    ) -> list[tuple[int, float]]:
        """Records that hold most of a short query, best first.

        The score is mostly :meth:`coverage`, with a little cosine similarity
        so that, of two records that both hold every term, the more focused
        one comes first.
        """
        keys = self.vectors.keys() if only is None else [key for key in only if key in self.vectors]
        scored = []
        for key in keys:
            covered = self.coverage(query, key)
            if covered <= 0.0:
                continue
            value = round(0.75 * covered + 0.25 * self.score(query, key), 4)
            if value > minimum:
                scored.append((key, value))
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored[:limit]
