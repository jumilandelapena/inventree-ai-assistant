"""One entry point for every model call: :func:`run`.

A feature builds a :class:`Request` (which task, the facts of the record) and
gets back a :class:`Result` holding a validated Pydantic object, the token
usage and the request id. Two backends answer requests:

- :class:`AnthropicBackend` calls the Claude API through the official SDK.
- :class:`MockBackend` answers from deterministic rules, with no network. It
  is used when no API key is configured, in tests and in CI.

Both return objects validated against the same schema, so the rest of the
plugin cannot tell them apart.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from . import guard
from .tasks import Task, get_task

DEFAULT_MODEL = 'claude-opus-5-5'

# Lets the API retry a refused request on another model, server-side.
FALLBACK_BETA = 'server-side-fallback-2026-07-01'

BACKEND_AUTO = 'auto'
BACKEND_ANTHROPIC = 'anthropic'
BACKEND_MOCK = 'mock'
BACKENDS = (BACKEND_AUTO, BACKEND_ANTHROPIC, BACKEND_MOCK)


FILE_PDF = 'pdf'
FILE_IMAGE = 'image'


@dataclass(frozen=True)
class FilePart:
    """A file sent along with a request: a PDF or a picture.

    ``sha256`` identifies the file. It defaults to the hash of ``data``. A
    caller that changed the bytes on the way (a photo is scaled down before
    it is sent) passes the hash of the file as it was uploaded.
    """

    kind: str
    media_type: str
    data: bytes = field(repr=False)
    name: str = ''
    sha256: str = ''

    def digest(self) -> str:
        """The SHA-256 that identifies this file."""
        return self.sha256 or hashlib.sha256(self.data).hexdigest()

    def summary(self) -> dict[str, Any]:
        """What can be said about the file without its bytes."""
        return {
            'kind': self.kind,
            'name': self.name,
            'media_type': self.media_type,
            'size': len(self.data),
            'sha256': self.digest(),
        }

    def block(self) -> dict[str, Any]:
        """The file as a content block of the Messages API."""
        return {
            'type': 'document' if self.kind == FILE_PDF else 'image',
            'source': {
                'type': 'base64',
                'media_type': self.media_type,
                'data': base64.standard_b64encode(self.data).decode('ascii'),
            },
        }


@dataclass(frozen=True)
class Request:
    """One question for the model.

    ``facts`` is data read from the inventory (untrusted). ``instruction`` is a
    short line written by the plugin itself, such as the output language.
    ``files`` are PDFs or pictures for the model to read (untrusted as well).
    """

    task: str
    facts: dict[str, Any]
    instruction: str = ''
    files: tuple[FilePart, ...] = ()

    def user_text(self) -> str:
        """The text of the user message: the plugin's instruction, then the wrapped facts."""
        parts = [self.instruction] if self.instruction else []
        parts.append(guard.render_facts(self.facts))
        return '\n\n'.join(parts)

    def content(self) -> str | list[dict[str, Any]]:
        """The user message: plain text, or the files followed by the text.

        Files come first because the model reads a document best when the
        question about it follows.
        """
        if not self.files:
            return self.user_text()
        return [*(part.block() for part in self.files), {'type': 'text', 'text': self.user_text()}]

    def input_hash(self) -> str:
        """Stable SHA-256 of the task and its input, files included."""
        digest = hashlib.sha256()
        digest.update(self.task.encode())
        digest.update(b'\x00')
        digest.update(self.user_text().encode())
        for part in self.files:
            digest.update(b'\x00')
            digest.update(part.digest().encode())
        return digest.hexdigest()


@dataclass(frozen=True)
class Usage:
    """Token counts of one call, as the API reports them."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0


@dataclass(frozen=True)
class Result:
    """A validated answer plus what it cost."""

    data: BaseModel
    backend: str
    model: str
    usage: Usage = field(default_factory=Usage)
    request_id: str = ''
    stop_reason: str = ''

    def as_dict(self) -> dict[str, Any]:
        """The answer as plain JSON-ready data."""
        return self.data.model_dump(mode='json')


class GatewayError(Exception):
    """A model call that did not produce a usable answer.

    ``code`` is a short machine-readable reason and ``message`` is safe to show
    to the user. Token usage is kept when the API reported it, because a
    refused or cut-off answer is still billed.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        backend: str = '',
        model: str = '',
        usage: Usage | None = None,
        request_id: str = '',
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.backend = backend
        self.model = model
        self.usage = usage
        self.request_id = request_id


class Backend(Protocol):
    """What a backend must provide."""

    name: str
    model: str

    def run(self, task: Task, request: Request) -> Result:
        """Answer one request or raise :class:`GatewayError`."""
        ...


@dataclass(frozen=True)
class Config:
    """Which backend to use, read from the plugin settings."""

    backend: str = BACKEND_AUTO
    api_key: str = ''
    model: str = DEFAULT_MODEL

    def resolved_backend(self) -> str:
        """``auto`` means Claude when a key exists, the mock otherwise."""
        if self.backend == BACKEND_AUTO:
            return BACKEND_ANTHROPIC if self.api_key else BACKEND_MOCK
        return self.backend


def estimate_tokens(text: str) -> int:
    """Rough token count (about four characters each), for the mock's usage."""
    return max(1, len(text) // 4)


class MockBackend:
    """Deterministic answers with no network. Costs nothing."""

    name = BACKEND_MOCK
    model = 'mock'

    def run(self, task: Task, request: Request) -> Result:
        """Answer from the rules in :mod:`inventree_ai.llm.mock`."""
        from .mock import answer

        raw = answer(task.key, request)
        try:
            data = task.schema.model_validate(raw)
        except ValidationError as exc:
            raise GatewayError(
                'bad_output',
                'The mock answer did not match the expected format.',
                backend=self.name,
                model=self.model,
            ) from exc
        usage = Usage(
            input_tokens=estimate_tokens(task.system + request.user_text()),
            output_tokens=estimate_tokens(json.dumps(raw)),
        )
        return Result(
            data=data,
            backend=self.name,
            model=self.model,
            usage=usage,
            request_id='mock-' + request.input_hash()[:16],
            stop_reason='end_turn',
        )


class AnthropicBackend:
    """Calls the Claude API through the official ``anthropic`` SDK."""

    name = BACKEND_ANTHROPIC

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        client: Any = None,
        timeout: float = 120.0,
        max_retries: int = 2,
    ) -> None:
        self.api_key = api_key
        self.model = model or DEFAULT_MODEL
        self.timeout = timeout
        self.max_retries = max_retries
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(
                api_key=self.api_key, timeout=self.timeout, max_retries=self.max_retries
            )
        return self._client

    def run(self, task: Task, request: Request) -> Result:
        """Send one request and validate the answer."""
        import anthropic

        client = self._get_client()
        try:
            # No `thinking`, `temperature` or prefill: this model family manages
            # its own reasoning, and `effort` is the one depth control.
            response = client.beta.messages.create(
                model=self.model,
                max_tokens=task.max_tokens,
                system=task.system,
                messages=[{'role': 'user', 'content': request.content()}],
                output_config={
                    'effort': task.effort,
                    'format': {
                        'type': 'json_schema',
                        'schema': anthropic.transform_schema(task.schema),
                    },
                },
                cache_control={'type': 'ephemeral'},
                betas=[FALLBACK_BETA],
                fallbacks='default',
            )
        except anthropic.APIError as exc:
            raise api_failure(exc, backend=self.name, model=self.model) from exc

        seen = {
            'backend': self.name,
            # A server-side fallback answers with another model: record that one.
            'model': getattr(response, 'model', None) or self.model,
            'usage': usage_of(response),
            'request_id': request_id_of(response),
        }
        stop_reason = response.stop_reason or ''
        if stop_reason == 'refusal':
            raise GatewayError('refused', 'The model declined to answer this request.', **seen)
        if stop_reason == 'max_tokens':
            raise GatewayError(
                'truncated', 'The answer was cut off before it was complete.', **seen
            )

        text = ''.join(block.text for block in response.content if block.type == 'text')
        try:
            data = task.schema.model_validate_json(text)
        except ValidationError as exc:
            raise GatewayError(
                'bad_output', 'The model answer did not match the expected format.', **seen
            ) from exc
        return Result(data=data, stop_reason=stop_reason, **seen)


def usage_of(response: Any) -> Usage:
    """The token counts of one answer of the API."""
    raw = getattr(response, 'usage', None)

    def count(name: str) -> int:
        return int(getattr(raw, name, 0) or 0)

    return Usage(
        input_tokens=count('input_tokens'),
        output_tokens=count('output_tokens'),
        cache_write_tokens=count('cache_creation_input_tokens'),
        cache_read_tokens=count('cache_read_input_tokens'),
    )


def request_id_of(response: Any) -> str:
    """The id the API gave a request, for the usage log and for support."""
    return getattr(response, '_request_id', None) or getattr(response, 'request_id', None) or ''


def api_failure(exc: Exception, *, backend: str, model: str) -> GatewayError:
    """An error of the SDK as an error a person can read. The most specific class first."""
    import anthropic

    failed = {'backend': backend, 'model': model, 'request_id': request_id_of(exc)}
    if isinstance(exc, anthropic.AuthenticationError):
        return GatewayError(
            'auth',
            'The Claude API rejected the API key. Check the key in the plugin settings.',
            **failed,
        )
    if isinstance(exc, anthropic.RateLimitError):
        return GatewayError(
            'rate_limited',
            'The Claude API rate limit was reached. Try again in a minute.',
            **failed,
        )
    if isinstance(exc, anthropic.APIStatusError):
        return GatewayError(
            'api_error', f'The Claude API returned an error (HTTP {exc.status_code}).', **failed
        )
    if isinstance(exc, anthropic.APIConnectionError):
        return GatewayError(
            'connection', 'Could not reach the Claude API. Check the network.', **failed
        )
    return GatewayError(
        'api_error', 'The Claude API gave an answer that could not be read.', **failed
    )


def make_backend(config: Config) -> Backend:
    """Build the backend the configuration asks for."""
    kind = config.resolved_backend()
    if kind == BACKEND_MOCK:
        return MockBackend()
    if kind == BACKEND_ANTHROPIC:
        if not config.api_key:
            raise GatewayError(
                'not_configured',
                'The Claude backend is selected but no API key is set. Add a key in '
                'the plugin settings, or switch the backend to "mock".',
                backend=BACKEND_ANTHROPIC,
                model=config.model,
            )
        return AnthropicBackend(config.api_key, config.model)
    raise GatewayError('not_configured', f'Unknown backend "{config.backend}".')


def run(request: Request, config: Config, *, backend: Backend | None = None) -> Result:
    """Answer one request. Raises :class:`GatewayError` on any failure."""
    try:
        task = get_task(request.task)
    except KeyError as exc:
        raise GatewayError('unknown_task', f'Unknown model task "{request.task}".') from exc
    return (backend or make_backend(config)).run(task, request)
