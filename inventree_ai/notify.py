"""The weekly notification that points people to the digest (feature 22).

InvenTree's background worker calls :func:`send_weekly_digest` once a week.
No model is asked: the notification carries the headline, which is counted by
the plugin, and a link to the AI Advisor page. Each person gets the headline
of what they themselves may view.
"""

from __future__ import annotations

import logging
from typing import Any

from . import compat, config, features, queries

logger = logging.getLogger('inventree')

CATEGORY = 'inventree_ai.digest'
TITLE = 'Weekly operations digest'
PAGE = f'/web/plugin/{compat.PLUGIN_SLUG}/advisor'
MESSAGE_LIMIT = 250


def recipients() -> list[Any]:
    """The active users of the group named in the settings. No group, nobody."""
    from django.contrib.auth import get_user_model

    name = str(config.get('DIGEST_GROUP', '') or '').strip()
    if not name:
        return []
    return list(
        get_user_model().objects.filter(groups__name=name, is_active=True).distinct().order_by('pk')
    )


def _link() -> str | None:
    try:
        from InvenTree.helpers_model import construct_absolute_url

        return construct_absolute_url(PAGE) or None
    except Exception:
        return None


def send_weekly_digest() -> int:
    """Notify each person of the group. Returns how many notifications were sent."""
    from common.notifications import trigger_notification

    from .features import ops_digest

    feature = features.get('ops_digest')
    if feature is None or not feature.enabled():
        return 0
    year, week, _day = queries.today().isocalendar()
    link = _link()
    sent = 0
    for user in recipients():
        if not feature.may_run(user):
            continue
        try:
            told, _left_out = ops_digest.build(user)
            context = {'name': TITLE, 'message': told.headline[:MESSAGE_LIMIT]}
            if link:
                context['link'] = link
            trigger_notification(
                None,
                CATEGORY,
                # One per person and week: a worker that runs the task twice sends once.
                notification_uid=f'{year}-W{week:02d}-{user.pk}',
                targets=[user],
                context=context,
            )
            sent += 1
        except Exception:
            # One person's digest must not stop the others'.
            logger.exception('inventree-ai: weekly digest for user %s failed', user.pk)
    return sent
