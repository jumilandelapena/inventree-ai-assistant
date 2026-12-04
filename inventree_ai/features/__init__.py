"""The features of the plugin, one module each.

A feature says where it lives (on a record's panel, or on a page of its own),
which permission the user needs, and how to do its work (``run``). The job
runner in :mod:`inventree_ai.jobs` calls ``run`` in the background worker and
hands it a ``Run``: the record, the parameters, and ``ask`` to call the model.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .. import config

# How the user interface shows a feature's result.
VIEW_PROPOSAL = 'proposal'  # a suggestion card to approve or reject
VIEW_MATCHES = 'matches'  # a list of parts with a verdict, plus suggestion cards
VIEW_PAGE = 'page'  # a page of its own


class FeatureError(Exception):
    """A feature could not produce a result. The message is shown to the user."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Feature:
    """One AI feature."""

    key: str
    title: str
    description: str
    # Plugin setting that switches this feature on or off.
    setting: str
    # Record type whose panel the feature lives on. Empty for a page feature.
    model_type: str
    # Permission the user needs to run it (on ``model_type``, or on ``access``).
    permission: str
    # Does the work in the background worker and returns the JSON result.
    run: Callable[[Any], dict[str, Any]]
    view: str = VIEW_PROPOSAL
    # Label of the button that starts it.
    action: str = 'Suggest'
    # For a page feature: the record type its permission is checked on.
    access: str = ''
    # Checks the request's ``params``. Raises a DRF ValidationError.
    clean_params: Callable[[dict[str, Any]], dict[str, Any]] | None = None

    @property
    def access_model(self) -> str:
        """Record type the permission check applies to."""
        return self.model_type or self.access

    def enabled(self) -> bool:
        """On when both the master switch and the feature's own switch are on."""
        return config.is_enabled() and config.flag(self.setting, True)

    def info(self, can_run: bool) -> dict[str, Any]:
        """What the user interface needs to know about the feature."""
        return {
            'key': self.key,
            'title': self.title,
            'description': self.description,
            'action': self.action,
            'view': self.view,
            'model_type': self.model_type,
            'can_run': can_run,
        }


def registry() -> dict[str, Feature]:
    """All features by key, in display order. Imported lazily to keep start-up light."""
    from . import (
        part_alternatives,
        part_category,
        part_description,
        part_duplicates,
        part_parameters,
        part_search,
    )

    modules = (
        part_description,
        part_category,
        part_parameters,
        part_duplicates,
        part_alternatives,
        part_search,
    )
    return {module.FEATURE.key: module.FEATURE for module in modules}


def get(key: str) -> Feature | None:
    """One feature, or ``None`` for an unknown key."""
    return registry().get(key)
