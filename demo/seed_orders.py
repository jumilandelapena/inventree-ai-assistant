"""Give the InvenTree demo dataset the supplier the sample quotes are from.

The sample quotes (``quote-northfield.pdf`` and ``quote-northfield.txt``) come
from a made-up company, Northfield Components. This script adds that company
as a supplier, with three supplier parts for parts of the demo dataset. The
other lines of the quotes are left unknown on purpose: they show what happens
with an item the supplier does not sell you yet.

ONLY FOR A DEMO DATABASE. Run it once:

    docker compose exec -T inventree-server sh -c \
        "cd src/backend/InvenTree && python manage.py shell" < demo/seed_orders.py

It also gives the placed order ``PO0020`` a destination. The sample packing
slip (``packing-slip.txt``) is for that order, and stock can only be received
where a destination is set.

Running it again changes nothing.
"""

from company.models import Company, SupplierPart
from order.models import PurchaseOrder
from part.models import Part
from stock.models import StockLocation

SUPPLIER = 'Northfield Components'
ABOUT = 'Electronic components distributor (made up, for the AI Assistant samples)'

# The supplier's order code -> the name of the demo part it is.
SOLD = {
    'NFC-R100-0402': 'R_100R_0402_1%',
    'NFC-R220-0402': 'R_220R_0402_1%',
    'NFC-C100P-0402': 'C_100pF_0402',
}


# The placed order the sample packing slip is for, and where its goods go.
SLIP_ORDER = 'PO0020'
SLIP_GOES_TO = 'Factory/Storage Room A'


def seed_destination() -> None:
    """Say where the goods of the sample order go, when nothing says so yet."""
    order = PurchaseOrder.objects.filter(reference=SLIP_ORDER).first()
    place = StockLocation.objects.filter(pathstring=SLIP_GOES_TO).first()
    if order is None or place is None:
        print(f'Skipped the destination: no {SLIP_ORDER} or no {SLIP_GOES_TO} in this dataset.')
    elif order.destination_id:
        print(f'{SLIP_ORDER}: already has a destination')
    else:
        order.destination = place
        order.save()
        print(f'{SLIP_ORDER}: destination set to {SLIP_GOES_TO}')


def seed() -> None:
    """Add the supplier and its supplier parts, where they are missing."""
    supplier, made = Company.objects.get_or_create(
        name=SUPPLIER,
        defaults={
            'description': ABOUT,
            'is_supplier': True,
            'is_customer': False,
            'is_manufacturer': False,
            'currency': 'USD',
        },
    )
    print(f'{SUPPLIER}: {"added" if made else "already there"} (id {supplier.pk})')
    for code, name in SOLD.items():
        part = Part.objects.filter(name=name).first()
        if part is None:
            print(f'Skipped {code}: no part named {name} in this dataset.')
            continue
        _source, new = SupplierPart.objects.get_or_create(
            supplier=supplier,
            SKU=code,
            defaults={'part': part, 'description': (part.description or '')[:250]},
        )
        print(f'{code} -> {name}: {"added" if new else "already there"}')


seed()
seed_destination()
