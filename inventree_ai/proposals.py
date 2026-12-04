"""Proposals: the only way the AI changes anything.

A feature never writes to InvenTree. It stores an :class:`AIProposal` with the
suggested values. A person looks at it, may edit it, and approves or rejects
it. The change is written inside the approval request, through InvenTree's own
serializer, so the usual validation runs and InvenTree's audit log names the
person who approved it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError

from . import compat, records
from .models import AIJob, AIProposal

Status = AIProposal.Status


class Conflict(APIException):
    """The proposal can no longer be decided."""

    status_code = 409
    default_code = 'conflict'
    default_detail = 'This proposal has already been decided.'


@dataclass(frozen=True)
class Kind:
    """One kind of change a proposal can carry."""

    key: str
    model_type: str
    # Permission the deciding user needs on the record's model.
    permission: str
    # Text fields that may be written, with their maximum length.
    fields: dict[str, int]
    apply: Callable[[Any, dict[str, Any], Any], None]


def _apply_part_update(part: Any, data: dict[str, Any], request: Any) -> None:
    from part.serializers import PartSerializer

    serializer = PartSerializer(part, data=data, partial=True, context={'request': request})
    serializer.is_valid(raise_exception=True)
    serializer.save()


KINDS: dict[str, Kind] = {
    kind.key: kind
    for kind in (
        Kind(
            key='part.update',
            model_type='part',
            permission='change',
            fields={'description': 250, 'keywords': 250},
            apply=_apply_part_update,
        ),
    )
}


def clean_payload(kind: Kind, payload: Any) -> dict[str, str]:
    """Check values before they are stored or written. Only listed fields pass."""
    if not isinstance(payload, dict) or not payload:
        raise ValidationError({'payload': 'Expected an object with the fields to change.'})
    unknown = sorted(set(payload) - set(kind.fields))
    if unknown:
        raise ValidationError({'payload': f'Fields not allowed here: {", ".join(unknown)}.'})
    data: dict[str, str] = {}
    for name, value in payload.items():
        if not isinstance(value, str):
            raise ValidationError({name: 'Must be text.'})
        value = value.strip()
        if len(value) > kind.fields[name]:
            raise ValidationError({name: f'At most {kind.fields[name]} characters.'})
        data[name] = value
    return data


def create(
    *,
    job: AIJob,
    kind: str,
    model_id: int,
    title: str,
    payload: dict[str, Any],
    current: dict[str, Any],
    summary: str = '',
    confidence: str = '',
) -> AIProposal:
    """Store a suggestion. An older undecided one for the same record is retired."""
    spec = KINDS[kind]
    data = clean_payload(spec, payload)
    same = {
        'feature': job.feature,
        'kind': kind,
        'model_type': spec.model_type,
        'model_id': model_id,
    }
    with transaction.atomic():
        AIProposal.objects.filter(status=Status.PENDING, **same).update(
            status=Status.SUPERSEDED, decided=timezone.now()
        )
        return AIProposal.objects.create(
            job=job,
            title=title[:200],
            summary=summary,
            confidence=confidence,
            payload=data,
            current=current,
            created_by=job.user,
            **same,
        )


def can_decide(user: Any, proposal: AIProposal) -> bool:
    """May this user approve or reject the proposal?"""
    kind = KINDS.get(proposal.kind)
    if kind is None:
        return False
    return compat.user_can(user, records.model_class(kind.model_type), kind.permission)


def _locked(proposal_id: Any, user: Any) -> tuple[AIProposal, Kind]:
    proposal = AIProposal.objects.select_for_update().filter(pk=proposal_id).first()
    if proposal is None or proposal.kind not in KINDS:
        raise NotFound('No such proposal.')
    if not can_decide(user, proposal):
        raise PermissionDenied('You do not have permission to decide this proposal.')
    if proposal.status != Status.PENDING:
        raise Conflict()
    return proposal, KINDS[proposal.kind]


def approve(proposal_id: Any, request: Any, payload: Any = None) -> AIProposal:
    """Write the change as the requesting user and mark the proposal approved.

    ``payload`` lets the person edit the suggestion first. If InvenTree rejects
    the values, the error is raised and the proposal stays pending. If the
    record is gone, the proposal is marked failed and returned.
    """
    with transaction.atomic():
        proposal, kind = _locked(proposal_id, request.user)
        data = clean_payload(kind, payload if payload is not None else proposal.payload)
        model = records.model_class(kind.model_type)
        instance = model.objects.filter(pk=proposal.model_id).first()
        proposal.decided_by = request.user
        proposal.decided = timezone.now()
        if instance is None:
            proposal.status = Status.FAILED
            proposal.error = 'The record no longer exists.'
        else:
            kind.apply(instance, data, request)
            proposal.status = Status.APPROVED
            proposal.applied = data
        proposal.save()
        return proposal


def reject(proposal_id: Any, request: Any) -> AIProposal:
    """Mark the proposal rejected. Nothing is written to the record."""
    with transaction.atomic():
        proposal, _kind = _locked(proposal_id, request.user)
        proposal.status = Status.REJECTED
        proposal.decided_by = request.user
        proposal.decided = timezone.now()
        proposal.save()
        return proposal
