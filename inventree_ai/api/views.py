"""API views. Every view needs a signed-in user and checks roles itself."""

from __future__ import annotations

from typing import Any

from rest_framework import permissions, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import (
    PLUGIN_VERSION,
    compat,
    config,
    documents,
    features,
    files,
    jobs,
    proposals,
    records,
    usage,
)
from ..models import AIJob, AIProposal
from .serializers import (
    ApproveSerializer,
    JobCreateSerializer,
    JobSerializer,
    ProposalSerializer,
)


class AIView(APIView):
    """Base view: signed-in users only, and a 404 while the plugin is switched off."""

    permission_classes = [permissions.IsAuthenticated]
    needs_enabled = True

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        """Run the usual checks, then the master switch."""
        super().initial(request, *args, **kwargs)
        if self.needs_enabled and not config.is_enabled():
            raise NotFound('The AI assistant is switched off.')


class StatusView(AIView):
    """What is switched on, which backend answers, and how the budget stands."""

    needs_enabled = False

    def get(self, request: Request) -> Response:
        """Return the status the UI needs to draw itself."""
        enabled = config.is_enabled()
        gateway_config = config.gateway_config()
        data: dict[str, Any] = {
            'enabled': enabled,
            'version': PLUGIN_VERSION,
            'backend': gateway_config.resolved_backend(),
            'model': gateway_config.model,
            'features': [
                {
                    **feature.info(
                        compat.user_can(
                            request.user,
                            records.model_class(feature.access_model),
                            feature.permission,
                        )
                    ),
                    'enabled': feature.enabled(),
                }
                for feature in features.registry().values()
            ],
        }
        if enabled:
            pending = AIProposal.objects.filter(status=AIProposal.Status.PENDING)
            data['pending_proposals'] = sum(
                1 for proposal in pending[:500] if proposals.can_decide(request.user, proposal)
            )
            data['budget_reached'] = jobs.uses_paid_backend() and usage.budget_reached()
        return Response(data)


class JobListView(AIView):
    """Start a job."""

    def post(self, request: Request) -> Response:
        """Queue one run of a feature, on a record or (for a page feature) on its own."""
        serializer = JobCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = jobs.start(
            serializer.validated_data['feature'],
            request.user,
            serializer.validated_data['model_id'],
            serializer.validated_data['params'],
        )
        return Response(
            JobSerializer(job, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class UploadView(AIView):
    """Take a file for a feature that reads one: a photo or a spreadsheet."""

    parser_classes = [MultiPartParser]

    def post(self, request: Request) -> Response:
        """Check the file and store it. The answer holds the id a job is started with."""
        feature = jobs.get_enabled_feature(str(request.data.get('feature') or ''))
        if not feature.upload:
            raise ValidationError({'feature': 'This feature does not take a file.'})
        if not compat.user_can(
            request.user, records.model_class(feature.access_model), feature.permission
        ):
            raise PermissionDenied('You do not have permission to use this.')
        upload = request.FILES.get('file')
        if upload is None:
            raise ValidationError({'file': 'Choose a file.'})
        limit = documents.LIMITS[feature.upload]
        if upload.size > limit:
            # Refused before a single byte is read into memory.
            raise ValidationError(
                {
                    'file': (
                        f'The file is {files.megabytes(upload.size)}. The limit is '
                        f'{files.megabytes(limit)}.'
                    )
                }
            )
        try:
            document = documents.accept(feature.upload, upload.name, upload.read(), request.user)
        except files.FileProblem as exc:
            raise ValidationError({'file': exc.message}) from exc
        return Response(
            {
                'pk': document.pk,
                'kind': document.kind,
                'name': document.name,
                'size': document.size,
            },
            status=status.HTTP_201_CREATED,
        )


class JobDetailView(AIView):
    """Poll a job."""

    def get(self, request: Request, pk: int) -> Response:
        """Return the job. Only its owner and staff may see it."""
        job = AIJob.objects.filter(pk=pk).first()
        if job is None or not (request.user.is_staff or job.user_id == request.user.pk):
            raise NotFound('No such job.')
        job = jobs.expire_if_stale(job)
        return Response(JobSerializer(job, context={'request': request}).data)


class ProposalListView(AIView):
    """List proposals, newest first."""

    def get(self, request: Request) -> Response:
        """Filter by ``model_type``, ``model_id`` and ``status``."""
        model_type = request.query_params.get('model_type', '')
        if not model_type:
            raise NotFound('Give a model_type.')
        if not compat.user_can(request.user, records.model_class(model_type), 'view'):
            raise PermissionDenied('You do not have permission to view these records.')
        found = AIProposal.objects.filter(model_type=model_type)
        if model_id := request.query_params.get('model_id'):
            found = found.filter(model_id=model_id)
        if wanted := request.query_params.get('status'):
            found = found.filter(status=wanted)
        found = found.select_related('created_by', 'decided_by')[:50]
        return Response(ProposalSerializer(found, many=True, context={'request': request}).data)


class ProposalApproveView(AIView):
    """Approve a proposal: the change is written as the requesting user."""

    def post(self, request: Request, pk: int) -> Response:
        """Apply the (possibly edited) values and close the proposal."""
        serializer = ApproveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        proposal = proposals.approve(
            pk, request, serializer.validated_data['values'], serializer.validated_data['skip']
        )
        code = (
            status.HTTP_409_CONFLICT
            if proposal.status == AIProposal.Status.FAILED
            else status.HTTP_200_OK
        )
        return Response(ProposalSerializer(proposal, context={'request': request}).data, code)


class ProposalRejectView(AIView):
    """Reject a proposal: nothing is written."""

    def post(self, request: Request, pk: int) -> Response:
        """Close the proposal without changing the record."""
        proposal = proposals.reject(pk, request)
        return Response(ProposalSerializer(proposal, context={'request': request}).data)


class UsageView(AIView):
    """Calls, tokens and cost of the current month. Staff only."""

    def get(self, request: Request) -> Response:
        """Return totals and a per-feature breakdown."""
        if not request.user.is_staff:
            raise PermissionDenied('Only staff can see usage and cost.')
        return Response(usage.summary())
