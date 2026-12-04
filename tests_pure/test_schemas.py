import anthropic
import pytest

from inventree_ai.llm.schemas import Out
from inventree_ai.llm.tasks import TASKS


def walk(schema):
    """Yield every object schema inside a JSON schema."""
    if isinstance(schema, dict):
        if schema.get('type') == 'object':
            yield schema
        for value in schema.values():
            yield from walk(value)
    elif isinstance(schema, list):
        for item in schema:
            yield from walk(item)


@pytest.mark.parametrize('task', TASKS.values(), ids=lambda task: task.key)
def test_schema_is_valid_for_structured_output(task):
    assert issubclass(task.schema, Out)
    schema = anthropic.transform_schema(task.schema)
    objects = list(walk(schema))
    assert objects
    for obj in objects:
        # Structured output needs closed objects with every field required.
        assert obj.get('additionalProperties') is False
        assert sorted(obj.get('required', [])) == sorted(obj.get('properties', {}))


@pytest.mark.parametrize('task', TASKS.values(), ids=lambda task: task.key)
def test_task_settings(task):
    assert task.effort in ('low', 'medium', 'high')
    assert task.max_tokens >= 1024
    assert task.system.strip()


def test_unknown_fields_are_rejected():
    from pydantic import ValidationError

    from inventree_ai.llm.schemas import PartCopy

    with pytest.raises(ValidationError):
        PartCopy.model_validate(
            {
                'description': 'x',
                'keywords': [],
                'reasoning': 'y',
                'confidence': 'high',
                'extra': 1,
            }
        )
