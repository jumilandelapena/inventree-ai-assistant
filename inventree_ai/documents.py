"""Files a person uploads for the assistant: photos and spreadsheets.

An upload is checked, stored as an :class:`AIDocument` and handed to a job by
its id. Only the person who uploaded a file can use it. Uploads do not pile
up: a photo is deleted once it has been read, and anything left over is
removed after a few days.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.core.files.base import ContentFile
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import files
from .models import AIDocument

logger = logging.getLogger('inventree')

KEEP_DAYS = 7

Kind = AIDocument.Kind

# Largest upload accepted per kind, checked before the file is read.
LIMITS = {Kind.PHOTO: files.MAX_PHOTO_BYTES, Kind.TABLE: files.MAX_TABLE_BYTES}


def accept(kind: str, name: str, data: bytes, user: Any) -> AIDocument:
    """Check an upload and store it. Raises :class:`files.FileProblem`.

    A photo is stored as a scaled-down JPEG without metadata. The hash kept in
    the row is that of the file as it was uploaded.
    """
    name = str(name or 'upload').replace('\\', '/').rsplit('/', 1)[-1][:255]
    digest = files.sha256(data)
    if kind == Kind.PHOTO:
        photo = files.prepare_photo(data)
        stored, content_type, suffix = photo.data, photo.media_type, 'jpg'
    elif kind == Kind.TABLE:
        suffix = files.check_table(data, name)
        stored, content_type = data, f'text/{suffix}' if suffix != 'xlsx' else 'application/xlsx'
    else:  # pragma: no cover - guarded by the caller
        raise files.FileProblem('This kind of file is not supported.')
    purge_old()
    document = AIDocument(
        kind=kind,
        name=name,
        content_type=content_type,
        size=len(stored),
        sha256=digest,
        user=user,
    )
    document.file.save(f'upload.{suffix}', ContentFile(stored), save=False)
    document.save()
    return document


def owned(document_id: Any, user: Any, kind: str) -> AIDocument:
    """The upload with this id, if it is of the right kind and belongs to the user."""
    document = None
    if isinstance(document_id, int) and not isinstance(document_id, bool):
        document = AIDocument.objects.filter(pk=document_id, kind=kind).first()
    if document is None or document.user_id != getattr(user, 'pk', None):
        # Somebody else's upload looks exactly like one that does not exist.
        raise ValidationError({'document': 'Upload the file first.'})
    return document


def read(document: AIDocument) -> bytes:
    """The stored bytes of an upload."""
    with document.file.open('rb') as handle:
        return handle.read()


def discard(document: AIDocument | None) -> None:
    """Delete an upload and its file. Never raises."""
    if document is None:
        return
    try:
        document.delete()
    except Exception:  # pragma: no cover - cleaning up must not fail a job
        logger.exception('inventree-ai: could not delete upload %s', document.pk)


def purge_old() -> int:
    """Delete uploads nobody came back for. Returns how many were removed."""
    cutoff = timezone.now() - timedelta(days=KEEP_DAYS)
    old = list(AIDocument.objects.filter(created__lt=cutoff)[:200])
    for document in old:
        discard(document)
    return len(old)
