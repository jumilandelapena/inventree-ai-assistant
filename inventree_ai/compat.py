"""Every import from InvenTree's own code lives here.

The plugin API (``plugin`` and ``plugin.mixins``) is stable. Helpers such as
the task queue and the permission check are InvenTree internals that can move
between releases. Keeping them behind these few functions means there is one
file to fix when that happens.
"""

from __future__ import annotations

import inspect
from typing import Any

PLUGIN_SLUG = 'inventree-ai'
TASK_GROUP = 'inventree-ai'


def get_plugin() -> Any | None:
    """The active plugin instance, or ``None`` when it is not active."""
    from plugin import registry

    return registry.get_plugin(PLUGIN_SLUG)


def user_can(user: Any, model: Any, permission: str) -> bool:
    """Does the user hold ``permission`` (view, add, change, delete) on a model?

    This is InvenTree's own role check, the same one its API uses.
    """
    from users.permissions import check_user_permission

    return bool(check_user_permission(user, model, permission))


def offload(taskname: str, *args: Any, timeout: int | None = None) -> str | bool:
    """Hand a function to the background worker, to run exactly once.

    InvenTree retries failed tasks by default. A model call must not be
    repeated (it costs money and could create a second proposal), so retries
    are switched off. Options are passed only when this InvenTree supports
    them. Returns the task id, ``True`` if the task ran in-process (no worker
    is running), or ``False`` if it could not be started.
    """
    from InvenTree.tasks import offload_task

    supported = inspect.signature(offload_task).parameters
    options: dict[str, Any] = {'group': TASK_GROUP}
    if 'retry' in supported:
        options['retry'] = False
    if 'check_duplicates' in supported:
        options['check_duplicates'] = False
    if timeout and 'timeout' in supported:
        options['timeout'] = timeout
    return offload_task(taskname, *args, **options)


def parameter_error(record: Any, template: Any, value: str) -> str:
    """Why InvenTree would refuse this parameter value, or '' when it would not.

    Runs InvenTree's own checks (choices, units, validation plugins) on an
    unsaved row, so a value InvenTree cannot read is never suggested.
    """
    from common.models import Parameter
    from django.contrib.contenttypes.models import ContentType
    from django.core.exceptions import ValidationError

    parameter = Parameter(
        template=template,
        model_type=ContentType.objects.get_for_model(type(record)),
        model_id=record.pk,
        data=value,
    )
    try:
        parameter.clean()
    except ValidationError as exc:
        return ' '.join(exc.messages)
    except Exception:
        # An unexpected failure here must not hide the suggestion. The same
        # checks run again, for real, when a person approves it.
        return ''
    return ''


def _status_class(entity: str) -> Any:
    """InvenTree's status enumeration for a kind of record."""
    if entity == 'stock':
        from stock.status_codes import StockStatus

        return StockStatus
    if entity == 'build_order':
        from build.status_codes import BuildStatus

        return BuildStatus
    from order import status_codes

    return {
        'purchase_order': status_codes.PurchaseOrderStatus,
        'sales_order': status_codes.SalesOrderStatus,
        'return_order': status_codes.ReturnOrderStatus,
    }[entity]


def status_codes(entity: str) -> dict[str, int]:
    """Status names of a kind of record with the number stored for each.

    Names are lower case with spaces: "on hold", "in progress".
    """
    try:
        return {
            item.name.lower().replace('_', ' '): int(item.value) for item in _status_class(entity)
        }
    except (ImportError, KeyError):
        return {}


def open_status_codes(entity: str) -> list[int]:
    """The status numbers that mean an order is not finished yet."""
    try:
        if entity == 'build_order':
            from build.status_codes import BuildStatusGroups

            return list(BuildStatusGroups.ACTIVE_CODES)
        from order import status_codes as codes

        groups = {
            'purchase_order': codes.PurchaseOrderStatusGroups,
            'sales_order': codes.SalesOrderStatusGroups,
            'return_order': codes.ReturnOrderStatusGroups,
        }[entity]
        return list(groups.OPEN)
    except (ImportError, KeyError, AttributeError):
        return []


def order_status_name(kind: str, value: Any) -> str:
    """The name of an order's status in lower case: "pending", "in_progress".

    ``kind`` is "purchase", "sales" or "return". An unknown number gives ''.
    """
    try:
        from order import status_codes as codes

        enum = {
            'purchase': codes.PurchaseOrderStatus,
            'sales': codes.SalesOrderStatus,
            'return': codes.ReturnOrderStatus,
        }[kind]
        return str(enum(int(value)).name).lower()
    except (ImportError, KeyError, ValueError, TypeError, AttributeError):
        return ''


def return_outcomes() -> dict[str, int]:
    """What can be decided for a returned item, by name: "repair" -> its number.

    The undecided state ("pending") is left out.
    """
    try:
        from order.status_codes import ReturnOrderLineStatus

        return {
            item.name.lower(): int(item.value)
            for item in ReturnOrderLineStatus
            if item.name != 'PENDING'
        }
    except (ImportError, AttributeError):
        return {}


def currency_codes() -> list[str]:
    """The currencies this InvenTree is set up to use."""
    try:
        from common.currency import currency_codes as codes

        return [str(code) for code in codes()]
    except Exception:
        # Without the list, a currency is passed on and InvenTree checks it.
        return []


def build_status_name(value: Any) -> str:
    """The name of a build order's status in lower case: "pending", "production"."""
    try:
        from build.status_codes import BuildStatus

        return str(BuildStatus(int(value)).name).lower()
    except (ImportError, ValueError, TypeError, AttributeError):
        return ''


def global_flag(key: str) -> bool:
    """One of InvenTree's own yes-or-no settings. An unknown one counts as off."""
    try:
        from common.settings import get_global_setting

        return bool(get_global_setting(key, False))
    except Exception:
        return False
