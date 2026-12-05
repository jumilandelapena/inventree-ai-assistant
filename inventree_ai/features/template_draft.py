"""Feature 24: a label or report template drafted from a request.

It lives in InvenTree's own template editor, as a tab next to the code. A
person says what the label or report should show, the model writes the
template, and :mod:`inventree_ai.templating` reads the draft before it is
shown. A draft that breaks a rule is thrown away with the reason.

The assistant never saves a template. The draft is put in the editor, and the
person saves it with InvenTree's own button, after looking at the preview.
Only staff can do that, so only staff get this feature.
"""

from __future__ import annotations

import typing
from functools import lru_cache
from types import FunctionType
from typing import Any

from django.apps import apps
from django.template import TemplateSyntaxError, engines
from rest_framework.exceptions import ValidationError

from .. import templating
from . import VIEW_PAGE, Feature, FeatureError

MAX_REQUEST = 600
# Longest template in the editor that is sent along, in characters.
MAX_CODE = 30_000


def may_draft(user: Any) -> bool:
    """Templates can only be saved by staff, so only staff may ask for one."""
    return bool(
        user and user.is_authenticated and user.is_active and (user.is_staff or user.is_superuser)
    )


def template_model(kind: str) -> Any:
    """InvenTree's model for the templates of a kind."""
    name = 'LabelTemplate' if kind == templating.LABEL else 'ReportTemplate'
    return apps.get_model('report', name)


def clean_params(params: dict[str, Any], user: Any = None, instance: Any = None) -> dict[str, Any]:
    """Which template, what is asked, and the code that is in the editor now."""
    kind = str(params.get('kind') or '')
    if kind not in templating.KINDS:
        raise ValidationError({'kind': 'Say whether it is a label or a report.'})
    try:
        pk = int(params.get('template') or 0)
    except (TypeError, ValueError):
        pk = 0
    if not template_model(kind).objects.filter(pk=pk).exists():
        raise ValidationError({'template': f'There is no {kind} template with this id.'})
    request = ' '.join(str(params.get('prompt') or '').split())
    if len(request) < 3:
        raise ValidationError({'prompt': 'Say what the template should show.'})
    if len(request) > MAX_REQUEST:
        raise ValidationError({'prompt': f'At most {MAX_REQUEST} characters.'})
    code = str(params.get('code') or '')
    if len(code) > MAX_CODE:
        raise ValidationError(
            {'code': f'The template in the editor is longer than {MAX_CODE} characters.'}
        )
    return {'kind': kind, 'template': pk, 'prompt': request, 'code': code}


def record_model(model_type: str) -> Any:
    """The kind of record a template prints, or ``None`` when InvenTree has no such type."""
    from report.helpers import report_model_from_name

    return report_model_from_name(model_type)


def provided(model: Any) -> tuple[str, ...]:
    """The names the running InvenTree says it gives a template of this record type."""
    try:
        returns = typing.get_type_hints(model.report_context).get('return')
        return tuple(sorted(typing.get_type_hints(returns))) if returns else ()
    except Exception:
        # A version that describes its context in another way: the table in
        # ``templating`` is used on its own.
        return ()


@lru_cache(maxsize=1)
def _members() -> tuple[frozenset[str], frozenset[str]]:
    """Names that are a method on some record, and names that are a field or a property."""
    methods: set[str] = set()
    readable: set[str] = set()
    for model in apps.get_models():
        for field in model._meta.get_fields():
            readable.add(field.name)
            if accessor := getattr(field, 'get_accessor_name', None):
                readable.add(accessor() or field.name)
            if attname := getattr(field, 'attname', ''):
                readable.add(attname)
        for klass in model.__mro__:
            if klass is object:
                continue
            for name, member in vars(klass).items():
                if name.startswith('_'):
                    continue
                if isinstance(member, (FunctionType, classmethod, staticmethod)):
                    methods.add(name)
                elif not callable(member) or isinstance(member, property):
                    readable.add(name)
    return frozenset(methods - readable), frozenset(readable)


def method_calls(paths: list[str]) -> list[str]:
    """Names in the draft that would run a method of a record when it is printed."""
    methods, _readable = _members()
    found = []
    for path in paths:
        for segment in path.split('.')[1:]:
            if segment in methods and segment not in templating.SAFE_CALLS:
                text = (
                    f'"{path}" would run "{segment}" on the server when the template '
                    'is printed. A draft may read fields, not call a method.'
                )
                if text not in found:
                    found.append(text)
    return found


def compiles(text: str) -> str:
    """Empty when Django can read the template, else what it says is wrong."""
    try:
        engines['django'].from_string(text)
    except TemplateSyntaxError as exc:
        return str(exc)
    return ''


def read_draft(text: str, kind: str, known: dict[str, str]) -> templating.Check:
    """All checks on a draft: the rules, the methods of records, and Django's own reading."""
    check = templating.check(text, kind, known)
    if check.ok:
        check.problems.extend(method_calls(check.paths))
    if check.ok and (error := compiles(text)):
        check.problems.append(f'Django cannot read the draft: {error}')
    return check


def facts_for(row: Any, kind: str, request: str, code: str, known: dict[str, str]) -> dict:
    """What the model is told: the kind, the size, the names it may read and the request."""
    model = record_model(row.model_type)
    facts: dict[str, Any] = {
        'kind': kind,
        'record_type': row.model_type,
        'record_label': str(model._meta.verbose_name) if model else row.model_type,
        'request': request,
        'variables': [{'name': name, 'about': about} for name, about in known.items()],
    }
    if kind == templating.LABEL:
        facts['size'] = {'width_mm': float(row.width), 'height_mm': float(row.height)}
    else:
        facts['page'] = {'size': row.page_size, 'landscape': bool(row.landscape)}
    if code.strip():
        facts['current_template'] = code
    return facts


def run(ctx: Any) -> dict[str, Any]:
    """Ask for a draft, read it, and hand it over only when it keeps every rule."""
    kind = ctx.params['kind']
    row = template_model(kind).objects.filter(pk=ctx.params['template']).first()
    if row is None:
        raise FeatureError('not_found', 'This template does not exist any more.')
    model = record_model(row.model_type)
    known = templating.variables(kind, row.model_type, provided(model) if model else ())
    code = ctx.params.get('code') or ''

    facts = facts_for(row, kind, ctx.params['prompt'], code, known)
    data = ctx.ask('template_draft', facts).data
    outcome: dict[str, Any] = {
        'drafted': False,
        'kind': kind,
        'record_type': row.model_type,
        'request': ctx.params['prompt'],
        'confidence': data.confidence,
    }
    text = data.template.strip()
    explanation = data.explanation.strip()
    if not data.can_draft or not text:
        outcome['message'] = explanation or 'No template could be drafted for this.'
        return outcome

    check = read_draft(text, kind, known)
    if not check.ok:
        # What the model says about a draft nobody gets to see would only confuse.
        outcome['message'] = (
            'The draft was thrown away, because it breaks a rule for templates. '
            'Nothing was put in the editor.'
        )
        outcome['problems'] = check.problems
        return outcome

    text += '\n'
    outcome.update(
        drafted=True,
        template=text,
        explanation=explanation,
        warnings=check.warnings,
        reads=check.reads,
        base=check.base,
        lines=text.count('\n'),
        same=text.strip() == code.strip(),
    )
    return outcome


FEATURE = Feature(
    key='template_draft',
    title='Draft a template',
    description=(
        'Say what a label or a report should show and get a template to look at. '
        'You save it yourself.'
    ),
    setting='FEATURE_TEMPLATE_DRAFT',
    model_type='',
    access='part',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Draft',
    clean_params=clean_params,
    allowed=may_draft,
)
