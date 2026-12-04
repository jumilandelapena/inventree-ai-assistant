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
