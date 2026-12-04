"""Keep the search vectors of parts up to date, and query them.

The vectors live in the plugin's own ``AIEmbedding`` table. They are rebuilt
lazily: a feature that needs the index calls :func:`sync_parts`, which looks at
every part but only rewrites the vectors whose text changed. Syncing is
throttled, so many searches in a row cost one pass over the parts.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from typing import Any

from django.core.cache import cache
from django.db.models import Max

from . import embeddings, facts
from .models import AIEmbedding

PART = 'part'

# Seconds during which a finished sync is trusted, as long as no part was
# added or removed. Edits to existing parts are picked up after this time.
SYNC_EVERY = 120
BATCH = 200

Field = tuple[str, float]


def part_fields(part: Any) -> list[Field]:
    """The text of a part that is worth searching, with a weight per piece."""
    fields: list[Field] = [
        (part.name, 3.0),
        (part.IPN or '', 2.0),
        (part.keywords or '', 2.0),
        (part.description or '', 1.5),
        (part.category.pathstring if part.category else '', 1.0),
    ]
    fields.extend(
        (f'{p.template.name} {facts.parameter_text(p.data, p.template.units)}', 1.5)
        for p in facts.part_parameters(part)[:30]
    )
    fields.extend((m.MPN or '', 1.5) for m in part.manufacturer_parts.all()[:5])
    return [(text, weight) for text, weight in fields if text]


def _digest(fields: list[Field]) -> str:
    body = json.dumps([embeddings.VERSION, fields], ensure_ascii=False)
    return hashlib.sha256(body.encode('utf-8')).hexdigest()


def _parts() -> Any:
    from part.models import Part

    return Part.objects.select_related('category').prefetch_related(
        'parameters_list__template', 'manufacturer_parts__manufacturer', 'supplier_parts__supplier'
    )


def _stamp() -> str:
    """Changes whenever a part is added or removed, or vectors go missing."""
    from part.models import Part

    newest = Part.objects.aggregate(newest=Max('pk'))['newest'] or 0
    vectors = AIEmbedding.objects.filter(model_type=PART).count()
    return f'inventree-ai:index:part:{Part.objects.count()}:{newest}:{vectors}'


def _row(part: Any) -> tuple[str, list[list[float]]]:
    fields = part_fields(part)
    return _digest(fields), embeddings.pack(embeddings.embed(fields))


def sync_parts(*, force: bool = False) -> int:
    """Bring the vectors of all parts up to date. Returns how many were written."""
    if not force and cache.get(_stamp()):
        return 0
    known = dict(AIEmbedding.objects.filter(model_type=PART).values_list('model_id', 'text_hash'))
    seen: set[int] = set()
    fresh: list[AIEmbedding] = []
    written = 0
    for part in _parts().order_by('pk').iterator(chunk_size=BATCH):
        seen.add(part.pk)
        digest, vector = _row(part)
        if known.get(part.pk) == digest:
            continue
        written += 1
        if part.pk in known:
            AIEmbedding.objects.filter(model_type=PART, model_id=part.pk).update(
                text_hash=digest, vector=vector
            )
        else:
            fresh.append(
                AIEmbedding(model_type=PART, model_id=part.pk, text_hash=digest, vector=vector)
            )
    # Another job may be syncing at the same moment: its rows win.
    AIEmbedding.objects.bulk_create(fresh, batch_size=BATCH, ignore_conflicts=True)
    gone = set(known) - seen
    if gone:
        AIEmbedding.objects.filter(model_type=PART, model_id__in=gone).delete()
    cache.set(_stamp(), True, SYNC_EVERY)
    return written


def refresh_part(part_id: int) -> None:
    """Rebuild the vector of one part now (it may have just been edited)."""
    part = _parts().filter(pk=part_id).first()
    if part is None:
        AIEmbedding.objects.filter(model_type=PART, model_id=part_id).delete()
        return
    digest, vector = _row(part)
    AIEmbedding.objects.update_or_create(
        model_type=PART, model_id=part.pk, defaults={'text_hash': digest, 'vector': vector}
    )


def load_parts(only: Iterable[int] | None = None) -> embeddings.Index:
    """All part vectors as a searchable index.

    ``only`` limits the index to some parts. Term rarity is then worked out
    within that group, which is what you want when comparing parts of one
    category with each other.
    """
    rows = AIEmbedding.objects.filter(model_type=PART)
    if only is not None:
        rows = rows.filter(model_id__in=list(only))
    return embeddings.Index(
        {
            model_id: embeddings.unpack(vector)
            for model_id, vector in rows.values_list('model_id', 'vector').iterator(chunk_size=2000)
        }
    )


def part_index(part_id: int | None = None) -> embeddings.Index:
    """The up-to-date index of all parts. ``part_id`` is refreshed first."""
    sync_parts()
    if part_id is not None:
        refresh_part(part_id)
    return load_parts()


def parts_by_id(ids: Iterable[int]) -> dict[int, Any]:
    """Load parts with the relations the fact builders read."""
    return {part.pk: part for part in _parts().filter(pk__in=list(ids))}
