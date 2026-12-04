"""Spike for the chat agent: the SDK tool runner inside InvenTree.

Same idea as tests_pure/test_tool_runner_spike.py, but here the tool reads the
database, in the Python and Django that InvenTree's server and worker run.
The Claude API is a fake HTTP transport: no key, no network.
"""

import json

import anthropic
import httpx2
from anthropic import beta_tool
from InvenTree.unit_test import InvenTreeTestCase
from part.models import Part, PartCategory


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


class ToolRunnerSpike(InvenTreeTestCase):
    """The agent loop: the model asks for a tool, the tool queries the ORM."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        category = PartCategory.objects.create(name='Resistors', description='Resistors')
        for name in ('R_10K_0805_1%', 'R_22K_0805_1%', 'C_100nF_0603'):
            Part.objects.create(name=name, description=name, category=category)

    def test_a_tool_reads_the_database_and_the_model_gets_the_result(self):
        @beta_tool
        def count_parts(search: str) -> str:
            """Count parts whose name contains a text.

            Args:
                search: Text to look for in part names.
            """
            return str(Part.objects.filter(name__icontains=search).count())

        replies = iter(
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
                message([{'type': 'text', 'text': 'There are 2 resistors.'}], 'end_turn'),
            ]
        )
        seen = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            seen.append(json.loads(request.content))
            return httpx2.Response(200, json=next(replies))

        client = anthropic.Anthropic(
            api_key='test-key',
            max_retries=0,
            http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        )
        final = client.beta.messages.tool_runner(
            model='claude-opus-5-5',
            max_tokens=1024,
            tools=[count_parts],
            messages=[{'role': 'user', 'content': 'How many parts start with R_?'}],
            max_iterations=4,
        ).until_done()

        self.assertEqual(final.content[0].text, 'There are 2 resistors.')
        self.assertEqual(len(seen), 2)
        result = seen[1]['messages'][-1]['content'][0]
        self.assertEqual(result['type'], 'tool_result')
        # The count came from the database: two of the three parts match.
        self.assertIn('2', json.dumps(result['content']))
