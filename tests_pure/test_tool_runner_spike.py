"""Spike for the chat agent (milestone 7): the SDK tool runner, offline.

The Claude API is replaced by a fake HTTP transport that first asks for a tool
call and then answers. This proves the loop (model asks, our function runs,
the result goes back, the model answers) works with the installed SDK and
without a key. inventree_ai/tests/test_tool_runner.py repeats it inside
InvenTree, with a tool that reads the database.
"""

import json

import anthropic
import httpx2
from anthropic import beta_tool


def message(content, stop_reason):
    return {
        'id': 'msg_spike',
        'type': 'message',
        'role': 'assistant',
        'model': 'claude-opus-5-5',
        'content': content,
        'stop_reason': stop_reason,
        'stop_sequence': None,
        'usage': {'input_tokens': 20, 'output_tokens': 10},
    }


def fake_client(replies, seen):
    """A real SDK client whose HTTP layer returns canned replies."""
    queue = iter(replies)

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json=next(queue), headers={'request-id': 'req_spike'})

    return anthropic.Anthropic(
        api_key='test-key',
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )


def test_tool_runner_runs_a_tool_and_returns_the_final_answer():
    calls = []

    @beta_tool
    def count_parts(search: str) -> str:
        """Count parts whose name contains a text.

        Args:
            search: Text to look for in part names.
        """
        calls.append(search)
        return '2'

    seen = []
    client = fake_client(
        [
            message(
                [
                    {
                        'type': 'tool_use',
                        'id': 'toolu_1',
                        'name': 'count_parts',
                        'input': {'search': 'R_'},
                    }
                ],
                'tool_use',
            ),
            message([{'type': 'text', 'text': 'There are 2 matching parts.'}], 'end_turn'),
        ],
        seen,
    )

    runner = client.beta.messages.tool_runner(
        model='claude-opus-5-5',
        max_tokens=1024,
        tools=[count_parts],
        messages=[{'role': 'user', 'content': 'How many parts start with R_?'}],
        max_iterations=4,
    )
    final = runner.until_done()

    assert calls == ['R_']
    assert final.stop_reason == 'end_turn'
    assert final.content[0].text == 'There are 2 matching parts.'
    # The first request offered the tool; the second carried its result back.
    assert seen[0]['tools'][0]['name'] == 'count_parts'
    result = seen[1]['messages'][-1]['content'][0]
    assert result['type'] == 'tool_result'
    assert result['tool_use_id'] == 'toolu_1'
    assert '2' in json.dumps(result['content'])
