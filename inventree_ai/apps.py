"""Django app config for the InvenTree AI Assistant plugin."""

from django.apps import AppConfig


class InvenTreeAIConfig(AppConfig):
    """App config. The plugin's own tables live in this app."""

    name = 'inventree_ai'
    verbose_name = 'InvenTree AI Assistant'
    default_auto_field = 'django.db.models.BigAutoField'
