"""Read one build order for the checklist (feature 25).

The rules are in :mod:`inventree_ai.buildstate`, which knows nothing about
Django. This module turns InvenTree's records into the plain data they work on.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Sum

from . import advice, buildstate, compat

# Outputs in production whose tests and tracked parts are looked at. A build
# of single serial numbers can have hundreds.
MAX_OUTPUTS = 200


def _number(value: Any) -> float:
    return float(value or 0)


def _lines(build: Any) -> Any:
    """The lines that have to be set aside: InvenTree skips consumable ones."""
    from part.models import BomItem

    lines = build.build_lines.select_related('bom_item__sub_part').order_by('pk')
    try:
        return lines.exclude(BomItem.consumable_filter(prefix='bom_item__'))
    except AttributeError:
        # An older InvenTree knows consumable lines only by the flag of the line.
        return lines.filter(bom_item__consumable=False)


def output_name(output: Any) -> str:
    """A build output in a few words: its serial number, its batch, or how many it holds."""
    serial = str(getattr(output, 'serial', '') or '').strip()
    if serial:
        return f'Serial {serial}'
    batch = str(getattr(output, 'batch', '') or '').strip()
    amount = f'{_number(output.quantity):g} units'
    return f'Batch {batch} ({amount})' if batch else f'Output of {amount}'


def _components(build: Any, stock_known: bool) -> list[buildstate.Component]:
    from build.models import BuildItem

    lines = list(_lines(build))
    set_aside = dict(
        BuildItem.objects.filter(build_line__build=build)
        .values('build_line')
        .annotate(total=Sum('quantity'))
        .values_list('build_line', 'total')
    )
    free: dict[int, float] = {}
    if stock_known and lines:
        stock, held = advice.stock_by_part(), advice.allocated_by_part()
        free = {part: amount - held.get(part, 0) for part, amount in stock.items()}
    found = []
    for line in lines:
        part = line.bom_item.sub_part if line.bom_item else None
        if part is None:
            continue
        found.append(
            buildstate.Component(
                line_id=line.pk,
                name=part.name,
                part_id=part.pk,
                required=max(_number(line.quantity) - _number(line.consumed), 0),
                allocated=_number(set_aside.get(line.pk)),
                tracked=bool(part.trackable),
                free=free.get(part.pk, 0) if stock_known else None,
            )
        )
    return found


def _outputs(build: Any, tracked: bool) -> list[buildstate.Output]:
    tests = list(build.part.getRequiredTests()) if build.part else []
    found = []
    making = build.build_outputs.filter(is_building=True).order_by('pk')[:MAX_OUTPUTS]
    for output in making:
        status = output.requiredTestStatus(required_tests=tests) if tests else {}
        found.append(
            buildstate.Output(
                output_id=output.pk,
                name=output_name(output),
                quantity=_number(output.quantity),
                tests=int(status.get('total', 0)),
                passed=int(status.get('passed', 0)),
                failed=int(status.get('failed', 0)),
                fitted=build.is_output_fully_allocated(output) if tracked else True,
            )
        )
    return found


def checklist_build(build: Any, *, stock_known: bool = True) -> buildstate.Build:
    """A build order as the rules in :mod:`inventree_ai.buildstate` need it."""
    components = _components(build, stock_known)
    tracked = any(line.tracked for line in components)
    open_codes = compat.open_status_codes('build_order')
    children = build.sub_builds(cascade=True).filter(status__in=open_codes).order_by('pk')
    return buildstate.Build(
        reference=build.reference,
        status=compat.build_status_name(build.status),
        quantity=_number(build.quantity),
        completed=_number(build.completed),
        target=build.target_date,
        components=tuple(components),
        outputs=tuple(_outputs(build, tracked)),
        open_children=tuple(children.values_list('reference', flat=True)),
        children_must_close=compat.global_flag('BUILDORDER_REQUIRE_CLOSED_CHILDS'),
        tests_must_pass=compat.global_flag('PREVENT_BUILD_COMPLETION_HAVING_INCOMPLETED_TESTS'),
    )
