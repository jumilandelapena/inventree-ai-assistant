"""Build the demo files: a data sheet and a quote (PDF) and two label photos (JPEG).

Run it inside the InvenTree image, which has WeasyPrint and Pillow:

    python demo/src/build.py

Name files to build only those, and leave the others as they are:

    python demo/src/build.py quote-northfield.pdf

The mock backend recognises the demo files by their SHA-256, so after a
rebuild the hashes in ``inventree_ai/llm/fixtures.py`` must be updated. The
unit tests fail until they are.
"""

from __future__ import annotations

import hashlib
import sys
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE.parent

# PDF -> the page it is printed from.
PDFS = {
    'datasheet-capacitor.pdf': 'datasheet-capacitor.html',
    'quote-northfield.pdf': 'quote-northfield.html',
}

LABELS = {
    'label-capacitor.jpg': {
        'maker': 'KESTREL PASSIVE COMPONENTS',
        'title': 'MLCC 100nF 50V X7R 0603',
        'lines': [
            ('P/N', 'KPC0603X104K050'),
            ('QTY', '4000 PCS'),
            ('LOT', '2511A07'),
            ('D/C', '2545'),
        ],
    },
    'label-switch.jpg': {
        'maker': 'ORIOLE SWITCH CO.',
        'title': 'TACTILE SWITCH 6x6x5mm SPST-NO 12V 50mA',
        'lines': [
            ('P/N', 'OSW-0605-160GF'),
            ('QTY', '1000 PCS'),
            ('LOT', '2609K21'),
            ('D/C', '2638'),
        ],
    },
}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """A DejaVu font when the system has one, Pillow's own otherwise."""
    name = 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default(size)


def barcode(
    draw: ImageDraw.ImageDraw, text: str, left: int, top: int, height: int, bars: int = 64
) -> None:
    """Bars that only look like a barcode: their widths come from the text."""
    x = left
    seed = zlib.crc32(text.encode())
    for index in range(bars):
        width = 3 + ((seed >> (index % 30)) & 3) * 2
        if index % 2 == 0:
            draw.rectangle([x, top, x + width, top + height], fill=(20, 20, 20))
        x += width + 2


def label(spec: dict) -> Image.Image:
    """A white label on a grey desk, a little rotated and blurred, like a phone photo."""
    width, height = 1100, 620
    sticker = Image.new('RGB', (width, height), (252, 252, 248))
    draw = ImageDraw.Draw(sticker)
    draw.rectangle([0, 0, width - 1, height - 1], outline=(60, 60, 60), width=4)
    draw.text((40, 30), spec['maker'], font=font(34, bold=True), fill=(15, 45, 80))
    draw.line([40, 86, width - 40, 86], fill=(60, 60, 60), width=3)
    draw.text((40, 108), spec['title'], font=font(40, bold=True), fill=(10, 10, 10))
    y = 190
    for key, value in spec['lines']:
        draw.text((40, y), key, font=font(30), fill=(90, 90, 90))
        draw.text((150, y - 4), value, font=font(36, bold=True), fill=(10, 10, 10))
        y += 62
    barcode(draw, spec['lines'][0][1], 40, y + 14, 110)
    barcode(draw, spec['lines'][2][1], 640, 210, 90, bars=44)

    desk = Image.new('RGB', (1600, 1200), (118, 112, 104))
    shade = ImageDraw.Draw(desk)
    for row in range(0, 1200, 4):
        tone = 104 + (row * 28) // 1200
        shade.rectangle([0, row, 1600, row + 4], fill=(tone + 10, tone + 5, tone))
    turned = sticker.rotate(-3.5, expand=True, resample=Image.BICUBIC, fillcolor=(118, 112, 104))
    mask = Image.new('L', sticker.size, 255).rotate(-3.5, expand=True, resample=Image.BICUBIC)
    desk.paste(turned, (240, 270), mask)
    return desk.filter(ImageFilter.GaussianBlur(0.6))


def main(only: list[str]) -> None:
    """Build the demo files (all, or the ones named) and print every hash."""
    from weasyprint import HTML

    for name, page in PDFS.items():
        if not only or name in only:
            HTML(filename=str(HERE / page)).write_pdf(str(OUT / name))
    for name, spec in LABELS.items():
        if not only or name in only:
            label(spec).save(OUT / name, 'JPEG', quality=88)
    for path in sorted(OUT.iterdir()):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            print(f'{digest}  {path.name}  {path.stat().st_size} bytes')


if __name__ == '__main__':
    main(sys.argv[1:])
