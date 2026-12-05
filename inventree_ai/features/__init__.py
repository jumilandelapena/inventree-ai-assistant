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
VIEW_ADVICE = 'advice'  # findings with an explanation, nothing to approve

# What a feature needs from the person before it starts.
INPUT_NONE = ''
INPUT_ATTACHMENT = 'attachment'  # one of the files attached to the record
INPUT_UPLOAD = 'upload'  # a file picked from their computer or phone
INPUT_TEXT = 'text'  # text they paste, or (with ``accept``) a file attached to the record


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
    # Checks the request's ``params`` for this user and record. Raises a DRF
    # ValidationError.
    clean_params: Callable[[dict[str, Any], Any, Any], dict[str, Any]] | None = None
    # What the person gives before it can start: nothing, a file that is
    # attached to the record, a file they pick and upload, or text they paste.
    input: str = INPUT_NONE
    # For pasted text: what to paste, shown in the empty box.
    hint: str = ''
    # Kind of upload it takes ('photo' or 'table'), when the input is an upload.
    upload: str = ''
    # File types offered in the picker, such as '.pdf'.
    accept: str = ''
    # Says whether the feature makes sense for a record (a BOM import only
    # for an assembly). ``None`` means always.
    applies: Callable[[Any], bool] | None = None
    # For a page feature that covers several kinds of record: says whether
    # this user may use it at all. ``None`` means the usual single check.
    allowed: Callable[[Any], bool] | None = None

    @property
    def access_model(self) -> str:
        """Record type the permission check applies to."""
        return self.model_type or self.access

    def may_run(self, user: Any) -> bool:
        """May this user start the feature?"""
        if self.allowed is not None:
            return bool(self.allowed(user))
        from .. import compat, records

        return compat.user_can(user, records.model_class(self.access_model), self.permission)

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
            'input': self.input,
            'accept': self.accept,
            'hint': self.hint,
        }

    def suits(self, instance: Any) -> bool:
        """Does the feature make sense for this record?"""
        return self.applies is None or instance is None or bool(self.applies(instance))


def registry() -> dict[str, Feature]:
    """All features by key, in display order. Imported lazily to keep start-up light."""
    from . import (
        bom_check,
        build_checklist,
        build_risk,
        chat,
        customer_order,
        history,
        ops_digest,
        order_status,
        part_alternatives,
        part_bom_import,
        part_category,
        part_datasheet,
        part_description,
        part_duplicates,
        part_parameters,
        part_photo,
        part_search,
        receive_items,
        reorder_advice,
        return_triage,
        stock_anomalies,
        stock_location,
        stock_question,
        stock_report,
        supplier_quote,
        template_draft,
    )

    found = (
        part_description.FEATURE,
        part_category.FEATURE,
        part_parameters.FEATURE,
        part_datasheet.FEATURE,
        part_duplicates.FEATURE,
        part_alternatives.FEATURE,
        stock_location.FEATURE,
        part_bom_import.FEATURE,
        bom_check.FEATURE,
        part_search.FEATURE,
        part_photo.FEATURE,
        stock_question.FEATURE,
        stock_report.FEATURE,
        ops_digest.FEATURE,
        reorder_advice.FEATURE,
        build_risk.FEATURE_ALL,
        stock_anomalies.FEATURE,
        build_risk.FEATURE,
        build_checklist.FEATURE,
        supplier_quote.FEATURE,
        customer_order.FEATURE,
        *order_status.FEATURES,
        receive_items.FEATURE,
        return_triage.FEATURE,
        *history.FEATURES,
        template_draft.FEATURE,
        chat.FEATURE,
    )
    return {feature.key: feature for feature in found}


def get(key: str) -> Feature | None:
    """One feature, or ``None`` for an unknown key."""
    return registry().get(key)
