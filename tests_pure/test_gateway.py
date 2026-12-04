"""Gateway tests. The Claude client is a fake: nothing here touches the network."""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from inventree_ai.llm import gateway
from inventree_ai.llm.schemas import PartCopy

FACTS = {'name': 'R_10K_0805_1%', 'category': 'Electronics/Passives/Resistors'}
GOOD = {
    'description': 'Resistor 10 kOhm, 0805, 1%',
    'keywords': ['smd', 'thick film'],
    'reasoning': 'From the name and category.',
    'confidence': 'high',
}


def message(text, stop_reason='end_turn', model='claude-opus-5-5'):
    """A stand-in for the SDK's message object."""
    return SimpleNamespace(
        content=[SimpleNamespace(type='text', text=text)],
        stop_reason=stop_reason,
        model=model,
        usage=SimpleNamespace(
            input_tokens=120,
            output_tokens=40,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=900,
        ),
        _request_id='req_123',
    )


class FakeClient:
    """Records the call and returns (or raises) what the test set up."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def run(outcome):
    client = FakeClient(outcome)
    backend = gateway.AnthropicBackend('test-key', client=client)
    request = gateway.Request('part_copy', FACTS, 'Write in this language: English.')
    return client, lambda: gateway.run(request, gateway.Config(), backend=backend)


def api_error(cls, status):
    request = httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')
    response = httpx2.Response(status, request=request, headers={'request-id': 'req_err'})
    return cls('boom', response=response, body=None)


def test_auto_picks_the_mock_without_a_key():
    assert gateway.Config().resolved_backend() == 'mock'
    assert gateway.Config(api_key='k').resolved_backend() == 'anthropic'
    assert gateway.Config(backend='mock', api_key='k').resolved_backend() == 'mock'


def test_claude_backend_without_a_key_is_an_error():
    with pytest.raises(gateway.GatewayError) as caught:
        gateway.make_backend(gateway.Config(backend='anthropic'))
    assert caught.value.code == 'not_configured'


def test_unknown_task_is_an_error():
    with pytest.raises(gateway.GatewayError) as caught:
        gateway.run(gateway.Request('nope', {}), gateway.Config())
    assert caught.value.code == 'unknown_task'


def test_successful_call_is_validated_and_measured():
    _client, call = run(message(json.dumps(GOOD)))
    result = call()
    assert isinstance(result.data, PartCopy)
    assert result.as_dict() == GOOD
    assert result.backend == 'anthropic'
    assert result.request_id == 'req_123'
    assert result.usage == gateway.Usage(120, 40, 0, 900)


def test_request_follows_the_api_rules():
    client, call = run(message(json.dumps(GOOD)))
    call()
    sent = client.calls[0]
    assert sent['model'] == 'claude-opus-5-5'
    assert sent['output_config']['effort'] == 'low'
    fmt = sent['output_config']['format']
    assert fmt['type'] == 'json_schema'
    assert fmt['schema']['additionalProperties'] is False
    assert sent['cache_control'] == {'type': 'ephemeral'}
    assert sent['betas'] == [gateway.FALLBACK_BETA]
    assert sent['fallbacks'] == 'default'
    # Not allowed or not wanted on this model family.
    for banned in ('thinking', 'temperature', 'top_p', 'tool_choice'):
        assert banned not in sent
    # The facts travel as wrapped data in the user turn, never in the system prompt.
    assert 'R_10K_0805_1%' not in sent['system']
    user = sent['messages'][0]
    assert user['role'] == 'user' and '<untrusted_data' in user['content']
    assert sent['messages'][-1]['role'] == 'user'  # no prefilled assistant turn


def test_fallback_model_is_the_one_recorded():
    _client, call = run(message(json.dumps(GOOD), model='claude-sonnet-5-5'))
    assert call().model == 'claude-sonnet-5-5'


@pytest.mark.parametrize(
    ('stop_reason', 'code'), [('refusal', 'refused'), ('max_tokens', 'truncated')]
)
def test_stop_reason_is_checked_before_the_content(stop_reason, code):
    _client, call = run(message('{"description": "half', stop_reason=stop_reason))
    with pytest.raises(gateway.GatewayError) as caught:
        call()
    assert caught.value.code == code
    # The call was billed, so its usage must survive the error.
    assert caught.value.usage.input_tokens == 120
    assert caught.value.request_id == 'req_123'


@pytest.mark.parametrize('text', ['not json', '{}', json.dumps({**GOOD, 'confidence': 'sure'})])
def test_answers_that_break_the_schema_are_rejected(text):
    _client, call = run(message(text))
    with pytest.raises(gateway.GatewayError) as caught:
        call()
    assert caught.value.code == 'bad_output'


@pytest.mark.parametrize(
    ('error', 'code'),
    [
        (api_error(anthropic.AuthenticationError, 401), 'auth'),
        (api_error(anthropic.RateLimitError, 429), 'rate_limited'),
        (api_error(anthropic.InternalServerError, 500), 'api_error'),
        (
            anthropic.APIConnectionError(
                request=httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')
            ),
            'connection',
        ),
    ],
)
def test_api_errors_become_readable_gateway_errors(error, code):
    _client, call = run(error)
    with pytest.raises(gateway.GatewayError) as caught:
        call()
    assert caught.value.code == code
    assert caught.value.message
    assert 'boom' not in caught.value.message
