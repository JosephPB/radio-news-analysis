from copy import deepcopy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from radiotalk.events import (EventValidationError, bind_event, event_sha256,
                              load_event, main, read_json, validate_event)

ROOT = Path(__file__).resolve().parents[1]
EVENT = load_event(ROOT / 'examples/events/saved_election.json')
SETTINGS = read_json(ROOT / 'examples/events/execution_settings.json')


def test_schema_and_example_are_valid():
    schema = read_json(ROOT / 'schemas/saved_event.schema.json')
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(EVENT)
    # The curated event date need not fall within a pre-event observation period.
    assert EVENT['event_date'] > EVENT['search_end'][:10]


@pytest.mark.parametrize('change', [
    {'event_id': 'Bad ID'}, {'event_name': '   '}, {'event_date': '2018-02-30'},
    {'query_version': 0}, {'query_version': '1'}, {'extra': True},
    {'search_start': '2018-10-31T16:00:00'},
    {'search_start': '2018-10-31T16:00:00+00:00'},
    {'search_start': '2018-10-31T16:00:00.1234567891Z'},
    {'search_end': '2018-10-31T16:00:00Z'},
    {'search_end': '2018-10-30T16:00:00Z'},
    {'search_start': '1969-12-31T23:59:59Z'},
    {'search_end': '2263-01-01T00:00:00Z'},
    {'filters': {'states': []}}, {'filters': {'states': ['CA', 'CA']}},
    {'filters': {'city': ['Los Angeles']}},
    {'filters': {'show_name_missing': True, 'show_names': ['News']}},
    {'measurements': [{'id': 'x', 'type': 'term', 'text': ' '}]},
    {'query': 'alpha OR beta AND gamma'}, {'query': 'alpha OR NOT beta'},
    {'query': 'state:CA'}, {'query': 'alpha beta'}, {'query': '"unfinished'},
])
def test_reject_invalid_definitions(change):
    event = deepcopy(EVENT)
    event.update(change)
    with pytest.raises(EventValidationError):
        validate_event(event)


def test_duplicate_measurement_ids_rejected():
    event = deepcopy(EVENT)
    event['measurements'].append(deepcopy(event['measurements'][0]))
    with pytest.raises(EventValidationError, match='unique'):
        validate_event(event)


def test_nanos_boundary_and_optional_fields():
    event = deepcopy(EVENT)
    event['search_start'] = '2018-10-31T16:00:00.000000001Z'
    event['search_end'] = '2018-10-31T16:00:00.000000002Z'
    del event['notes'], event['filters']
    assert validate_event(event) == event
    assert bind_event(event, SETTINGS)['execution_definition']['filters'] == {}


def test_fingerprint_stable_across_json_formatting(tmp_path):
    path = tmp_path / 'event.json'
    path.write_text(json.dumps(dict(reversed(list(EVENT.items()))), indent=4))
    assert event_sha256(load_event(path)) == event_sha256(EVENT)
    for key, value in [('notes', 'Revised rationale'), ('query_version', 2),
                       ('query', EVENT['query'] + ' '), ('event_date', '2018-11-07')]:
        assert event_sha256({**EVENT, key: value}) != event_sha256(EVENT)


@pytest.mark.parametrize('text', [
    '{"event_id":"first","event_id":"second"}',
    '{"filters":{"states":[],"states":["CA"]}}', '{"notes":NaN}',
    '{"notes":Infinity}', '{',
])
def test_strict_json_rejects_ambiguous_inputs(tmp_path, text):
    path = tmp_path / 'bad.json'
    path.write_text(text)
    with pytest.raises(EventValidationError):
        load_event(path)


def test_binding_preserves_execution_contract_and_provenance():
    event, settings = deepcopy(EVENT), deepcopy(SETTINGS)
    binding = bind_event(event, settings)
    definition = binding['execution_definition']
    schema = read_json(ROOT / 'schemas/event_query.schema.json')
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(definition)
    assert definition['query'] == EVENT['query']
    assert definition['revision'] == EVENT['query_version']
    assert definition['title'] == EVENT['event_name']
    assert definition['time']['start_inclusive'] == EVENT['search_start']
    assert definition['filters'] == EVENT['filters']
    assert binding['saved_event'] == EVENT
    assert binding['saved_event_sha256'] == event_sha256(EVENT)
    altered = deepcopy(settings)
    altered['corpus']['manifest_sha256'] = 'a' * 64
    other = bind_event(event, altered)
    assert other['saved_event_sha256'] == binding['saved_event_sha256']
    assert other['execution_definition_sha256'] != binding['execution_definition_sha256']
    definition['measurements'][0]['text'] = 'changed'
    assert event == EVENT and settings == SETTINGS


@pytest.mark.parametrize('settings', [{}, {**SETTINGS, 'endpoint': 'http://localhost'},
                                    {**SETTINGS, 'semantics_version': 'unknown'}])
def test_binding_requires_explicit_valid_execution_settings(settings):
    with pytest.raises(EventValidationError):
        bind_event(EVENT, settings)


def test_cli_validation_binding_and_overwrite_protection(tmp_path, capsys):
    source = ROOT / 'examples/events/saved_election.json'
    main([str(source)])
    assert json.loads(capsys.readouterr().out)['saved_event_sha256'] == event_sha256(EVENT)
    output = tmp_path / 'binding.json'
    args = [str(source), '--settings', str(ROOT / 'examples/events/execution_settings.json'),
            '--output', str(output)]
    main(args)
    assert read_json(output) == bind_event(EVENT, SETTINGS)
    before = output.read_bytes()
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
    assert output.read_bytes() == before


def test_portable_filters_and_measurements_keep_existing_execution_schema():
    saved = read_json(ROOT / 'schemas/saved_event.schema.json')['properties']
    execution = read_json(ROOT / 'schemas/event_query.schema.json')['properties']
    for key in ('filters', 'measurements', 'occurrence_scopes', 'query', 'event_id'):
        assert saved[key] == execution[key]


@pytest.mark.parametrize('field', ['event_id', 'event_name', 'event_date', 'query',
                                  'query_version', 'search_start', 'search_end',
                                  'measurements', 'occurrence_scopes'])
def test_required_research_fields_cannot_be_omitted(field):
    event = deepcopy(EVENT)
    del event[field]
    with pytest.raises(EventValidationError):
        validate_event(event)
