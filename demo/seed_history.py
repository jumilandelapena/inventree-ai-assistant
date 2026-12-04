"""Give the InvenTree demo dataset some recent stock history.

The demo dataset has almost no stock movements in the last months, so the AI
Advisor page has little to say about use, counts and removals. This script
books a few removals and stock counts on seven screws of the demo dataset and
dates them over the last 170 days. It uses InvenTree's own stock functions, so
the history looks exactly like history made by hand.

ONLY FOR A DEMO DATABASE. It changes stock levels. Run it once:

    docker compose exec -T inventree-server sh -c \
        "cd src/backend/InvenTree && python manage.py shell" < demo/seed_history.py

Running it again books nothing new. It only moves the history up to today, so
that it stays inside the months the advice looks at.
"""

from datetime import datetime, time, timedelta

from audit.models import AuditLogEntry
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from part.models import Part
from stock.models import StockItem

NOTE = 'AI Assistant demo history'

# Part name -> what happened, as (days ago, action, amount). "take" removes the
# amount by hand, "count" books a stock count that found the amount.
STORY = {
    # Steady use that leaves 8: runs out before a delivery can arrive.
    'M3x25 SHS-ALL': [(day, 'take', 8) for day in range(85, 0, -7)][:12],
    # Steady use that leaves 27: below the reorder point, not yet urgent.
    'M5x20 SHS-ALL': [(day, 'take', 15) for day in range(88, 0, -9)][:10],
    # Used up completely.
    'M6x5 SHS-PLA': [(day, 'take', 25) for day in (70, 55, 40, 25, 10)],
    # One count far below the books.
    'M4x15 SHS-ALL': [(12, 'count', 430)],
    # Three counts that each came up a little short.
    'M5x10 SHS-ALL': [(150, 'count', 861), (90, 'count', 852), (20, 'count', 840)],
    # Small removals, then one eight times the usual size.
    'M6x10 SHS-ALL': [(day, 'take', 10) for day in (170, 150, 130, 110, 95)] + [(9, 'take', 80)],
    # Use that jumps in the last month.
    'M4x20 SHS-ALL': [(day, 'take', 6) for day in (160, 120, 80)]
    + [(day, 'take', 30) for day in (25, 18, 11, 4)],
}


def when(days_ago):
    """Noon of the day that many days ago."""
    stamp = datetime.combine(timezone.now().date() - timedelta(days=days_ago), time(12, 0))
    return timezone.make_aware(stamp) if settings.USE_TZ else stamp


def refresh(rows):
    """Move the history that is already there up to today."""
    newest = rows.order_by('-timestamp').values_list('timestamp', flat=True).first()
    latest = min(days_ago for events in STORY.values() for days_ago, _action, _amount in events)
    shift = when(latest) - newest.replace(hour=12, minute=0, second=0, microsecond=0)
    if shift.days <= 0:
        print('The demo history is already there and up to date. Nothing was changed.')
        return
    moved = rows.update(timestamp=F('timestamp') + timedelta(days=shift.days))
    print(f'The demo history was moved up by {shift.days} days ({moved} entries).')


def seed():
    """Book the events of the story and date them back."""
    there = AuditLogEntry.objects.filter(notes=NOTE)
    if there.exists():
        refresh(there)
        return
    user = get_user_model().objects.filter(is_superuser=True).order_by('pk').first()
    done = 0
    with transaction.atomic():
        for name, events in STORY.items():
            part = Part.objects.filter(name=name).first()
            item = (
                StockItem.objects.filter(StockItem.IN_STOCK_FILTER, part=part, serial=None)
                .order_by('-quantity')
                .first()
                if part
                else None
            )
            if item is None:
                print(f'Skipped {name}: not in this dataset.')
                continue
            for days_ago, action, amount in sorted(events, reverse=True):
                last = AuditLogEntry.objects.order_by('-pk').values_list('pk', flat=True).first()
                item = StockItem.objects.filter(pk=item.pk).first()
                if item is None:
                    break
                if action == 'take':
                    item.take_stock(amount, user, notes=NOTE)
                else:
                    item.stocktake(amount, user, notes=NOTE)
                made = AuditLogEntry.objects.filter(pk__gt=last or 0)
                done += made.update(timestamp=when(days_ago))
            print(f'{name}: {len(events)} entries')
    print(f'Done: {done} history entries were added.')


seed()
