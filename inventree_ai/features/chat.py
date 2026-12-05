"""Feature 26: a conversation with the assistant, on a page of its own.

A person types a question. The assistant looks things up with its tools
(:mod:`inventree_ai.agent.tools`), always with the rights of that person, and
answers. When it is asked for a change it prepares a suggestion, which is
shown as a card under the answer and decided there. It never writes.

A conversation is kept so that it can be read again and continued. It belongs
to the person who started it and is deleted after a number of days.

What was said is stored in one place only, the messages of the conversation.
The job that answers a message does not keep it, so deleting a conversation
deletes its text.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import config, queries, text
from ..agent import runner
from ..llm import gateway
from ..models import AIChatMessage, AIChatSession, AIJob
from . import VIEW_PAGE, Feature, FeatureError

logger = logging.getLogger('inventree')

MAX_MESSAGE = 2000
# Questions in one conversation. A longer one costs more with every turn,
# because the earlier messages are sent along each time.
MAX_QUESTIONS = 30
# Earlier messages that are sent along with a new one, and how much of each.
HISTORY_MESSAGES = 12
HISTORY_CHARS = 4000
TITLE_LIMIT = 80
KEEP_DAYS = 30
SESSIONS_LISTED = 30

STOP_ERROR = 'error'
FEATURE_KEY = 'chat'
Role = AIChatMessage.Role


def may_chat(user: Any) -> bool:
    """A person may chat when there is at least one kind of record they may view."""
    return bool(user and user.is_active and queries.allowed(user))


def keep_days() -> int:
    """How long a conversation is kept. 0 keeps it until its owner deletes it."""
    try:
        return max(int(float(config.get('CHAT_KEEP_DAYS', KEEP_DAYS))), 0)
    except (TypeError, ValueError):
        return KEEP_DAYS


def forget_old() -> int:
    """Delete the conversations nobody wrote in for longer than they are kept."""
    days = keep_days()
    if not days:
        return 0
    before = timezone.now() - timedelta(days=days)
    old = AIChatSession.objects.filter(updated__lt=before)
    count = old.count()
    old.delete()
    # A message that was never answered (the worker was down) waits in its job.
    AIJob.objects.filter(
        feature=FEATURE_KEY, status=AIJob.Status.QUEUED, created__lt=before
    ).update(params={})
    return count


def sessions_of(user: Any) -> Any:
    """The conversations of one person, the latest first."""
    return AIChatSession.objects.filter(user=user).order_by('-updated', '-pk')


def session_of(user: Any, session_id: Any) -> AIChatSession | None:
    """One conversation, when it is this person's."""
    try:
        wanted = int(session_id)
    except (TypeError, ValueError):
        return None
    return AIChatSession.objects.filter(pk=wanted, user=user).first()


def clean_params(params: dict[str, Any], user: Any = None, instance: Any = None) -> dict[str, Any]:
    """The message, and the conversation it continues (none starts a new one)."""
    message = str(params.get('message') or '').strip()
    if not message:
        raise ValidationError({'message': 'Type a message.'})
    if len(message) > MAX_MESSAGE:
        raise ValidationError({'message': f'At most {MAX_MESSAGE} characters.'})
    cleaned: dict[str, Any] = {'message': message, 'session': None}
    if params.get('session') not in (None, ''):
        session = session_of(user, params['session'])
        if session is None:
            # Also for a conversation of somebody else: it is not said to exist.
            raise ValidationError({'session': 'This conversation does not exist any more.'})
        asked = session.messages.filter(role=Role.USER).count()
        if asked >= MAX_QUESTIONS:
            raise ValidationError(
                {'session': 'This conversation is long enough. Start a new one to go on.'}
            )
        cleaned['session'] = session.pk
    return cleaned


def history(session: AIChatSession, before: AIChatMessage) -> list[dict[str, str]]:
    """The earlier messages of a conversation as the model gets them, the oldest first.

    Only what was said is sent, not what was looked up: the assistant looks
    again when it needs a number, so an old stock level is never repeated as
    if it were today's.
    """
    earlier = list(
        session.messages.filter(pk__lt=before.pk)
        .exclude(text='')
        .order_by('-pk')[:HISTORY_MESSAGES]
    )
    earlier.reverse()
    # The API wants the first message to be the person's.
    while earlier and earlier[0].role != Role.USER:
        earlier.pop(0)
    turns: list[dict[str, str]] = []
    for message in earlier:
        said = message.text[:HISTORY_CHARS]
        if turns and turns[-1]['role'] == message.role:
            # Two messages of one side in a row (a question that got no answer).
            turns[-1]['content'] += '\n\n' + said
        else:
            turns.append({'role': message.role, 'content': said})
    if turns and turns[-1]['role'] == Role.USER:
        # The new question follows: the API wants the sides to take turns.
        turns.pop()
    return turns


def message_data(message: AIChatMessage) -> dict[str, Any]:
    """One message as the page shows it. Suggestions are given by id."""
    return {
        'pk': message.pk,
        'role': message.role,
        'text': message.text,
        'steps': message.steps or [],
        'proposals': message.proposals or [],
        'stopped': message.stopped,
        'backend': message.backend,
        'created': message.created.isoformat() if message.created else None,
    }


def run(ctx: Any) -> dict[str, Any]:
    """Store the message, have it answered, and store the answer."""
    user = ctx.job.user
    forget_old()
    said = str(ctx.params.get('message') or '')
    if not said:
        raise FeatureError('expired', 'This message waited too long and was not answered.')
    # From here on the text belongs to the conversation, not to the job.
    ctx.job.params = {'session': ctx.params.get('session')}
    ctx.job.save(update_fields=['params'])
    session = session_of(user, ctx.params.get('session')) if ctx.params.get('session') else None
    if session is None:
        session = AIChatSession.objects.create(user=user, title=text.one_line(said, TITLE_LIMIT))
    question = AIChatMessage.objects.create(session=session, role=Role.USER, text=said, job=ctx.job)

    try:
        reply = runner.answer(
            job=ctx.job,
            user=user,
            history=history(session, question),
            message=said,
            may_propose=config.flag('CHAT_PROPOSALS', True),
        )
    except gateway.GatewayError as exc:
        reply = runner.Reply(
            text=exc.message, backend=exc.backend, llm_model=exc.model, stopped=STOP_ERROR
        )
    except Exception:
        # The question is stored: it gets an answer that says what happened.
        logger.exception('inventree-ai: chat job %s failed', ctx.job.pk)
        reply = runner.Reply(
            text='Something went wrong. The server log has the details.',
            backend='',
            llm_model='',
            stopped=STOP_ERROR,
        )

    answer = AIChatMessage.objects.create(
        session=session,
        role=Role.ASSISTANT,
        text=reply.text,
        steps=reply.steps,
        proposals=reply.proposals,
        stopped=reply.stopped,
        job=ctx.job,
        backend=reply.backend,
        llm_model=reply.llm_model,
    )
    # Moves the conversation to the top of the list and keeps it from expiring.
    session.save(update_fields=['updated'])
    ctx.backend, ctx.llm_model = reply.backend, reply.llm_model
    # Ids only: the page reads the messages from the conversation.
    return {'session': session.pk, 'question': question.pk, 'answer': answer.pk}


FEATURE = Feature(
    key=FEATURE_KEY,
    title='Chat with the assistant',
    description=(
        'Ask about parts, stock and orders in a conversation. The assistant looks things '
        'up with your rights and prepares changes for you to approve.'
    ),
    setting='FEATURE_CHAT',
    model_type='',
    access='part',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Send',
    clean_params=clean_params,
    allowed=may_chat,
)
