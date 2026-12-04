"""Run model calls in the background.

InvenTree's web client gives up on a request after five seconds, and a model
call can take longer. So the API only creates an :class:`AIJob` row and hands
:func:`run_job` to the background worker. The UI polls the job until it is
done. If no worker is running, the task runs in-process and the job is already
finished when the API answers.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from . import compat, config, features, files, records, usage
from .llm import gateway
from .models import AIJob
from .proposals import Conflict

logger = logging.getLogger('inventree')

# Seconds the worker may spend on one job. INVENTREE_BACKGROUND_TIMEOUT has to
# allow it (InvenTree clamps the value otherwise).
JOB_TIMEOUT = 240
# A job still unfinished this long after it was created is reported as failed.
STALE_AFTER = timedelta(seconds=JOB_TIMEOUT + 120)

RUN_JOB = 'inventree_ai.jobs.run_job'
Status = AIJob.Status


class BudgetReached(Conflict):
    """The spending cap of the current month is used up."""

    default_code = 'budget_reached'
    default_detail = (
        'The monthly AI budget has been reached. An administrator can raise it '
        'in the plugin settings.'
    )


def get_enabled_feature(key: str) -> features.Feature:
    """The feature, or a 404 when it is unknown or switched off."""
    feature = features.get(key)
    if feature is None or not feature.enabled():
        raise NotFound('This AI feature is not available.')
    return feature


def uses_paid_backend() -> bool:
    """True when calls go to the Claude API and so cost money."""
    return config.gateway_config().resolved_backend() != gateway.BACKEND_MOCK


@dataclass
class Run:
    """What a feature gets when its job runs."""

    job: AIJob
    # The record the job is about, or ``None`` for a page feature.
    instance: Any
    params: dict[str, Any] = field(default_factory=dict)
    # Filled in by :meth:`ask`.
    backend: str = ''
    llm_model: str = ''

    def ask(
        self, task: str, facts: dict[str, Any], files: tuple[gateway.FilePart, ...] = ()
    ) -> gateway.Result:
        """Make one model call: check the budget, call, and log tokens and cost.

        A feature may call this more than once, or not at all when the data
        already answers the question. ``files`` are PDFs or pictures for the
        model to read.
        """
        request = gateway.Request(
            task=task,
            facts=facts,
            instruction=f'Write in this language: {config.output_language()}.',
            files=tuple(files),
        )
        if not self.job.input_hash:
            self.job.input_hash = request.input_hash()
        if uses_paid_backend() and usage.budget_reached():
            raise BudgetReached()
        try:
            result = gateway.run(request, config.gateway_config())
        except gateway.GatewayError as exc:
            # A refused or cut-off answer is still billed.
            if exc.usage is not None:
                _record(self.job, exc.backend, exc.model, exc.usage, exc.request_id, exc.code)
            raise
        _record(self.job, result.backend, result.model, result.usage, result.request_id)
        self.backend, self.llm_model = result.backend, result.model
        return result


def start(
    feature_key: str, user: Any, model_id: Any = None, params: dict[str, Any] | None = None
) -> AIJob:
    """Check that the user may run the feature, then queue a job."""
    feature = get_enabled_feature(feature_key)
    instance = None
    if feature.model_type:
        if not model_id:
            raise ValidationError({'model_id': 'This feature runs on a record. Give its id.'})
        instance = records.get_instance(feature.model_type, model_id)
    if not compat.user_can(user, records.model_class(feature.access_model), feature.permission):
        raise PermissionDenied('You do not have permission to run this.')
    if not feature.suits(instance):
        raise ValidationError({'model_id': 'This feature does not apply to this record.'})
    cleaned = feature.clean_params(params or {}, user, instance) if feature.clean_params else {}
    if uses_paid_backend() and usage.budget_reached():
        raise BudgetReached()

    job = AIJob.objects.create(
        feature=feature.key,
        user=user,
        model_type=feature.model_type,
        model_id=instance.pk if instance is not None else None,
        params=cleaned,
    )
    if compat.offload(RUN_JOB, job.pk, timeout=JOB_TIMEOUT) is False:
        job.mark_error('queue', 'The background task could not be started.')
    job.refresh_from_db()
    return job


def run_job(job_id: int) -> None:
    """Do the work of one job. Called by the background worker."""
    # Claim the job in one UPDATE so that it can never run twice.
    claimed = AIJob.objects.filter(pk=job_id, status=Status.QUEUED).update(
        status=Status.RUNNING, started=timezone.now()
    )
    if not claimed:
        return
    job = AIJob.objects.get(pk=job_id)
    try:
        feature = get_enabled_feature(job.feature)
        instance = None
        if feature.model_type:
            instance = records.get_instance(job.model_type, job.model_id)
        run = Run(job=job, instance=instance, params=job.params or {})
        outcome = feature.run(run)
        job.mark_done(outcome, run.backend, run.llm_model)
    except (gateway.GatewayError, features.FeatureError) as exc:
        job.mark_error(exc.code, exc.message)
    except files.FileProblem as exc:
        job.mark_error('file', exc.message)
    except (NotFound, Conflict) as exc:
        job.mark_error(exc.default_code, str(exc.detail))
    except Exception:
        # A failed job must never take the worker or InvenTree down with it.
        logger.exception('inventree-ai: job %s failed', job_id)
        job.mark_error('internal', 'Something went wrong. The server log has the details.')


def _record(
    job: AIJob,
    backend: str,
    llm_model: str,
    used: gateway.Usage,
    request_id: str,
    outcome: str = 'ok',
) -> None:
    usage.record(
        job=job,
        feature=job.feature,
        user=job.user,
        backend=backend,
        llm_model=llm_model,
        usage=used,
        request_id=request_id,
        outcome=outcome,
    )


def expire_if_stale(job: AIJob) -> AIJob:
    """Report a job as failed when its worker has clearly gone away."""
    if not job.is_finished and timezone.now() - job.created > STALE_AFTER:
        job.mark_error('timeout', 'The job did not finish in time. Please try again.')
    return job
