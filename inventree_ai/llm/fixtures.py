"""What the mock backend "reads" in the demo files.

The mock cannot read a PDF or a photo. It knows the files in ``demo/`` by
their SHA-256 and answers with what a careful reader would find in them. For
any other file it says plainly that it does not know the document.

After rebuilding a demo file (``demo/src/build.py``), update its hash here.
A unit test compares this table with the files on disk.
"""

from __future__ import annotations

from typing import Any

DATASHEET_CAPACITOR = '307f3eb0ee8c9f02e9c5fd506bdae4f77b4db5734978d9354e7d4e962df809de'
LABEL_CAPACITOR = '022dedac1cb877c889887acfa87068e8e313ab5fe83ead87329cedb749bcf131'
LABEL_SWITCH = '11686f3753e65f682885795a2442b48feaea2d69e8cea54dade93d797d892210'
QUOTE_NORTHFIELD = '439ff1298664b6c72761590d54c1cdedf1a26c7f8a17e9691d92c87a383a7e34'

# Demo file name -> hash, for the test that keeps this table honest.
DEMO_FILES = {
    'datasheet-capacitor.pdf': DATASHEET_CAPACITOR,
    'label-capacitor.jpg': LABEL_CAPACITOR,
    'label-switch.jpg': LABEL_SWITCH,
    'quote-northfield.pdf': QUOTE_NORTHFIELD,
}

# Per parameter name: the value for a template that has units, the value for
# one that has none, the page, and the words on that page.
DATASHEETS: dict[str, dict[str, Any]] = {
    DATASHEET_CAPACITOR: {
        'title': 'KPC0805X106K025: 10 uF, 25 V, X7R multilayer ceramic capacitor',
        # The data sheet is about a part whose text holds one of these words.
        'about': ('capacitor', 'mlcc', 'kpc0805x106k025'),
        'values': {
            'capacitance': ('10uF', '10uF', 1, 'Capacitance 10 µF'),
            'tolerance': ('10', '10%', 1, 'Capacitance tolerance ±10 % (code K)'),
            'voltage': ('25', '25V', 1, 'Rated voltage 25 V DC'),
            'temperature coefficient': (
                'X7R',
                'X7R',
                1,
                'Dielectric (temperature coefficient) X7R',
            ),
            'package': ('0805', '0805', 1, 'Case size 0805 (2012 metric)'),
            'polarized': ('No', 'No', 1, 'Polarity Not polarized'),
            'length': ('2.0', '2.0mm', 2, 'Length (L) 2.00 ± 0.20'),
            'width': ('1.25', '1.25mm', 2, 'Width (W) 1.25 ± 0.20'),
            'height': ('1.25', '1.25mm', 2, 'Thickness (T) 1.25 ± 0.20'),
        },
    },
}

LABELS: dict[str, dict[str, Any]] = {
    LABEL_CAPACITOR: {
        'shows': 'A reel label for ceramic capacitors',
        'part_numbers': ['KPC0603X104K050'],
        'manufacturer': 'Kestrel Passive Components',
        'name': 'MLCC 100nF 50V X7R 0603',
        'description': 'Multilayer ceramic capacitor, 100nF, 50V, X7R, 0603 package',
        'keywords': ['capacitor', 'mlcc', 'ceramic', 'x7r', '0603'],
        'search_text': '100nF capacitor 0603',
        'quantity': '4000 pcs',
        'notes': 'Lot 2511A07, date code 2545.',
    },
    LABEL_SWITCH: {
        'shows': 'A bag label for tactile switches',
        'part_numbers': ['OSW-0605-160GF'],
        'manufacturer': 'Oriole Switch Co.',
        'name': 'Tactile switch 6x6x5mm SPST-NO',
        'description': 'Tactile switch, 6x6x5mm, SPST-NO, 12V 50mA',
        'keywords': ['switch', 'tactile', 'push button', 'spst'],
        'search_text': 'tactile switch 6x6x5mm SPST-NO',
        'quantity': '1000 pcs',
        'notes': 'Lot 2609K21, date code 2638.',
    },
}


def _quote_line(
    sku: str, mpn: str, description: str, quantity: float, unit_price: float
) -> dict[str, Any]:
    return {
        'sku': sku,
        'mpn': mpn,
        'description': description,
        'quantity': quantity,
        'unit_price': unit_price,
    }


# What the sample quote says, as a careful reader would write it down.
QUOTES: dict[str, dict[str, Any]] = {
    QUOTE_NORTHFIELD: {
        'is_quote': True,
        'supplier_name': 'Northfield Components',
        'quote_number': 'NQ-48213',
        'quote_date': '2026-11-24',
        'valid_until': '2026-12-24',
        'currency': 'USD',
        'lines': [
            _quote_line('NFC-R100-0402', '', 'Thick film resistor 100R, 0402, 1 %', 5000, 0.0042),
            _quote_line('NFC-R220-0402', '', 'Thick film resistor 220R, 0402, 1 %', 5000, 0.0042),
            _quote_line('NFC-C100P-0402', '', 'Ceramic capacitor 100 pF, 0402, C0G', 2000, 0.011),
            _quote_line(
                'NFC-CAN-2561', 'MCP2561SN', 'High-speed CAN transceiver, SOIC-8', 250, 0.98
            ),
            _quote_line('NFC-TVS-5V0', 'OTV-5V0-600B', 'TVS diode 5 V, 600 W, SMB', 500, 0.145),
        ],
        'reasoning': (
            'The quote has one table with five items. Subtotal, shipping and the '
            'total were left out.'
        ),
        'confidence': 'high',
    },
}

# No sample order comes as a PDF: the sample customer order is an email to paste.
ORDERS: dict[str, dict[str, Any]] = {}

# No sample packing slip comes as a PDF either: the sample is text to paste.
SLIPS: dict[str, dict[str, Any]] = {}
