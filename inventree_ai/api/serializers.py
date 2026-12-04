"""Serializers for the plugin's API."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from ..models import AIJob, AIProposal


def _username(user: Any) -> str | None:
    return user.username if user else None


class ProposalSerializer(serializers.ModelSerializer):
    """A suggested change and its state."""

    created_by = serializers.SerializerMethodField()
    decided_by = serializers.SerializerMethodField()
    can_decide = serializers.SerializerMethodField()

    class Meta:
        """Serializer options."""

        model = AIProposal
        fields = [
            'pk',
            'job',
            'feature',
            'kind',
            'title',
            'summary',
            'confidence',
            'model_type',
            'model_id',
            'payload',
            'current',
            'applied',
            'status',
            'error',
            'created',
            'created_by',
            'decided',
            'decided_by',
            'can_decide',
        ]
        read_only_fields = fields

    def get_created_by(self, proposal: AIProposal) -> str | None:
        """Username of the person who asked for the suggestion."""
        return _username(proposal.created_by)

    def get_decided_by(self, proposal: AIProposal) -> str | None:
        """Username of the person who approved or rejected it."""
        return _username(proposal.decided_by)

    def get_can_decide(self, proposal: AIProposal) -> bool:
        """May the requesting user approve or reject this proposal?"""
        from .. import proposals

        request = self.context.get('request')
        if request is None or proposal.status != AIProposal.Status.PENDING:
            return False
        return proposals.can_decide(request.user, proposal)


class JobSerializer(serializers.ModelSerializer):
    """A background job, with the proposals it produced."""

    proposals = ProposalSerializer(many=True, read_only=True)
    user = serializers.SerializerMethodField()

    class Meta:
        """Serializer options."""

        model = AIJob
        fields = [
            'pk',
            'feature',
            'status',
            'model_type',
            'model_id',
            'result',
            'error_code',
            'error',
            'backend',
            'llm_model',
            'created',
            'started',
            'finished',
            'user',
            'proposals',
        ]
        read_only_fields = fields

    def get_user(self, job: AIJob) -> str | None:
        """Username of the person who started the job."""
        return _username(job.user)


class JobCreateSerializer(serializers.Serializer):
    """Input for starting a job."""

    feature = serializers.CharField(max_length=64)
    model_id = serializers.IntegerField(min_value=1)
    params = serializers.DictField(required=False, default=dict)


class ApproveSerializer(serializers.Serializer):
    """Input for approving a proposal. ``payload`` holds the person's edits."""

    payload = serializers.DictField(required=False, allow_null=True, default=None)
