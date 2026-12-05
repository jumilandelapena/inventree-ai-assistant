"""Answer a chat message without a model. Pure Python, no Django.

This is the second half of the chat's mock backend. :mod:`.planner` says what
a message asks for. This module calls the same tools the model would call,
in a fixed order per kind of question, and writes the answer from what they
return. So the conversation, the steps under an answer and the suggestion
cards all work with no API key, and the tests can run on it.

It gets the tools as a function, ``call(name, **input)``, which returns
``(worked, result)``. That keeps this file free of Django and easy to test.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import planner

Call = Callable[..., tuple[bool, dict[str, Any]]]
# (list or count, the question) -> the filled-in form, or None when it is not understood.
Understand = Callable[[bool, str], dict[str, Any] | None]

MAX_LINES = 6

CAN_DO = {
    'find_parts': 'find a part and say how much of it is in stock and where',
    'list_records': 'list or count parts, stock and orders ("overdue purchase orders")',
    'order_status': 'say where an order stands ("where does PO0020 stand?")',
    'record_history': 'tell the history of an order ("what happened to PO0020?")',
    'what_to_order': 'work out what needs ordering',
    'week_summary': 'sum up this week: what is late and what waits for a decision',
    'propose_purchase_order': 'prepare a draft purchase order ("order 200 of M3x25 SHS-ALL")',
    'propose_part_change': 'prepare a change to a part ("change the description of X to ...")',
}


def _number(value: Any) -> str:
    if value is None or value == '':
        return '0'
    number = float(value)
    return str(int(number)) if number == int(number) else f'{number:.2f}'.rstrip('0').rstrip('.')


def _lines(rows: list[str], more: int = 0) -> str:
    shown = [f'- {row}' for row in rows[:MAX_LINES]]
    hidden = len(rows) - len(shown) + more
    if hidden > 0:
        shown.append(f'- and {hidden} more')
    return '\n'.join(shown)


def _problem(result: dict[str, Any]) -> str:
    return str(result.get('error') or 'That could not be looked up.')


class Script:
    """One answer in the making."""

    def __init__(self, call: Call, available: set[str], understand: Understand | None) -> None:
        self.call = call
        self.available = available
        self.understand = understand

    # --- pieces ----------------------------------------------------------------

    def help(self, lead: str = '') -> str:
        """What can be asked, as far as this person's rights go."""
        able = [text for name, text in CAN_DO.items() if name in self.available]
        if not able:
            return (
                'You do not have permission to view parts, stock or orders, so I cannot help here.'
            )
        start = (
            lead or 'I can look things up in this inventory and prepare changes for you to approve.'
        )
        return f'{start} I can:\n' + '\n'.join(f'- {text}' for text in able)

    def find(self, subject: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str]:
        """(the best matching part, the other matches, what to say when there is none)."""
        if 'find_parts' not in self.available:
            return None, [], 'You do not have permission to view parts.'
        if len(subject) < 2:
            return None, [], 'Which part do you mean? Give me its name or part number.'
        ok, result = self.call('find_parts', query=subject, limit=5)
        if not ok:
            return None, [], _problem(result)
        parts = result.get('parts') or []
        if not parts:
            return None, [], f'I could not find a part like "{subject}".'
        return parts[0], parts[1:], ''

    def others(self, rest: list[dict[str, Any]]) -> str:
        """A line that names the other parts that matched."""
        if not rest:
            return ''
        names = ', '.join(part['name'] for part in rest[:3])
        return f'\nOther parts that match: {names}.'

    # --- one method per kind of question ------------------------------------------

    def stock(self, plan: planner.Plan) -> str:
        """How much of a part there is, and where."""
        part, rest, missing = self.find(plan.subject)
        if part is None:
            return missing
        ok, details = self.call('part_details', part_id=part['part_id'])
        if not ok:
            return _problem(details)
        name = details['name']
        if 'in_stock' not in details:
            return f'I found {name}, but you do not have permission to view stock levels.'
        units = f' {details["units"]}' if details.get('units') else ''
        said = [f'{name} has {_number(details["in_stock"])}{units} in stock.']
        if details.get('set_aside_for_orders'):
            said.append(
                f'{_number(details["set_aside_for_orders"])} of that is set aside for orders, '
                f'so {_number(details["free"])} is free.'
            )
        minimum = details.get('minimum_stock') or 0
        if minimum:
            below = ' The stock is below it.' if details['in_stock'] < minimum else ''
            said.append(f'The minimum stock is {_number(minimum)}.{below}')
        if details.get('on_order'):
            due = (
                f', due {details["next_delivery_due"]}' if details.get('next_delivery_due') else ''
            )
            said.append(f'{_number(details["on_order"])} more are on order{due}.')
        answer = ' '.join(said)
        places = details.get('stock_by_location') or []
        if places:
            answer += '\nWhere it is:\n' + _lines(
                [f'{place["location"]}: {_number(place["quantity"])}' for place in places],
                details.get('more_locations', 0),
            )
        return answer + self.others(rest)

    def order(self, plan: planner.Plan) -> str:
        """Prepare a draft purchase order for one part."""
        if 'propose_purchase_order' not in self.available:
            return (
                'I cannot prepare a purchase order for you: you do not have permission to '
                'add purchase orders, or suggestions are switched off for the chat.'
            )
        part, rest, missing = self.find(plan.subject)
        if part is None:
            return missing
        ok, details = self.call('part_details', part_id=part['part_id'])
        if not ok:
            return _problem(details)
        suppliers = details.get('suppliers') or []
        if not suppliers:
            return (
                f'{details["name"]} has no supplier in InvenTree, so I cannot prepare '
                'an order for it.'
            )
        chosen = suppliers[0]
        if plan.partner:
            wanted = plan.partner.lower()
            named = [row for row in suppliers if wanted in row['supplier'].lower()]
            if not named:
                sold_by = ', '.join(row['supplier'] for row in suppliers)
                return (
                    f'{details["name"]} is not sold by "{plan.partner}". It is sold by: {sold_by}.'
                )
            chosen = named[0]
        ok, made = self.call(
            'propose_purchase_order',
            supplier_id=chosen['supplier_id'],
            lines=[{'part_id': part['part_id'], 'quantity': plan.quantity}],
        )
        if not ok:
            return _problem(made)
        answer = (
            f'I prepared a draft purchase order for {chosen["supplier"]}: '
            f'{_number(plan.quantity)} x {details["name"]}. It is the card below. Nothing is '
            'ordered until you approve it, and the draft still has to be placed in InvenTree.'
        )
        if len(suppliers) > 1 and not plan.partner:
            also = ', '.join(row['supplier'] for row in suppliers if row is not chosen)
            answer += f'\nThis part is also sold by: {also}.'
        return answer + self.others(rest)

    def describe(self, plan: planner.Plan) -> str:
        """Prepare a new description for a part."""
        if 'propose_part_change' not in self.available:
            return (
                'I cannot prepare a change to a part for you: you do not have permission '
                'to change parts, or suggestions are switched off for the chat.'
            )
        part, _rest, missing = self.find(plan.subject)
        if part is None:
            return missing
        ok, made = self.call(
            'propose_part_change',
            part_id=part['part_id'],
            description=plan.value,
        )
        if not ok:
            return _problem(made)
        return (
            f'I prepared a new description for {part["name"]}. It is the card below. '
            'The part is not changed until you approve it, and you can still edit the text.'
        )

    def move(self, plan: planner.Plan) -> str:
        """Prepare a move of a part to another category."""
        if 'propose_part_change' not in self.available:
            return (
                'I cannot prepare a change to a part for you: you do not have permission '
                'to change parts, or suggestions are switched off for the chat.'
            )
        part, _rest, missing = self.find(plan.subject)
        if part is None:
            return missing
        ok, found = self.call('look_up', kind='category', search=plan.value)
        if not ok:
            return _problem(found)
        categories = found.get('categories') or []
        if not categories:
            return f'I could not find a category like "{plan.value}".'
        # The shortest path that holds the words is the category itself, not one below it.
        target = min(categories, key=lambda row: len(row['path']))
        ok, made = self.call(
            'propose_part_change',
            part_id=part['part_id'],
            category_id=target['id'],
        )
        if not ok:
            return _problem(made)
        return (
            f'I prepared a move of {part["name"]} to the category {target["path"]}. It is '
            'the card below. The part stays where it is until you approve it.'
        )

    def status(self, plan: planner.Plan) -> str:
        """Where an order stands."""
        if 'order_status' not in self.available:
            return 'You do not have permission to view orders.'
        ok, result = self.call('order_status', reference=plan.reference)
        if not ok:
            return _problem(result)
        answer = f'{result["reference"]}: {result["headline"]}'
        if result.get('steps'):
            rows = [f'{step["state"]}: {step["step"]}. {step["what"]}' for step in result['steps']]
            return answer + '\n' + '\n'.join(f'- {row}' for row in rows)
        rows = [f'{point["point"]}: {point["what"]}' for point in result.get('points') or []]
        return answer + ('\n' + _lines(rows, result.get('more_points', 0)) if rows else '')

    def history(self, plan: planner.Plan) -> str:
        """What happened to an order."""
        if 'record_history' not in self.available:
            return 'You do not have permission to view orders.'
        ok, result = self.call('record_history', reference=plan.reference)
        if not ok:
            return _problem(result)
        rows = [f'{point["point"]}: {point["what"]}' for point in result.get('points') or []]
        answer = f'{result["record"]}: {result["headline"]}'
        return answer + ('\n' + _lines(rows) if rows else '')

    def reorder(self, plan: planner.Plan) -> str:
        """What needs ordering."""
        if 'what_to_order' not in self.available:
            return 'You need permission to view parts and stock for this.'
        ok, result = self.call('what_to_order', limit=MAX_LINES)
        if not ok:
            return _problem(result)
        rows = []
        for part in result.get('parts') or []:
            row = f'{part["part"]}: {part["why"]} Order {_number(part["suggested_quantity"])}'
            row += f' from {part["supplier"]}.' if part.get('supplier') else '.'
            rows.append(row)
        answer = result['headline']
        if rows:
            answer += '\n' + _lines(rows, result.get('more_parts', 0))
            if 'propose_purchase_order' in self.available:
                answer += (
                    '\nSay "order 100 of" and the name of a part, and I prepare a draft '
                    'purchase order for you to approve.'
                )
        if result.get('note'):
            answer += f'\n{result["note"]}'
        return answer

    def week(self, plan: planner.Plan) -> str:
        """What is late and what waits for a decision."""
        if 'week_summary' not in self.available:
            return 'You do not have permission to view orders.'
        ok, result = self.call('week_summary')
        if not ok:
            return _problem(result)
        rows = [
            f'{point["point"]}: {point["what"]}'
            for point in result.get('points') or []
            if point.get('level') != 'low'
        ]
        return result['headline'] + ('\n' + _lines(rows) if rows else '')

    def question(self, plan: planner.Plan, message: str) -> str:
        """A list or a number when the question fits a form, else a part search."""
        if self.understand is not None and 'list_records' in self.available:
            for counting in (plan.counting, not plan.counting):
                form = self.understand(counting, message)
                if form is None:
                    continue
                answer = self.count(form) if counting else self.listing(form)
                if answer:
                    return answer
        part, rest, _missing = self.find(plan.subject)
        if part is None:
            return self.help('I did not understand that.')
        names = [part, *rest]
        return (
            'I am not sure what you are asking. These parts match your words:\n'
            + _lines([f'{row["name"]}: {row["description"]}' for row in names])
            + '\nAsk "how many do we have of" and a name for its stock.'
        )

    def listing(self, form: dict[str, Any]) -> str:
        """The answer to a question that became a list form. Empty when it did not run."""
        ok, result = self.call('list_records', **form)
        if not ok:
            return ''
        if not result.get('rows'):
            return f'Nothing matches. {result["ran"]}'
        labels = result['columns']
        rows = []
        for row in result['rows']:
            cells = [str(row[key]) for key in labels if row.get(key) not in (None, '')]
            rows.append(', '.join(cells[:4]))
        more = result['total'] - len(result['rows'])
        return f'{result["total"]} found. {result["ran"]}\n' + _lines(rows, max(more, 0))

    def count(self, form: dict[str, Any]) -> str:
        """The answer to a question that became a report form. Empty when it did not run."""
        ok, result = self.call('count_records', **form)
        if not ok:
            return ''
        rows = result.get('rows') or []
        if len(rows) == 1 and rows[0]['group'] == 'All':
            return f'{_number(rows[0]["value"])}. {result["ran"]}'
        lines = [f'{row["group"] or "(none)"}: {_number(row["value"])}' for row in rows]
        more = int(result.get('groups') or len(rows)) - len(rows)
        answer = f'{result["ran"]}\n' + _lines(lines, max(more, 0))
        if result.get('caution'):
            answer += f'\n{result["caution"]}'
        return answer


def answer(
    message: str, call: Call, available: set[str], understand: Understand | None = None
) -> str:
    """The answer to one message, written from what the tools return."""
    script = Script(call, available, understand)
    plan = planner.plan(message)
    if plan.intent == planner.HELP:
        return script.help()
    if plan.intent == planner.QUESTION:
        return script.question(plan, message)
    handler = {
        planner.STOCK: script.stock,
        planner.ORDER: script.order,
        planner.DESCRIBE: script.describe,
        planner.MOVE: script.move,
        planner.STATUS: script.status,
        planner.HISTORY: script.history,
        planner.REORDER: script.reorder,
        planner.WEEK: script.week,
    }[plan.intent]
    return handler(plan)
