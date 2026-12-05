"""Database tables owned by the plugin.

None of these tables has a foreign key to an InvenTree table. A record is
referenced by ``model_type`` (such as ``part``) and ``model_id`` instead, so
the plugin can be installed, disabled and removed without touching InvenTree's
own schema. The only foreign keys go to the user table and between the
plugin's own tables.
"""

from __future__ import annotations

import contextlib
import uuid
from typing import Any

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

APP_LABEL = 'inventree_ai'


def _user_fk(**kwargs: Any) -> models.ForeignKey:
    return models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        **kwargs,
    )


class PluginModel(models.Model):
    """Base class for the plugin's tables."""

    class Meta:
        """Abstract base."""

        abstract = True

    # Declared here so the key type never depends on a project-wide default.
    id = models.BigAutoField(primary_key=True)

    @classmethod
    def check_user_permission(cls, user: Any, permission: str) -> bool:
        """Permission hook that InvenTree calls for tables defined by plugins.

        Without it InvenTree denies everything. Rows are reached through the
        plugin's own API, which applies the real per-record rules, so this
        only opens reading to signed-in users and everything else to staff.
        """
        if not user or not user.is_active:
            return False
        return bool(user.is_staff or permission == 'view')


class AIJob(PluginModel):
    """One model call, run by the background worker and polled by the UI."""

    class Status(models.TextChoices):
        """Life cycle of a job."""

        QUEUED = 'queued', _('Queued')
        RUNNING = 'running', _('Running')
        DONE = 'done', _('Done')
        ERROR = 'error', _('Error')

    class Meta:
        """Model options."""

        app_label = APP_LABEL
        verbose_name = _('AI job')
        verbose_name_plural = _('AI jobs')
        ordering = ['-created']
        indexes = [models.Index(fields=['model_type', 'model_id'])]

    feature = models.CharField(max_length=64, verbose_name=_('Feature'))
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True
    )
    user = _user_fk(verbose_name=_('Started by'))
    model_type = models.CharField(max_length=64, blank=True)
    model_id = models.PositiveIntegerField(null=True, blank=True)
    params = models.JSONField(default=dict, blank=True)
    input_hash = models.CharField(max_length=64, blank=True)
    result = models.JSONField(null=True, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    error = models.TextField(blank=True)
    backend = models.CharField(max_length=20, blank=True)
    llm_model = models.CharField(max_length=100, blank=True, verbose_name=_('Model'))
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        """Short label for the admin."""
        return f'{self.feature} #{self.pk} ({self.status})'

    @property
    def is_finished(self) -> bool:
        """True once the job has a result or an error."""
        return self.status in (self.Status.DONE, self.Status.ERROR)

    def mark_done(self, result: dict[str, Any], backend: str, llm_model: str) -> None:
        """Store the result and close the job."""
        self.status = self.Status.DONE
        self.result = result
        self.backend = backend
        self.llm_model = llm_model
        self.finished = timezone.now()
        self.save()

    def mark_error(self, code: str, message: str) -> None:
        """Store the error and close the job."""
        self.status = self.Status.ERROR
        self.error_code = code
        self.error = message
        self.finished = timezone.now()
        self.save()


class AIUsageLog(PluginModel):
    """Tokens and cost of one model call."""

    class Meta:
        """Model options."""

        app_label = APP_LABEL
        verbose_name = _('AI usage record')
        verbose_name_plural = _('AI usage records')
        ordering = ['-created']

    job = models.ForeignKey(
        AIJob, null=True, blank=True, on_delete=models.SET_NULL, related_name='usage'
    )
    feature = models.CharField(max_length=64)
    user = _user_fk()
    backend = models.CharField(max_length=20)
    llm_model = models.CharField(max_length=100, verbose_name=_('Model'))
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cache_write_tokens = models.PositiveIntegerField(default=0)
    cache_read_tokens = models.PositiveIntegerField(default=0)
    # Null when the model has no entry in the price table.
    cost_usd = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    request_id = models.CharField(max_length=100, blank=True)
    outcome = models.CharField(max_length=40, default='ok')
    created = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self) -> str:
        """Short label for the admin."""
        return f'{self.feature} {self.llm_model} {self.created:%Y-%m-%d %H:%M}'


class AIProposal(PluginModel):
    """A change the AI suggests. Nothing is written until a person approves it."""

    class Status(models.TextChoices):
        """Life cycle of a proposal."""

        PENDING = 'pending', _('Pending')
        APPROVED = 'approved', _('Approved')
        REJECTED = 'rejected', _('Rejected')
        # Replaced by a newer suggestion for the same record before anyone decided.
        SUPERSEDED = 'superseded', _('Superseded')
        FAILED = 'failed', _('Failed')

    class Meta:
        """Model options."""

        app_label = APP_LABEL
        verbose_name = _('AI proposal')
        verbose_name_plural = _('AI proposals')
        ordering = ['-created']
        indexes = [models.Index(fields=['model_type', 'model_id', 'status'])]

    job = models.ForeignKey(
        AIJob, null=True, blank=True, on_delete=models.SET_NULL, related_name='proposals'
    )
    feature = models.CharField(max_length=64)
    # What kind of change this is, such as "part.update". See proposals.KINDS.
    kind = models.CharField(max_length=64)
    title = models.CharField(max_length=200)
    summary = models.TextField(blank=True)
    confidence = models.CharField(max_length=10, blank=True)
    model_type = models.CharField(max_length=64)
    model_id = models.PositiveIntegerField()
    # Tells apart several proposals of one kind for one record (for example
    # one "link to part X" per X). A new proposal only replaces an undecided
    # older one in the same slot.
    slot = models.CharField(max_length=64, blank=True)
    # The suggested values, and the values the record had when it was suggested.
    payload = models.JSONField(default=dict)
    current = models.JSONField(default=dict, blank=True)
    # The values actually written on approval (the person may edit them first).
    applied = models.JSONField(null=True, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    error = models.TextField(blank=True)
    created_by = _user_fk(verbose_name=_('Requested by'))
    decided_by = _user_fk(verbose_name=_('Decided by'))
    created = models.DateTimeField(auto_now_add=True)
    decided = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        """Short label for the admin."""
        return f'{self.kind} {self.model_type} {self.model_id} ({self.status})'


class AIEmbedding(PluginModel):
    """The search vector of one record. See :mod:`inventree_ai.embeddings`."""

    class Meta:
        """Model options."""

        app_label = APP_LABEL
        verbose_name = _('AI search vector')
        verbose_name_plural = _('AI search vectors')
        constraints = [
            models.UniqueConstraint(
                fields=['model_type', 'model_id'], name='inventree_ai_embedding_record'
            )
        ]

    model_type = models.CharField(max_length=64)
    model_id = models.PositiveIntegerField()
    # Hash of the text the vector was built from, to skip unchanged records.
    text_hash = models.CharField(max_length=64)
    # Sparse vector as [[bucket, weight], ...].
    vector = models.JSONField(default=list)
    updated = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        """Short label for the admin."""
        return f'{self.model_type} {self.model_id}'


class AIChatSession(PluginModel):
    """One conversation of one person with the assistant.

    A conversation belongs to the person who started it. Nobody else is shown
    it by the plugin, and it goes when that person's account goes.
    """

    class Meta:
        """Model options."""

        app_label = APP_LABEL
        verbose_name = _('AI conversation')
        verbose_name_plural = _('AI conversations')
        ordering = ['-updated']

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='+',
        verbose_name=_('Owner'),
    )
    # The start of the first message, to tell conversations apart in a list.
    title = models.CharField(max_length=120, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True, db_index=True)

    def __str__(self) -> str:
        """Short label for the admin. It does not show what was said."""
        return f'Conversation #{self.pk}'

    @classmethod
    def check_user_permission(cls, user: Any, permission: str) -> bool:
        """Conversations are private: only the plugin's own API hands them out."""
        return False


class AIChatMessage(PluginModel):
    """One message of a conversation: what the person wrote, or what the assistant answered."""

    class Role(models.TextChoices):
        """Who wrote the message."""

        USER = 'user', _('Person')
        ASSISTANT = 'assistant', _('Assistant')

    class Meta:
        """Model options."""

        app_label = APP_LABEL
        verbose_name = _('AI chat message')
        verbose_name_plural = _('AI chat messages')
        ordering = ['pk']

    session = models.ForeignKey(AIChatSession, on_delete=models.CASCADE, related_name='messages')
    role = models.CharField(max_length=10, choices=Role.choices)
    text = models.TextField(blank=True)
    # What the assistant looked up for this answer, in order:
    # [{"tool": ..., "label": ..., "ok": ..., "summary": ...}, ...].
    steps = models.JSONField(default=list, blank=True)
    # Ids of the suggestions (AIProposal) it made in this answer.
    proposals = models.JSONField(default=list, blank=True)
    # Why an answer is not a full one: '' for a full answer, else a short code
    # such as "steps", "budget" or "error".
    stopped = models.CharField(max_length=20, blank=True)
    job = models.ForeignKey(
        AIJob, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    backend = models.CharField(max_length=20, blank=True)
    llm_model = models.CharField(max_length=100, blank=True, verbose_name=_('Model'))
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        """Short label for the admin. It does not show what was said."""
        return f'{self.role} message #{self.pk}'

    @classmethod
    def check_user_permission(cls, user: Any, permission: str) -> bool:
        """Messages are private: only the plugin's own API hands them out."""
        return False


def upload_path(instance: Any, filename: str) -> str:
    """Where an uploaded file is stored.

    The stored name is random. The name the person gave the file is kept in
    the row, and never becomes part of a path.
    """
    _stem, dot, ext = str(filename or '').rpartition('.')
    suffix = ext.lower() if dot and ext.isalnum() and len(ext) <= 5 else 'bin'
    return f'inventree_ai/uploads/{uuid.uuid4().hex}.{suffix}'


class AIDocument(PluginModel):
    """A file a person gave the assistant to read: a photo or a spreadsheet.

    Files that are already in InvenTree (attachments) are read where they are
    and never copied here. Rows are short-lived: a photo is deleted as soon as
    it has been read, anything else after a few days.
    """

    class Kind(models.TextChoices):
        """What the file is."""

        PHOTO = 'photo', _('Photo')
        TABLE = 'table', _('Spreadsheet')

    class Meta:
        """Model options."""

        app_label = APP_LABEL
        verbose_name = _('AI upload')
        verbose_name_plural = _('AI uploads')
        ordering = ['-created']

    kind = models.CharField(max_length=10, choices=Kind.choices)
    # The file name as the person uploaded it. Shown, never used as a path.
    name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField(default=0)
    # Hash of the file as it was uploaded (a photo is stored scaled down).
    sha256 = models.CharField(max_length=64)
    file = models.FileField(upload_to=upload_path, max_length=200)
    user = _user_fk(verbose_name=_('Uploaded by'))
    created = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self) -> str:
        """Short label for the admin."""
        return f'{self.kind} {self.name}'

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        """Delete the row and the stored file with it."""
        stored = self.file
        result = super().delete(*args, **kwargs)
        if stored:
            # A file that is already gone is fine.
            with contextlib.suppress(Exception):
                stored.delete(save=False)
        return result
