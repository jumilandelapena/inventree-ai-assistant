"""Checks on files before the assistant reads them.

A file's name and the type the browser reports can both lie, so the type is
decided from the first bytes of the file. Limits are checked here, before a
file is stored or sent anywhere, and a file that is too large is refused with
a clear message. Nothing is ever cut short silently.

Only the standard library is needed to import this module. Reading PDF page
counts (``pypdf``) and photos (``Pillow``) uses packages InvenTree already
ships, imported when first used.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

PDF = 'pdf'
PHOTO = 'photo'
TABLE = 'table'

MB = 1024 * 1024

# The Claude API takes more (128 MB per request and 600 pages, or 100 pages on
# models with a smaller context window). These limits are set lower on purpose:
# they work with every model, and a data sheet above them is unusual.
MAX_PDF_BYTES = 20 * MB
MAX_PDF_PAGES = 100
MAX_PHOTO_BYTES = 15 * MB
MAX_TABLE_BYTES = 5 * MB

# A photo is scaled down to this long edge before it is stored or sent. It is
# plenty to read a label, and keeps the upload small.
PHOTO_EDGE = 2000
PHOTO_QUALITY = 88

PHOTO_TYPES = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}
TABLE_EXTENSIONS = ('csv', 'tsv', 'xlsx')


class FileProblem(Exception):
    """A file cannot be used. The message is shown to the person who chose it."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Photo:
    """A photo made ready to send: a JPEG of sensible size, with no metadata."""

    data: bytes
    width: int
    height: int
    media_type: str = 'image/jpeg'


def sha256(data: bytes) -> str:
    """Hex SHA-256 of some bytes."""
    return hashlib.sha256(data).hexdigest()


def extension(name: str) -> str:
    """The lower-case extension of a file name, without the dot."""
    _stem, dot, ext = str(name or '').rpartition('.')
    return ext.lower() if dot else ''


def megabytes(size: int) -> str:
    """A size for a message: "3.2 MB"."""
    return f'{size / MB:.1f} MB'


def sniff(data: bytes) -> str:
    """The media type of a file, read from its first bytes. '' when unknown."""
    head = data[:16]
    if head.startswith(b'%PDF-'):
        return 'application/pdf'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head.startswith(b'RIFF') and head[8:12] == b'WEBP':
        return 'image/webp'
    if head.startswith(b'PK\x03\x04'):
        return 'application/zip'
    return ''


def _too_large(size: int, limit: int, what: str) -> FileProblem:
    return FileProblem(f'The {what} is {megabytes(size)}. The limit is {megabytes(limit)}.')


def check_pdf(data: bytes) -> int:
    """Check that the bytes are a PDF the assistant can read. Returns the page count.

    The count is 0 when it cannot be worked out here (``pypdf`` missing or a
    damaged file): the API then makes the final call.
    """
    if not data:
        raise FileProblem('The file is empty.')
    if len(data) > MAX_PDF_BYTES:
        raise _too_large(len(data), MAX_PDF_BYTES, 'PDF')
    if sniff(data) != 'application/pdf':
        raise FileProblem('This file is not a PDF.')
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - pypdf ships with InvenTree
        return 0
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise FileProblem(
                'This PDF is protected with a password. Save a copy without one and attach that.'
            )
        pages = len(reader.pages)
    except FileProblem:
        raise
    except Exception:
        # A PDF that pypdf cannot parse may still be readable by the model.
        return 0
    if pages > MAX_PDF_PAGES:
        raise FileProblem(
            f'This PDF has {pages} pages. The limit is {MAX_PDF_PAGES}. Attach only '
            'the pages with the specifications.'
        )
    return pages


def prepare_photo(data: bytes) -> Photo:
    """Check a photo and turn it into a JPEG that is ready to send.

    The picture is turned upright, scaled down when it is very large, and
    saved again. Saving it again also drops the metadata a phone adds, such as
    the place where the photo was taken.
    """
    if not data:
        raise FileProblem('The file is empty.')
    if len(data) > MAX_PHOTO_BYTES:
        raise _too_large(len(data), MAX_PHOTO_BYTES, 'photo')
    if sniff(data) not in PHOTO_TYPES:
        raise FileProblem('Use a JPEG, PNG or WebP picture.')
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        # verify() leaves the image unusable, so it is opened a second time.
        with Image.open(io.BytesIO(data)) as picture:
            picture = ImageOps.exif_transpose(picture)
            if picture.mode != 'RGB':
                # Transparent areas become white, as on paper.
                rgba = picture.convert('RGBA')
                flat = Image.new('RGB', rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel('A'))
                picture = flat
            picture.thumbnail((PHOTO_EDGE, PHOTO_EDGE))
            out = io.BytesIO()
            picture.save(out, 'JPEG', quality=PHOTO_QUALITY)
            return Photo(out.getvalue(), picture.width, picture.height)
    except FileProblem:
        raise
    except Exception as exc:
        raise FileProblem('This picture could not be opened. Is the file damaged?') from exc


def check_table(data: bytes, name: str) -> str:
    """Check a spreadsheet upload. Returns its extension (csv, tsv or xlsx)."""
    ext = extension(name)
    if ext not in TABLE_EXTENSIONS:
        raise FileProblem('Use a CSV, TSV or Excel (.xlsx) file.')
    if not data:
        raise FileProblem('The file is empty.')
    if len(data) > MAX_TABLE_BYTES:
        raise _too_large(len(data), MAX_TABLE_BYTES, 'file')
    kind = sniff(data)
    if ext == 'xlsx' and kind != 'application/zip':
        raise FileProblem('This is not an Excel (.xlsx) file.')
    if ext != 'xlsx' and kind:
        raise FileProblem(f'This is not a {ext.upper()} file.')
    return ext
