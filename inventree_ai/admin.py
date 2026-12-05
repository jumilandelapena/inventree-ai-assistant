"""Django admin for the plugin's tables (read-only records of what happened)."""

from django.contrib import admin

from .models import (
    AIChatMessage,
    AIChatSession,
    AIDocument,
    AIEmbedding,
    AIJob,
    AIProposal,
    AIUsageLog,
)


def register(model):
    """Register an admin class for a model, replacing an earlier registration.

    InvenTree reloads this module when plugins are reloaded and one of the
    plugin's models has no admin class yet. Plain ``admin.register`` would then
    fail for the models that already have one.
    """

    def wrap(admin_class):
        if admin.site.is_registered(model):
            admin.site.unregister(model)
        admin.site.register(model, admin_class)
        return admin_class

    return wrap


class ReadOnlyAdmin(admin.ModelAdmin):
    """These rows are history: they can be looked at and deleted, not edited."""

    def has_add_permission(self, request):
        """No manual rows."""
        return False

    def has_change_permission(self, request, obj=None):
        """No edits."""
        return False


@register(AIJob)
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


@register(AIProposal)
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


@register(AIUsageLog)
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


@register(AIEmbedding)
class AIEmbeddingAdmin(ReadOnlyAdmin):
    """Search vectors. Deleting them is safe: they are rebuilt on the next search."""

    list_display = ('pk', 'model_type', 'model_id', 'updated')
    list_filter = ('model_type',)


@register(AIDocument)
class AIDocumentAdmin(ReadOnlyAdmin):
    """Uploaded files waiting to be read. Deleting a row deletes its file."""

    list_display = ('pk', 'kind', 'name', 'size', 'user', 'created')
    list_filter = ('kind',)


@register(AIChatSession)
class AIChatSessionAdmin(ReadOnlyAdmin):
    """Conversations with the assistant. What was said is not shown here."""

    list_display = ('pk', 'user', 'created', 'updated')
    exclude = ('title',)


@register(AIChatMessage)
class AIChatMessageAdmin(ReadOnlyAdmin):
    """Messages of conversations: who, when and with which backend, not what."""

    list_display = ('pk', 'session', 'role', 'backend', 'stopped', 'created')
    list_filter = ('role', 'backend', 'stopped')
    exclude = ('text', 'steps')
