"""Find InvenTree records by the short type names the plugin stores."""

from __future__ import annotations

from typing import Any

from django.apps import apps
from rest_framework.exceptions import NotFound

# Short name -> (app label, model name). Grows as features cover more records.
MODEL_TYPES: dict[str, tuple[str, str]] = {
    'part': ('part', 'Part'),
    'stockitem': ('stock', 'StockItem'),
    'purchaseorder': ('order', 'PurchaseOrder'),
    'salesorder': ('order', 'SalesOrder'),
    'returnorder': ('order', 'ReturnOrder'),
    'build': ('build', 'Build'),
    'company': ('company', 'Company'),
    'supplierpart': ('company', 'SupplierPart'),
}

# The same types in words, for a person to read.
NAMES: dict[str, str] = {
    'part': 'part',
    'stockitem': 'stock item',
    'purchaseorder': 'purchase order',
    'salesorder': 'sales order',
    'returnorder': 'return order',
    'build': 'build order',
    'company': 'company',
    'supplierpart': 'supplier part',
}


def model_class(model_type: str) -> Any:
    """The Django model for a short type name. Unknown names are a 404."""
    try:
        return apps.get_model(*MODEL_TYPES[model_type])
    except (KeyError, LookupError) as exc:
        raise NotFound(f'Unknown record type "{model_type}".') from exc


def get_instance(model_type: str, model_id: Any) -> Any:
    """One record, or a 404."""
    instance = model_class(model_type).objects.filter(pk=model_id).first()
    if instance is None:
        raise NotFound(f'No {model_type} with id {model_id}.')
    return instance
