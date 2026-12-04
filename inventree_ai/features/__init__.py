"""The features of the plugin, one module each.

A feature says which record it works on, which permission the user needs,
how to collect the facts for the model (``build``) and what to do with the
answer (``finish``). The job runner in :mod:`inventree_ai.jobs` does the rest.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .. import config
from ..llm import gateway


@dataclass(frozen=True)
class Feature:
    """One AI feature."""

    key: str
    title: str
    description: str
    # Plugin setting that switches this feature on or off.
    setting: str
    # Record type the feature runs on, and the permission needed to run it.
    model_type: str
    permission: str
    # (record, params) -> the request for the model.
    build: Callable[[Any, dict[str, Any]], gateway.Request]
    # (job, record, result) -> the JSON result shown to the user.
    finish: Callable[[Any, Any, gateway.Result], dict[str, Any]]

    def enabled(self) -> bool:
        """On when both the master switch and the feature's own switch are on."""
        return config.is_enabled() and config.flag(self.setting, True)


def registry() -> dict[str, Feature]:
    """All features by key. Imported lazily to keep Django start-up light."""
    from . import part_description

    return {feature.key: feature for feature in (part_description.FEATURE,)}


def get(key: str) -> Feature | None:
    """One feature, or ``None`` for an unknown key."""
    return registry().get(key)
