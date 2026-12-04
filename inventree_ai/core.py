"""The plugin class: settings, API routes and the hooks into InvenTree's UI."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from plugin import InvenTreePlugin
from plugin.mixins import AppMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin

from . import PLUGIN_VERSION
from .llm import gateway, pricing


def validate_price_table(value: Any) -> None:
    """Setting validator: the price table must be empty or valid JSON."""
    try:
        pricing.parse_price_table(str(value or ''))
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


class InvenTreeAI(AppMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin, InvenTreePlugin):
    """AI assistant for InvenTree, built on the Claude API."""

    TITLE = 'InvenTree AI Assistant'
    NAME = 'InvenTreeAI'
    SLUG = 'inventree-ai'
    DESCRIPTION = (
        'AI assistant built on the Claude API. It suggests, a person approves: '
        'nothing is changed without a click.'
    )
    VERSION = PLUGIN_VERSION

    AUTHOR = 'Jumilan de la Pena'
    WEBSITE = 'https://github.com/jumilandelapena/inventree-ai-assistant'
    LICENSE = 'MIT'

    MIN_VERSION = '1.7.0'

    # Extra content on the plugin's page in the Admin Center (status and usage).
    ADMIN_SOURCE = 'Settings.js:RenderPluginSettings'

    SETTINGS = {
        'AI_ENABLED': {
            'name': 'Enable the AI assistant',
            'description': 'Master switch. Off hides every AI feature and stops all model calls.',
            'validator': bool,
            'default': True,
        },
        'BACKEND': {
            'name': 'Backend',
            'description': (
                'Automatic uses the Claude API when a key is set and the built-in '
                'mock otherwise. The mock needs no key and costs nothing.'
            ),
            'choices': [
                (gateway.BACKEND_AUTO, 'Automatic'),
                (gateway.BACKEND_ANTHROPIC, 'Claude API'),
                (gateway.BACKEND_MOCK, 'Mock (no network)'),
            ],
            'default': gateway.BACKEND_AUTO,
        },
        'API_KEY': {
            'name': 'Claude API key',
            'description': (
                'Key from the Claude Console. Leave empty to use the '
                'ANTHROPIC_API_KEY environment variable.'
            ),
            'default': '',
            'protected': True,
        },
        'AI_MODEL': {
            'name': 'Model',
            'description': 'Claude model id used for every feature.',
            'default': gateway.DEFAULT_MODEL,
        },
        'OUTPUT_LANGUAGE': {
            'name': 'Output language',
            'description': 'Language the assistant writes its suggestions in.',
            'default': 'English',
        },
        'MONTHLY_BUDGET_USD': {
            'name': 'Monthly budget',
            'description': (
                'Model calls stop when this month reaches this amount. 0 means no limit.'
            ),
            'units': 'USD',
            'validator': [float, MinValueValidator(0)],
            'default': 0,
        },
        'PRICE_TABLE': {
            'name': 'Price table (JSON)',
            'description': (
                'Optional. Overrides the built-in prices per million tokens, for example '
                '{"claude-opus-5-5": {"input": 4, "output": 20}}.'
            ),
            'default': '',
            'validator': validate_price_table,
        },
        'FEATURE_PART_DESCRIPTION': {
            'name': 'Feature: description and keywords',
            'description': 'Suggest a description and search keywords on the part page.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_PART_CATEGORY': {
            'name': 'Feature: category',
            'description': 'Suggest the category a part belongs in.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_PART_PARAMETERS': {
            'name': 'Feature: parameters',
            'description': 'Fill in missing parameter values of a part.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_PART_DUPLICATES': {
            'name': 'Feature: duplicates',
            'description': 'Find parts that are the same item entered twice.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_PART_ALTERNATIVES': {
            'name': 'Feature: alternatives',
            'description': 'Find parts that could replace a part.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_PART_SEARCH': {
            'name': 'Feature: AI part search',
            'description': 'A page to search parts in plain words.',
            'validator': bool,
            'default': True,
        },
    }

    def setup_urls(self) -> list:
        """API routes, served under /plugin/inventree-ai/."""
        from .api.urls import urlpatterns

        return urlpatterns

    def get_ui_panels(self, request: Any, context: dict, **kwargs: Any) -> list[dict]:
        """Add the "AI Assistant" panel to pages that have an enabled feature."""
        from . import compat, features, records

        target = (context or {}).get('target_model')
        available = [
            feature
            for feature in features.registry().values()
            if feature.model_type == target and feature.enabled()
        ]
        if not available:
            return []
        model = records.model_class(target)
        if not compat.user_can(request.user, model, 'view'):
            return []
        return [
            {
                'key': 'inventree-ai-panel',
                'title': 'AI Assistant',
                'description': 'Suggestions from the AI assistant',
                'icon': 'ti:sparkles:outline',
                'source': self.plugin_static_file('Panel.js:RenderInvenTreeAIPanel'),
                'context': {
                    'features': [
                        feature.info(compat.user_can(request.user, model, feature.permission))
                        for feature in available
                    ]
                },
            }
        ]

    def get_ui_dashboard_items(self, request: Any, context: dict, **kwargs: Any) -> list[dict]:
        """Add a small status widget to the dashboard."""
        from . import config

        if not config.is_enabled():
            return []
        return [
            {
                'key': 'inventree-ai-dashboard',
                'title': 'AI Assistant',
                'description': 'Backend in use and suggestions waiting for a decision',
                'icon': 'ti:sparkles:outline',
                'source': self.plugin_static_file('Dashboard.js:RenderInvenTreeAIDashboardItem'),
                'options': {'width': 3, 'height': 2},
            }
        ]

    def _search_page(self, request: Any) -> bool:
        """Is the search page switched on, and may this user see parts?"""
        from . import compat, features, records

        feature = features.get('part_search')
        return bool(
            feature
            and feature.enabled()
            and compat.user_can(
                request.user, records.model_class(feature.access_model), feature.permission
            )
        )

    def get_ui_navigation_items(self, request: Any, context: dict, **kwargs: Any) -> list[dict]:
        """Add "AI Search" to InvenTree's navigation."""
        if not self._search_page(request):
            return []
        return [
            {
                'key': 'inventree-ai-search',
                'title': 'AI Search',
                'icon': 'ti:sparkles:outline',
                'options': {'url': f'plugin/{self.SLUG}/search'},
            }
        ]

    def get_ui_routes(self, request: Any, context: dict, **kwargs: Any) -> list[dict]:
        """The search page, at /web/plugin/inventree-ai/search."""
        if not self._search_page(request):
            return []
        return [
            {
                'key': 'inventree-ai-search',
                'title': 'AI Search',
                'source': self.plugin_static_file('Search.js:RenderInvenTreeAISearch'),
                'options': {'path': 'search'},
            }
        ]
