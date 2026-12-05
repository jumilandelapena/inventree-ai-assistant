"""Read InvenTree's audit log for one record (feature 23).

The rules are in :mod:`inventree_ai.history`, which knows nothing about
Django. This module reads the entries a person may see, by the same rules as
InvenTree's own audit API, and turns them into the plain data the rules work
on.
"""

from __future__ import annotations

from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q

from . import history, text
from .features import FeatureError
from .forecast import n

# The newest entries of one record that are read. A longer log is cut, and says so.
MAX_ENTRIES = 1000
# A value is shown up to this length.
VALUE_LIMIT = 60
_ACTIONS = {0: history.CREATE, 1: history.UPDATE, 2: history.DELETE}


def _value(value: Any, choices: dict[Any, str] | None = None) -> str:
    """A stored value as a person reads it."""
    if value is None or value == '':
        return ''
    if choices:
        for key in (value, str(value)):
            if key in choices:
                return choices[key]
        try:
            return choices.get(int(value), str(value))
        except (TypeError, ValueError):
            return str(value)
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, (int, float)):
        return n(value)
    words = str(value)
    # "34.00000" is how a quantity is stored.
    return n(float(words)) if words.replace('.', '', 1).isdigit() else words


class _Fields:
    """What is known about the fields of each model: links and lists of choices."""

    def __init__(self) -> None:
        self._seen: dict[Any, dict[str, Any]] = {}

    def of(self, model: Any) -> dict[str, Any]:
        """Field name -> 'link', or the labels of its choices."""
        if model not in self._seen:
            found: dict[str, Any] = {}
            for item in model._meta.get_fields() if model else []:
                if getattr(item, 'is_relation', False):
                    found[item.name] = 'link'
                elif getattr(item, 'flatchoices', None):
                    found[item.name] = {key: str(label) for key, label in item.flatchoices}
            self._seen[model] = found
        return self._seen[model]


def _changes(raw: Any, known: dict[str, Any]) -> dict[str, history.Change]:
    found = {}
    for name, pair in (raw or {}).items() if isinstance(raw, dict) else ():
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        kind = known.get(name)
        if kind == 'link':
            # The id of another record says nothing, and its name may be one
            # this person is not allowed to see.
            found[name] = history.Change(shown=False)
            continue
        choices = kind if isinstance(kind, dict) else None
        found[name] = history.Change(
            old=text.one_line(_value(pair[0], choices), VALUE_LIMIT),
            new=text.one_line(_value(pair[1], choices), VALUE_LIMIT),
        )
    return found


def read(instance: Any, user: Any) -> tuple[list[history.Entry], int, int]:
    """(the entries this person may see, how many there are in all, how many are hidden).

    An entry is visible when the person may view the kind of record it is
    about. Entries of things that hang on the record (its lines, its stock
    items) follow the same rule, each for its own kind.
    """
    try:
        from audit.models import AuditLogEntry
        from audit.permissions import (
            get_viewable_audit_content_types,
            parent_permission_content_types,
            user_can_view_audit_model,
        )
    except ImportError as exc:
        raise FeatureError('unavailable', 'This InvenTree keeps no audit log.') from exc

    model = type(instance)
    if not user_can_view_audit_model(user, model):
        raise FeatureError('forbidden', 'You may not view the history of this kind of record.')
    kind = ContentType.objects.get_for_model(model)
    everything = AuditLogEntry.objects.filter(
        Q(content_type=kind, object_pk=str(instance.pk))
        | Q(parent_content_type=kind, parent_object_pk=str(instance.pk))
    )
    visible = everything
    allowed = get_viewable_audit_content_types(user)
    if allowed is not None:
        visible = visible.filter(content_type__in=allowed)
        if restricted := parent_permission_content_types():
            visible = visible.filter(
                ~Q(content_type__in=restricted) | Q(parent_content_type__in=allowed)
            )
    total = visible.count()
    hidden = everything.count() - total if allowed is not None else 0
    rows = list(visible.select_related('content_type').order_by('-timestamp', '-pk')[:MAX_ENTRIES])
    fields = _Fields()
    entries = []
    for row in reversed(rows):
        action = _ACTIONS.get(int(row.action))
        if action is None:
            continue
        about = row.content_type.model_class()
        own = row.content_type_id == kind.pk and str(row.object_pk) == str(instance.pk)
        entries.append(
            history.Entry(
                at=row.timestamp,
                action=action,
                kind=row.content_type.model,
                own=own,
                who=row.actor_username or '',
                name=text.one_line(row.object_repr or '', VALUE_LIMIT),
                event=str(row.event_label or '') if row.event_type is not None else '',
                # What a record was made with is not a change.
                changes={} if action == history.CREATE else _changes(row.changes, fields.of(about)),
            )
        )
    return entries, total, hidden
