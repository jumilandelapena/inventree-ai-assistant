"""Feature 10: ask about the inventory in plain words and get a list.

The model never writes a query. It fills in a form (:mod:`inventree_ai.specs`
checks it, :mod:`inventree_ai.queries` runs it), and the answer shows the
form that ran next to the lines it found.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.apps import apps
from rest_framework.exceptions import ValidationError

from .. import compat, queries, specs
from . import VIEW_PAGE, Feature, FeatureError

MAX_QUESTION = 300
# Names sent with a question so that "resistors" or "Mouser" can be matched to
# a real category or company. Longer lists are cut, top of the tree first.
MAX_CATEGORIES = 80
MAX_LOCATIONS = 60
MAX_COMPANIES = 40


def clean_params(params: dict[str, Any], user: Any = None, instance: Any = None) -> dict[str, Any]:
    """The question, trimmed. It must say something and fit in a few lines."""
    question = ' '.join(str(params.get('question') or '').split())
    if len(question) < 3:
        raise ValidationError({'question': 'Type a question.'})
    if len(question) > MAX_QUESTION:
        raise ValidationError({'question': f'At most {MAX_QUESTION} characters.'})
    return {'question': question}


def may_ask(user: Any) -> bool:
    """A person may ask when there is at least one kind of record they may view."""
    return bool(queries.allowed(user))


def _names(user: Any, app: str, model_name: str, limit: int, **only: Any) -> list[str]:
    """Names of categories, locations or companies this user may see."""
    model = apps.get_model(app, model_name)
    if not compat.user_can(user, model, 'view'):
        return []
    found = model.objects.filter(**only)
    if hasattr(model, 'pathstring'):
        return list(
            found.order_by('level', 'pathstring').values_list('pathstring', flat=True)[:limit]
        )
    return list(found.order_by('name').values_list('name', flat=True)[:limit])


def question_facts(user: Any, question: str, on: date, may_see: list[str]) -> dict[str, Any]:
    """What the model is told with a question.

    Only names go out, never stock numbers or prices, and only names of
    records this person may view.
    """
    facts: dict[str, Any] = {
        'question': question,
        'today': on.isoformat(),
        'may_see': may_see,
    }
    if 'part' in may_see or 'stock' in may_see:
        facts['categories'] = _names(user, 'part', 'PartCategory', MAX_CATEGORIES)
    if 'stock' in may_see:
        facts['locations'] = _names(user, 'stock', 'StockLocation', MAX_LOCATIONS)
    if 'stock' in may_see or 'purchase_order' in may_see:
        facts['suppliers'] = _names(user, 'company', 'Company', MAX_COMPANIES, is_supplier=True)
    if 'sales_order' in may_see:
        facts['customers'] = _names(user, 'company', 'Company', MAX_COMPANIES, is_customer=True)
    return {key: value for key, value in facts.items() if value not in ([], None)}


def understand(ctx: Any, task: str) -> tuple[Any, date, list[str], dict[str, Any]]:
    """Ask the model for a form. Returns its answer, today, and the start of the outcome."""
    user = ctx.job.user
    may_see = queries.allowed(user)
    if not may_see:
        raise FeatureError('forbidden', 'You do not have permission to view any of these records.')
    question = ctx.params['question']
    on = queries.today()
    data = ctx.ask(task, question_facts(user, question, on, may_see)).data
    outcome: dict[str, Any] = {
        'question': question,
        'answerable': bool(data.answerable and data.entity),
        'interpretation': data.interpretation,
        'reasoning': data.reasoning,
        'confidence': data.confidence,
    }
    if not outcome['answerable']:
        outcome['message'] = data.interpretation or (
            'This question cannot be answered from the records the assistant can read.'
        )
    return data, on, may_see, outcome


def refuse(outcome: dict[str, Any], message: str) -> dict[str, Any]:
    """Turn the outcome into "not answered", with the reason."""
    outcome.update(answerable=False, message=message)
    return outcome


def check_entity(entity: specs.Entity, may_see: list[str]) -> str:
    """Empty when the person may view this kind of record, else the reason."""
    if entity.key in may_see:
        return ''
    return f'This question is about {entity.label}, which you do not have permission to view.'


def run(ctx: Any) -> dict[str, Any]:
    """Turn the question into a list form, check it, run it."""
    data, on, may_see, outcome = understand(ctx, 'question_spec')
    if not outcome['answerable']:
        return outcome
    try:
        query = specs.check_query(data.model_dump(), on)
    except specs.SpecError as exc:
        return refuse(outcome, f'The question could not be turned into a search. {exc.message}')
    if blocked := check_entity(query.entity, may_see):
        return refuse(outcome, blocked)

    outcome.update(queries.run_query(query, ctx.job.user, on))
    outcome['ran'] = specs.describe_query(query)
    outcome['form'] = specs.query_form(query)
    if not outcome['rows']:
        outcome['message'] = 'Nothing matches this question.'
    return outcome


FEATURE = Feature(
    key='stock_question',
    title='Ask a question',
    description='Ask about parts, stock and orders in plain words and get a list.',
    setting='FEATURE_QUESTIONS',
    model_type='',
    access='part',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Ask',
    clean_params=clean_params,
    allowed=may_ask,
)
