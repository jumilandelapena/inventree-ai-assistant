"""The plugin class: settings, API routes and the hooks into InvenTree's UI."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from plugin import InvenTreePlugin
from plugin.mixins import AppMixin, ScheduleMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin

from . import PLUGIN_VERSION
from .llm import gateway, pricing


def validate_price_table(value: Any) -> None:
    """Setting validator: the price table must be empty or valid JSON."""
    try:
        pricing.parse_price_table(str(value or ''))
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


class InvenTreeAI(
    AppMixin, ScheduleMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin, InvenTreePlugin
):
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

    # Run by InvenTree's background worker. It needs the global setting "Enable
    # schedule integration" to be on.
    SCHEDULED_TASKS = {
        'weekly_digest': {'func': 'inventree_ai.notify.send_weekly_digest', 'schedule': 'W'},
    }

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
        'FEATURE_PART_DATASHEET': {
            'name': 'Feature: data sheet reader',
            'description': 'Read parameter values from a PDF attached to a part.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_PART_PHOTO': {
            'name': 'Feature: find a part by photo',
            'description': 'Read a label in a photo and look the part up, on the AI Search page.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_BOM_IMPORT': {
            'name': 'Feature: BOM import',
            'description': 'Match the columns of a parts list for the import of a BOM.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_QUESTIONS': {
            'name': 'Feature: questions',
            'description': 'Ask about parts, stock and orders in plain words, on the AI Ask page.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_REPORTS': {
            'name': 'Feature: reports',
            'description': 'Ask for a figure or a breakdown and get a chart, on the AI Ask page.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_REORDER': {
            'name': 'Feature: what to order',
            'description': (
                'Parts that will run short, with a suggested purchase order per '
                'supplier, on the AI Advisor page.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_BUILD_RISK': {
            'name': 'Feature: build orders at risk',
            'description': (
                'Build orders that cannot be finished and what holds them up, on the '
                'AI Advisor page and on each build order.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_ANOMALIES': {
            'name': 'Feature: stock that does not add up',
            'description': (
                'Counts and removals that do not fit the history of their part, on the '
                'AI Advisor page.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_BOM_CHECK': {
            'name': 'Feature: BOM check',
            'description': 'Look for mistakes in the bill of materials of an assembly.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_LOCATION': {
            'name': 'Feature: storage location',
            'description': 'Suggest where new stock of a part should be put by default.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_SUPPLIER_QUOTE': {
            'name': 'Feature: quote to purchase order',
            'description': (
                'Read a quote on the page of a supplier and suggest a draft purchase order.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_CUSTOMER_ORDER': {
            'name': 'Feature: message to sales order',
            'description': (
                'Read an order a customer sent, on the page of the customer, and suggest '
                'a draft sales order.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_ORDER_STATUS': {
            'name': 'Feature: where an order stands',
            'description': (
                'Explain where a purchase order, a sales order or a return order stands.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_RETURN_TRIAGE': {
            'name': 'Feature: sort the returns',
            'description': 'Suggest what to do with each item on a return order.',
            'validator': bool,
            'default': True,
        },
        'FEATURE_RECEIVE': {
            'name': 'Feature: receive from a packing slip',
            'description': (
                'Read the packing slip of a delivery on a placed purchase order and '
                'suggest which lines to receive.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_BUILD_CHECKLIST': {
            'name': 'Feature: build checklist',
            'description': (
                'Show what is left to do before a build order can be completed, on the build order.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_HISTORY': {
            'name': 'Feature: history in words',
            'description': (
                'Tell the history of a part, a stock item, an order or a build order '
                'from its audit log.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_DIGEST': {
            'name': 'Feature: this week',
            'description': (
                'What is late, what is due and what waits for a decision, on the AI Advisor page.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_TEMPLATE_DRAFT': {
            'name': 'Feature: draft a template',
            'description': (
                'Draft a label or report template from a request, in the template '
                'editor. Staff only. The draft is checked, and you save it yourself.'
            ),
            'validator': bool,
            'default': True,
        },
        'FEATURE_CHAT': {
            'name': 'Feature: chat',
            'description': (
                'A conversation with the assistant on the AI Chat page. It looks things '
                'up with the rights of the person who asks.'
            ),
            'validator': bool,
            'default': True,
        },
        'CHAT_PROPOSALS': {
            'name': 'Chat: prepare suggestions',
            'description': (
                'Let the assistant prepare changes in a conversation, such as a draft '
                'purchase order. A person still approves each one. Off: it only answers.'
            ),
            'validator': bool,
            'default': True,
        },
        'CHAT_KEEP_DAYS': {
            'name': 'Chat: days to keep a conversation',
            'description': (
                'A conversation nobody wrote in for this many days is deleted. 0 keeps '
                'conversations until their owner deletes them.'
            ),
            'validator': int,
            'default': 30,
        },
        'DIGEST_GROUP': {
            'name': 'This week: group to notify',
            'description': (
                'Name of the user group that gets a notification with the digest once '
                'a week. Empty means nobody. No model is called for it.'
            ),
            'default': '',
        },
        'ADVICE_WINDOW_DAYS': {
            'name': 'Advice: days of use to look at',
            'description': 'The reorder advice works out the use per day over this many days.',
            'units': 'days',
            'validator': [int, MinValueValidator(7)],
            'default': 90,
        },
        'ADVICE_LEAD_DAYS': {
            'name': 'Advice: default delivery time',
            'description': (
                'Used for a supplier with fewer than two completed purchase orders to '
                'learn the delivery time from.'
            ),
            'units': 'days',
            'validator': [int, MinValueValidator(1)],
            'default': 14,
        },
        'ADVICE_SAFETY_DAYS': {
            'name': 'Advice: reserve',
            'description': (
                'Days of use kept as a reserve when a part has no minimum stock, or a smaller one.'
            ),
            'units': 'days',
            'validator': [int, MinValueValidator(0)],
            'default': 7,
        },
        'ADVICE_COVER_DAYS': {
            'name': 'Advice: how long an order should last',
            'description': 'A suggested order covers the delivery time plus this many days.',
            'units': 'days',
            'validator': [int, MinValueValidator(1)],
            'default': 30,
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
        if any(feature.applies for feature in available):
            # Some features only make sense for some records (a BOM import
            # needs an assembly), so the record itself has to be looked at.
            instance = model.objects.filter(pk=(context or {}).get('target_id') or 0).first()
            available = [feature for feature in available if feature.suits(instance)]
        return [
            {
                'key': 'inventree-ai-panel',
                'title': 'AI Assistant',
                'description': 'Suggestions from the AI assistant',
                'icon': 'ti:sparkles:outline',
                'source': self.plugin_static_file('Panel.js:RenderInvenTreeAIPanel'),
                'context': {
                    'features': [
                        feature.info(feature.may_run(request.user)) for feature in available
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

    def get_ui_template_editors(self, request: Any, context: dict, **kwargs: Any) -> list[dict]:
        """Add the "Draft with AI" tab to InvenTree's editor for labels and reports."""
        from . import features

        feature = features.get('template_draft')
        kind = {'labeltemplate': 'label', 'reporttemplate': 'report'}.get(
            (context or {}).get('template_type') or ''
        )
        if not (kind and feature and feature.enabled() and feature.may_run(request.user)):
            return []
        return [
            {
                'key': 'inventree-ai-template',
                'title': 'Draft with AI',
                'description': 'Describe the template and get a draft to look at',
                'icon': 'ti:sparkles:outline',
                'source': self.plugin_static_file('TemplateEditor.js:getTemplateEditor'),
                'context': {'kind': kind, 'feature': feature.info(True)},
            }
        ]

    # The plugin's own pages: path, title, the script that draws it, and the
    # features that live on it. A page shows when one of its features is on
    # and this user may use it.
    PAGES = (
        ('search', 'AI Search', 'Search.js:RenderInvenTreeAISearch', ('part_search', 'part_photo')),
        ('ask', 'AI Ask', 'Ask.js:RenderInvenTreeAIAsk', ('stock_question', 'stock_report')),
        (
            'advisor',
            'AI Advisor',
            'Advisor.js:RenderInvenTreeAIAdvisor',
            ('ops_digest', 'reorder_advice', 'build_risk_all', 'stock_anomalies'),
        ),
        ('chat', 'AI Chat', 'Chat.js:RenderInvenTreeAIChat', ('chat',)),
    )

    def _pages(self, request: Any) -> list[tuple[str, str, str]]:
        """The pages this user gets: (path, title, script)."""
        from . import features

        shown = []
        for path, title, source, keys in self.PAGES:
            for key in keys:
                feature = features.get(key)
                if feature and feature.enabled() and feature.may_run(request.user):
                    shown.append((path, title, source))
                    break
        return shown

    def get_ui_navigation_items(self, request: Any, context: dict, **kwargs: Any) -> list[dict]:
        """Add the plugin's pages to InvenTree's navigation."""
        return [
            {
                'key': f'inventree-ai-{path}',
                'title': title,
                'icon': 'ti:sparkles:outline',
                'options': {'url': f'plugin/{self.SLUG}/{path}'},
            }
            for path, title, _source in self._pages(request)
        ]

    def get_ui_routes(self, request: Any, context: dict, **kwargs: Any) -> list[dict]:
        """The pages, at /web/plugin/inventree-ai/search, .../ask, .../advisor and .../chat."""
        return [
            {
                'key': f'inventree-ai-{path}',
                'title': title,
                'source': self.plugin_static_file(source),
                'options': {'path': path},
            }
            for path, title, source in self._pages(request)
        ]
