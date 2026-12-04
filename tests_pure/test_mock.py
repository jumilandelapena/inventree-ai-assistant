from inventree_ai.llm import gateway, mock
from inventree_ai.llm.schemas import PartCopy

RESISTOR = {
    'name': 'R_10K_0805_1%',
    'current_description': '10K resistor in 0805 SMD package',
    'category': 'Electronics/Passives/Resistors',
    'parameters': [
        {'name': 'Resistance', 'value': '10', 'units': 'kohm'},
        {'name': 'Power', 'value': '0.125', 'units': 'W'},
    ],
}


def test_part_copy_uses_category_and_parameters():
    answer = PartCopy.model_validate(mock.part_copy(RESISTOR))
    assert 'Resistance 10 kohm' in answer.description
    assert '0805' in answer.description
    assert 'resistor' in answer.keywords
    assert answer.confidence == 'high'
    assert len(answer.description) <= 250


def test_part_copy_is_deterministic():
    assert mock.part_copy(RESISTOR) == mock.part_copy(dict(RESISTOR))


def test_thin_facts_keep_the_current_text():
    answer = mock.part_copy({'name': 'Widget', 'current_description': 'A widget'})
    assert answer['description'] == 'A widget'
    assert answer['confidence'] == 'low'


def test_keywords_do_not_repeat_the_name():
    answer = mock.part_copy({'name': 'Resistor 10K', 'category': 'Passives/Resistors'})
    assert 'resistor' not in answer['keywords']


def test_every_task_has_a_mock():
    from inventree_ai.llm.tasks import TASKS

    assert set(mock.mocks()) == set(TASKS)


def test_mock_backend_returns_a_validated_result():
    result = gateway.run(gateway.Request('part_copy', RESISTOR), gateway.Config(backend='mock'))
    assert result.backend == 'mock'
    assert result.model == 'mock'
    assert result.request_id.startswith('mock-')
    assert result.usage.input_tokens > 0 and result.usage.output_tokens > 0
    assert isinstance(result.data, PartCopy)


def test_existing_keywords_are_kept_whatever_their_separator():
    spaced = mock.part_copy({**RESISTOR, 'current_keywords': 'resistor smd 0805'})
    assert spaced['keywords'][:3] == ['resistor', 'smd', '0805']
    commas = mock.part_copy({**RESISTOR, 'current_keywords': 'thick film, smd'})
    assert commas['keywords'][:2] == ['thick film', 'smd']


def test_running_again_on_its_own_answer_changes_nothing():
    from inventree_ai import text

    first = mock.part_copy(RESISTOR)
    approved = {
        **RESISTOR,
        'current_description': text.one_line(first['description'], 250),
        'current_keywords': text.join_keywords(first['keywords'], 250),
    }
    second = mock.part_copy(approved)
    assert second['description'] == approved['current_description']
    assert text.join_keywords(second['keywords'], 250) == approved['current_keywords']
