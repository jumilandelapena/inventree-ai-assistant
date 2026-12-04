"""Django admin for the plugin's tables (read-only records of what happened)."""

from django.contrib import admin

from .models import AIJob, AIProposal, AIUsageLog


class ReadOnlyAdmin(admin.ModelAdmin):
    """These rows are history: they can be looked at and deleted, not edited."""

    def has_add_permission(self, request):
        """No manual rows."""
        return False

    def has_change_permission(self, request, obj=None):
        """No edits."""
        return False


@admin.register(AIJob)
class AIJobAdmin(ReadOnlyAdmin):
    """Background jobs."""

    list_display = (
        'pk',
        'feature',
        'status',
        'model_type',
        'model_id',
        'user',
        'backend',
        'created',
    )
    list_filter = ('status', 'feature', 'backend')


@admin.register(AIProposal)
class AIProposalAdmin(ReadOnlyAdmin):
    """Suggested changes."""

    list_display = (
        'pk',
        'kind',
        'model_type',
        'model_id',
        'status',
        'created_by',
        'decided_by',
        'created',
    )
    list_filter = ('status', 'kind', 'feature')


@admin.register(AIUsageLog)
class AIUsageLogAdmin(ReadOnlyAdmin):
    """Token usage and cost."""

    list_display = (
        'created',
        'feature',
        'backend',
        'llm_model',
        'input_tokens',
        'output_tokens',
        'cost_usd',
        'user',
    )
    list_filter = ('feature', 'backend', 'llm_model')
