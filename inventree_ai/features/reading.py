"""What the features that read a document share: where the document comes from.

A data sheet is a PDF attached to the part (feature 7). A quote or a customer
order is either pasted as text or attached to the company as a PDF (features
17 and 18).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from rest_framework.exceptions import ValidationError

from .. import files
from ..llm import gateway, guard
from . import FeatureError

MAX_TEXT = guard.MAX_FIELD_CHARS


def attached_file(record: Any, attachment_id: Any) -> Any:
    """A file attached to this record, or ``None``. Links to web pages do not count."""
    from common.models import Attachment

    if isinstance(attachment_id, bool) or not isinstance(attachment_id, int):
        return None
    row = Attachment.objects.filter(
        pk=attachment_id, model_type=record._meta.model_name, model_id=record.pk
    ).first()
    return row if row is not None and row.attachment else None


def pdf_problem(row: Any) -> str:
    """Why this attachment cannot be read as a PDF, or '' when it can."""
    if files.extension(row.attachment.name) != 'pdf':
        return 'This attachment is not a PDF.'
    size = int(row.file_size or 0)
    if size > files.MAX_PDF_BYTES:
        return (
            f'This PDF is {files.megabytes(size)}. The limit is '
            f'{files.megabytes(files.MAX_PDF_BYTES)}.'
        )
    return ''


def read_pdf(row: Any) -> tuple[str, bytes, int]:
    """The name, the bytes and the number of pages of an attached PDF."""
    name = os.path.basename(row.attachment.name)
    with row.attachment.open('rb') as handle:
        # One byte more than allowed is enough to notice a file that is too large.
        data = handle.read(files.MAX_PDF_BYTES + 1)
    return name, data, files.check_pdf(data)


@dataclass(frozen=True)
class Document:
    """What a person gave to be read: pasted text, or one attached PDF."""

    text: str = ''
    files: tuple[gateway.FilePart, ...] = ()
    name: str = ''
    pages: int = 0

    @property
    def pasted(self) -> bool:
        """True for pasted text, which the plugin can search for itself."""
        return not self.files

    def facts(self) -> dict[str, Any]:
        """What the model is told about where the document comes from."""
        if self.pasted:
            return {'form': 'pasted text'}
        return {'form': 'attached PDF', 'file_name': self.name, 'pages': self.pages}


def clean_source(params: dict[str, Any], user: Any, instance: Any) -> dict[str, Any]:
    """Pasted text or a PDF attached to this very record: one of the two."""
    text = params.get('text')
    text = text.strip() if isinstance(text, str) else ''
    attachment = params.get('attachment')
    if text and attachment is not None:
        raise ValidationError({'text': 'Paste the text or choose a PDF, not both.'})
    if text:
        if len(text) > MAX_TEXT:
            raise ValidationError(
                {'text': f'The text has {len(text)} characters. The limit is {MAX_TEXT}.'}
            )
        return {'text': text}
    if attachment is None:
        raise ValidationError({'text': 'Paste the text, or choose a PDF attached to this record.'})
    row = attached_file(instance, attachment)
    if row is None:
        raise ValidationError({'attachment': 'Choose a PDF that is attached to this record.'})
    problem = pdf_problem(row)
    if problem:
        raise ValidationError({'attachment': problem})
    return {'attachment': row.pk}


def load(ctx: Any) -> Document:
    """The document a job was started with."""
    text = str(ctx.params.get('text') or '')
    if text:
        return Document(text=text)
    row = attached_file(ctx.instance, ctx.params.get('attachment'))
    if row is None:
        raise FeatureError('gone', 'The attachment is no longer there.')
    name, data, pages = read_pdf(row)
    part = gateway.FilePart(gateway.FILE_PDF, 'application/pdf', data, name)
    return Document(files=(part,), name=name, pages=pages)
